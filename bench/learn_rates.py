"""Measures how often each check fails when something upstream breaks, and saves the rates the app uses.

The builds here use other random data than the benchmark. The benchmark also leaves out the broken table itself.
"""
from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from lineage.checks import run_checks
from lineage.graph import ROWS, Node
from lineage.rootcause import RATES_FILE, Rates, relations
from lineage.warehouse import Fault, build, possible_faults, warehouse_lineage, with_failed_builds

SEEDS = (11, 12)
RELATIONS = ("here", "value", "filter")
CHECKS = ("row count", "freshness", "build", "column exists", "empty values", "average", "known values")
Counts = dict[str, tuple[Counter, Counter]]  # broken table -> (failures, checks), each by (relation, check name)


def one(job: tuple[Fault, int]) -> tuple[str, Counter, Counter]:
    fault, seed = job
    built = build(seed, (fault,))
    reach = relations(with_failed_builds(warehouse_lineage(), list(built.failed_models)),
                      Node(fault.table, fault.column or ROWS))
    failures, total = Counter(), Counter()
    for result in run_checks(built):
        if result.check.node in reach:
            key = reach[result.check.node], result.check.name
            total[key] += 1
            failures[key] += result.failed
    return fault.table, failures, total


def count_failures(pool: ProcessPoolExecutor) -> Counts:
    counts: Counts = {}
    for table, failures, total in pool.map(one, [(f, seed) for f in possible_faults() for seed in SEEDS], chunksize=4):
        old_failures, old_total = counts.get(table, (Counter(), Counter()))
        counts[table] = old_failures + failures, old_total + total
    return counts


def rates_without(counts: Counts, left_out: str | None = None) -> Rates:
    """One imagined failure and one imagined pass are added, so no rate is exactly 0 or 1."""
    failures = sum((counts[table][0] for table in counts if table != left_out), Counter())
    total = sum((counts[table][1] for table in counts if table != left_out), Counter())
    return {(relation, name): (failures[relation, name] + 1) / (total[relation, name] + 2)
            for relation in RELATIONS for name in CHECKS}


def main() -> None:
    with ProcessPoolExecutor(3) as pool:
        rates = rates_without(count_failures(pool))
    RATES_FILE.write_text(json.dumps({" / ".join(key): round(rate, 4) for key, rate in rates.items()}, indent=1) + "\n")
    print(f"Wrote {RATES_FILE}")


if __name__ == "__main__":
    main()
