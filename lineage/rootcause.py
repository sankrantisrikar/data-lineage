"""Ranks the tables that could have caused an alert, and three simpler rules to compare with."""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import log
from pathlib import Path

from .checks import Result
from .graph import Graph, Node

FAILS_ANYWAY = 0.02  # chance that a check fails although it is not downstream of the cause
RATES_FILE = Path(__file__).parent / "failure_rates.json"

# How often a check fails, by its relation to the broken column and its name, as in ("value", "average").
Rates = dict[tuple[str, str], float]
Parents = dict[str, set[str]]  # model -> the tables it reads


@dataclass(frozen=True)
class Suspect:
    table: str
    node: Node
    score: float
    explained: int  # failed checks downstream of the node
    unexplained: int  # failed checks that are not
    healthy: int  # passed checks downstream, which speak against it
    is_origin: bool = False  # it fails, and nothing that matters to the alert fails upstream of it


def saved_rates() -> Rates:
    """Measured by `python -m bench.learn_rates`, which breaks the shop on purpose."""
    return {tuple(key.split(" / ")): rate for key, rate in json.loads(RATES_FILE.read_text()).items()}


def relations(graph: Graph, node: Node) -> dict[Node, str]:
    """How each node hangs on a broken one: "here", "value" or "filter". The others are not affected."""
    return graph.downstream(node) | {node: "here"}


def rank_causes(graph: Graph, parents: Parents, alert: Node, results: Iterable[Result], rates: Rates) -> list[Suspect]:
    """First the tables where the failures begin, then the rest. The score decides within each group.

    A failing table with healthy inputs beat every score we tried (docs/benchmarks.md). The score still helps when
    failures begin in several places, and it can suspect a table that has no checks at all.
    """
    results = list(results)
    failing_nodes = {result.check.node for result in results if result.failed}
    origins = furthest_failing_by_column(parents, graph, alert, failing_nodes)
    suspects = [replace(suspect, is_origin=suspect.table in origins)
                for suspect in rank_by_score(graph, alert, results, rates)]
    return sorted(suspects, key=lambda suspect: not suspect.is_origin)  # sorting keeps the score order within a group


def rank_by_score(graph: Graph, alert: Node, results: Iterable[Result], rates: Rates) -> list[Suspect]:
    """Every column upstream of the alert is a candidate. A table is as suspicious as its worst column."""
    results = list(results)
    best: dict[str, Suspect] = {}
    for node in {alert, *graph.upstream(alert)}:
        if "/" in node.table:  # a CTE or subquery, not a table
            continue
        suspect = _suspect(graph, node, results, rates)
        if node.table not in best or (suspect.score, str(node)) > (best[node.table].score, str(best[node.table].node)):
            best[node.table] = suspect
    return sorted(best.values(), key=lambda suspect: (-suspect.score, suspect.table))


def _suspect(graph: Graph, node: Node, results: list[Result], rates: Rates) -> Suspect:
    """The score is how much better "this node broke" explains the checks than "nothing broke"."""
    reach = relations(graph, node)
    score, explained, unexplained, healthy = 0.0, 0, 0, 0
    for result in results:
        relation = reach.get(result.check.node)
        chance = rates[relation, result.check.name] if relation else FAILS_ANYWAY
        if result.failed:
            score += log(chance / FAILS_ANYWAY)
            explained += relation is not None
            unexplained += relation is None
        else:
            score += log((1 - chance) / (1 - FAILS_ANYWAY))
            healthy += relation is not None
    return Suspect(node.table, node, score, explained, unexplained, healthy)


# Simpler rules. Each returns the set of tables it blames; more than one is a tie.

def ancestors(parents: Parents, table: str) -> dict[str, int]:
    """Upstream tables and their distance."""
    distance, waiting = {table: 0}, [table]
    while waiting:
        current = waiting.pop(0)
        for parent in sorted(parents.get(current, ())):
            if parent not in distance:
                distance[parent] = distance[current] + 1
                waiting.append(parent)
    return distance


def nearest_failing(parents: Parents, alert: Node, failing: set[str]) -> set[str]:
    distance = {table: steps for table, steps in ancestors(parents, alert.table).items() if steps and table in failing}
    closest = min(distance.values(), default=None)
    return {table for table, steps in distance.items() if steps == closest} or {alert.table}


def furthest_failing(parents: Parents, alert: Node, failing: set[str]) -> set[str]:
    """Failing tables with no failing table upstream of them."""
    upstream = [table for table in ancestors(parents, alert.table) if table in failing]
    return {table for table in upstream
            if not any(other in failing for other in ancestors(parents, table) if other != table)} or {alert.table}


def furthest_failing_by_column(parents: Parents, graph: Graph, alert: Node,
                               failing_nodes: set[Node]) -> set[str]:
    """The same rule, but a table counts only if the alert depends on a column of it that fails."""
    relevant = {node.table for node in {alert, *graph.upstream(alert)} if node in failing_nodes}
    return {table for table in relevant
            if not any(other in relevant for other in ancestors(parents, table) if other != table)} or {alert.table}
