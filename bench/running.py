"""Checks many generated queries by running them, and counts what each method missed.

  python -m bench.running [queries] [trials]
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from time import perf_counter

from lineage.errors import LineageError
from verify.baselines import by_name, by_sqlglot
from verify.compare import SCHEMA, compare_generated, values_in

from .common import save, wilson

FIRST_SEED = 100_000  # the tests and development used seeds below 10,000


def one(job: tuple[int, int]) -> dict | None:
    seed, trials = job
    try:
        result = compare_generated(seed, trials)
    except LineageError as error:
        return {"seed": seed, "refused": str(error)}
    if result is None:
        return None
    outputs = list(result.claims)
    try:
        sqlglot, sqlglot_failed = by_sqlglot(result.sql, SCHEMA), False
    except Exception:  # it raises many types
        sqlglot, sqlglot_failed = {}, True
    claims = {"engine": result.claims, "sqlglot": sqlglot, "names": by_name(result.sql, outputs, SCHEMA)}
    return {
        "seed": seed, "outputs": len(outputs), "runs": result.runs, "problems": result.missed,
        "seen": sum(map(len, result.changed.values())), "seen_values": sum(map(len, result.marked.values())),
        "claimed": sum(map(len, result.claims.values())),
        "claimed_and_seen": sum(len(result.changed[o] & set(result.claims[o])) for o in outputs),
        "claimed_values": sum(len(values_in(result.claims[o])) for o in outputs),
        "claimed_values_and_seen": sum(len(result.marked[o] & values_in(result.claims[o])) for o in outputs),
        "missed": {name: result.count_missed(claim) for name, claim in claims.items()},
        "sqlglot_failed": sqlglot_failed,
        "joins": result.sql.count("JOIN"), "selects": result.sql.count("SELECT"),
    }


def main() -> None:
    queries = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    trials = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    started = perf_counter()
    with ProcessPoolExecutor(3) as pool:
        everything = list(pool.map(one, [(FIRST_SEED + i, trials) for i in range(queries)], chunksize=10))
    refused = [result for result in everything if result and "refused" in result]
    done = [result for result in everything if result and "refused" not in result]

    def total(key: str) -> int:
        return sum(result[key] for result in done)

    bad = [{"seed": result["seed"], "problems": result["problems"]} for result in done if result["problems"]]
    save("running", {
        "generated": queries, "rejected_by_duckdb": everything.count(None), "refused_by_engine": refused,
        "checked": len(done), "trials": trials,
        "outputs": total("outputs"), "query_runs": total("runs"), "average_selects": total("selects") / len(done),
        "average_joins": total("joins") / len(done),
        "queries_with_a_missed_dependency": len(bad), "share_95": wilson(len(bad), len(done)), "examples": bad[:10],
        **{key: total(key) for key in ("seen", "seen_values", "claimed", "claimed_and_seen", "claimed_values",
                                       "claimed_values_and_seen", "sqlglot_failed")},
        "missed": {method: {"dependencies": sum(result["missed"][method][0] for result in done),
                            "values": sum(result["missed"][method][1] for result in done)}
                   for method in ("engine", "sqlglot", "names")},
        "minutes": round((perf_counter() - started) / 60, 1),
    })


if __name__ == "__main__":
    main()
