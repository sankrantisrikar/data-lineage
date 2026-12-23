"""Ranks the tables that could have caused an alert, and three simpler rules to compare with."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import log

from .checks import Result
from .graph import VALUE, Graph, Node

# Chance that a check fails. Fixed before the first experiment, not tuned.
FAILS_BY_VALUE = 0.8  # it is downstream of the cause through values
FAILS_BY_FILTER = 0.3  # ... only through filters
FAILS_ANYWAY = 0.02  # it is not downstream of the cause


@dataclass(frozen=True)
class Suspect:
    table: str
    node: Node
    score: float
    explained: int  # failed checks downstream of the node
    unexplained: int  # failed checks that are not
    healthy: int  # passed checks downstream, which speak against it


def rank_causes(graph: Graph, alert: Node, results: Iterable[Result]) -> list[Suspect]:
    """Every column upstream of the alert is a candidate. A table is as suspicious as its worst column."""
    results = list(results)
    best: dict[str, Suspect] = {}
    for node in {alert, *graph.upstream(alert)}:
        if "/" in node.table:  # a CTE or subquery, not a table
            continue
        suspect = _suspect(graph, node, results)
        if node.table not in best or (suspect.score, str(node)) > (best[node.table].score, str(best[node.table].node)):
            best[node.table] = suspect
    return sorted(best.values(), key=lambda suspect: (-suspect.score, suspect.table))


def _suspect(graph: Graph, node: Node, results: list[Result]) -> Suspect:
    reach = graph.downstream(node) | {node: VALUE}
    score, explained, unexplained, healthy = 0.0, 0, 0, 0
    for result in results:
        kind = reach.get(result.check.node)
        chance = FAILS_ANYWAY if kind is None else FAILS_BY_VALUE if kind == VALUE else FAILS_BY_FILTER
        if result.failed:
            score += log(chance / FAILS_ANYWAY)
            explained += kind is not None
            unexplained += kind is None
        else:
            score += log((1 - chance) / (1 - FAILS_ANYWAY))
            healthy += kind is not None
    return Suspect(node.table, node, score, explained, unexplained, healthy)


# Simpler rules. Each returns the set of tables it blames; more than one is a tie.

def ancestors(parents: dict[str, set[str]], table: str) -> dict[str, int]:
    """Upstream tables and their distance."""
    distance, waiting = {table: 0}, [table]
    while waiting:
        current = waiting.pop(0)
        for parent in sorted(parents.get(current, ())):
            if parent not in distance:
                distance[parent] = distance[current] + 1
                waiting.append(parent)
    return distance


def nearest_failing(parents: dict[str, set[str]], alert: Node, failing: set[str]) -> set[str]:
    distance = {table: steps for table, steps in ancestors(parents, alert.table).items() if steps and table in failing}
    closest = min(distance.values(), default=None)
    return {table for table, steps in distance.items() if steps == closest} or {alert.table}


def furthest_failing(parents: dict[str, set[str]], alert: Node, failing: set[str]) -> set[str]:
    """Failing tables with no failing table upstream of them."""
    upstream = [table for table in ancestors(parents, alert.table) if table in failing]
    return {table for table in upstream
            if not any(other in failing for other in ancestors(parents, table) if other != table)} or {alert.table}


def furthest_failing_by_column(parents: dict[str, set[str]], graph: Graph, alert: Node,
                               failing_nodes: set[Node]) -> set[str]:
    """The same rule, but a table counts only if the alert depends on a column of it that fails."""
    relevant = {node.table for node in {alert, *graph.upstream(alert)} if node in failing_nodes}
    return {table for table in relevant
            if not any(other in relevant for other in ancestors(parents, table) if other != table)} or {alert.table}
