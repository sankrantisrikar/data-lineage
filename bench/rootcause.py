"""Breaks the plant shop in every possible way, picks one alert on a report, and asks each rule for the cause.

A rule that names several tables shares its credit between them. All conditions use the same faults and alerts.
"""
from __future__ import annotations

import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from time import perf_counter

from lineage.checks import Result, run_checks
from lineage.graph import Node
from lineage.rootcause import (
    Rates,
    Suspect,
    furthest_failing,
    furthest_failing_by_column,
    nearest_failing,
    rank_by_score,
    rank_causes,
)
from lineage.warehouse import (
    MODELS,
    REPORTS,
    SOURCES,
    Fault,
    build,
    possible_faults,
    warehouse_lineage,
    with_failed_builds,
)

from .common import resample, save, sign_test
from .learn_rates import count_failures, rates_without

METHODS = ["ranking", "score only", "nearest", "furthest", "furthest by column"]
CONDITIONS = ["one fault", "plus an unrelated fault", "40% of tables unchecked", "both"]
UNCHECKED = 0.4
SEEDS = (31, 32)  # used nowhere else: the rates come from 11 and 12, earlier versions used 1, 2, 21 and 22


def tied_for_first(suspects: list[Suspect]) -> set[str]:
    return {suspect.table for suspect in suspects if suspects[0].score - suspect.score < 1e-9}


def blamed(results: list[Result], failed_models: list[str], alert: Node,
           rates: Rates) -> tuple[dict[str, set[str]], list[str]]:
    """What each rule blames, and the full order of the ranking."""
    lineage = warehouse_lineage()
    graph = with_failed_builds(lineage, failed_models)
    suspects = rank_causes(graph, lineage.parents, alert, results, rates)
    by_score = rank_by_score(graph, alert, results, rates)
    failing_nodes = {result.check.node for result in results if result.failed}
    failing_tables = {node.table for node in failing_nodes}
    return {
        "ranking": tied_for_first([suspect for suspect in suspects if suspect.is_origin] or suspects),
        "score only": tied_for_first(by_score),
        "nearest": nearest_failing(lineage.parents, alert, failing_tables),
        "furthest": furthest_failing(lineage.parents, alert, failing_tables),
        "furthest by column": furthest_failing_by_column(lineage.parents, graph, alert, failing_nodes),
    }, [suspect.table for suspect in suspects]


def one(job: tuple[Fault, int, Rates]) -> dict:
    fault, seed, rates = job
    rng = random.Random(f"{fault} {seed}")
    case = {"fault": str(fault), "kind": fault.kind, "table": fault.table, "seed": seed}
    alone = build(seed, (fault,))
    results = run_checks(alone)
    failed = [result for result in results if result.failed]
    alerts = [result for result in failed if result.check.node.table in REPORTS]
    case |= {"failed_checks": len(failed), "noticed_at_fault": any(r.check.node.table == fault.table for r in failed)}
    if not alerts:
        return case | {"alert": None}
    alert = rng.choice(alerts).check
    hidden = {table for table in SOURCES + MODELS if table not in REPORTS and rng.random() < UNCHECKED}

    others = [other for other in possible_faults() if other.table != fault.table]
    rng.shuffle(others)
    for other in others:  # find one that leaves this alert alone, but keeps the alert when both happen
        second = {result.check: result.failed for result in run_checks(build(seed, (other,)))}
        if second[alert] or not any(second.values()):
            continue
        both = build(seed, (fault, other))
        both_results = run_checks(both)
        if any(result.check == alert and result.failed for result in both_results):
            break
    else:
        raise RuntimeError(f"no unrelated fault for {fault}")

    def visible(checked: list[Result]) -> list[Result]:
        return [result for result in checked if result.check.node.table not in hidden]

    credit, places = {}, {}
    for condition, checked, build_errors in zip(
            CONDITIONS, [results, both_results, visible(results), visible(both_results)],
            [alone.failed_models, both.failed_models] * 2, strict=True):
        known_errors = [model for model in build_errors if any(r.check.node.table == model for r in checked)]
        answers, order = blamed(checked, known_errors, alert.node, rates)
        credit[condition] = {method: (fault.table in tables) / len(tables) for method, tables in answers.items()}
        places[condition] = order.index(fault.table) + 1 if fault.table in order else None
    return case | {"alert": f"{alert.node} {alert.name}", "second_fault": str(other), "unchecked": sorted(hidden),
                   "credit": credit, "place": places}


def average(cases: list[dict], condition: str, method: str) -> float:
    return sum(case["credit"][condition][method] for case in cases) / len(cases)


def main() -> None:
    started = perf_counter()
    with ProcessPoolExecutor(3) as pool:
        counts = count_failures(pool)  # each case uses rates learned from faults in the other tables only
        jobs = [(fault, seed, rates_without(counts, left_out=fault.table))
                for fault in possible_faults() for seed in SEEDS]
        cases = list(pool.map(one, jobs, chunksize=4))
        healthy = list(pool.map(count_false_alarms, range(5001, 5041)))
    ranked = [case for case in cases if case["alert"]]
    table = {}
    for condition in CONDITIONS:
        table[condition] = {}
        for method in METHODS:
            better = sum(c["credit"][condition]["ranking"] > c["credit"][condition][method] for c in ranked)
            worse = sum(c["credit"][condition]["ranking"] < c["credit"][condition][method] for c in ranked)
            table[condition][method] = {
                "first": average(ranked, condition, method),
                "first_95": resample(ranked, lambda chosen, c=condition, m=method: average(chosen, c, m), 1000),
                "ranking_better": better, "ranking_worse": worse, "p": sign_test(better, worse)}
        table[condition]["ranking"]["in_first_three"] = sum(
            (case["place"][condition] or 99) <= 3 for case in ranked) / len(ranked)
    by_kind = {}
    for kind in sorted({case["kind"] for case in cases}):
        mine = [case for case in cases if case["kind"] == kind]
        by_kind[kind] = {"cases": len(mine),
                         "noticed_at_the_broken_table": sum(case["noticed_at_fault"] for case in mine),
                         "noticed_anywhere": sum(case["failed_checks"] > 0 for case in mine),
                         "reached_a_report": sum(case["alert"] is not None for case in mine),
                         "ranking_first": {condition: average([c for c in mine if c["alert"]], condition, "ranking")
                                           for condition in CONDITIONS} if any(c["alert"] for c in mine) else None}
    save("rootcause", {
        "faults": len(possible_faults()), "cases": len(cases), "cases_with_an_alert": len(ranked),
        "noticed_anywhere": sum(case["failed_checks"] > 0 for case in cases), "accuracy": table, "by_kind": by_kind,
        "healthy_builds": {"builds": len(healthy), "checks": sum(total for _, total in healthy),
                           "false_alarms": sum(false for false, _ in healthy)},
        "blamed_wrongly_with_one_fault": dict(Counter(
            case["kind"] for case in ranked if case["credit"]["one fault"]["ranking"] < 1)),
        "minutes": round((perf_counter() - started) / 60, 1), "all_cases": cases})


def count_false_alarms(seed: int) -> tuple[int, int]:
    results = run_checks(build(seed))
    return sum(result.failed for result in results), len(results)


if __name__ == "__main__":
    main()
