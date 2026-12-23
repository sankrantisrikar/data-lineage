"""TPC-H and TPC-DS: queries we did not write. How many are supported, and does running them show a missed dependency?

DuckDB's own extensions supply the queries and the data. They are downloaded once, so this needs a network.
No query text or data is stored in this repository.
"""
from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from time import perf_counter

import duckdb

from lineage.errors import LineageError
from lineage.graph import VALUE
from lineage.resolve import analyse
from verify.running import plain

from .common import save

SUITES = {"tpch": ("dbgen", 0.01), "tpcds": ("dsdgen", 0.01)}
TRIALS = 2
_databases: dict[str, tuple] = {}


def open_suite(suite: str) -> tuple[duckdb.DuckDBPyConnection, dict[str, list[str]], dict[int, str]]:
    if suite not in _databases:
        generator, scale = SUITES[suite]
        connection = duckdb.connect(config={"threads": 1})
        connection.execute(f"INSTALL {suite}; LOAD {suite}; CALL {generator}(sf={scale})")
        catalogue = defaultdict(list)
        for table, column in connection.execute("SELECT table_name, column_name FROM duckdb_columns() "
                                                "WHERE NOT internal ORDER BY table_oid, column_index").fetchall():
            catalogue[table].append(column)
        queries = dict(connection.execute(f"SELECT query_nr, query FROM {suite}_queries()").fetchall())
        _databases[suite] = connection, dict(catalogue), queries
    return _databases[suite]


def shuffled(connection: duckdb.DuckDBPyConnection, table: str, column: str, seed: int) -> None:
    """Hide the table behind a copy in which one column is dealt out again at random."""
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table} AS
        WITH a AS (SELECT *, row_number() OVER (ORDER BY rowid) AS place FROM memory.main.{table}),
             b AS (SELECT {column} AS dealt, row_number() OVER (ORDER BY hash(rowid, {seed})) AS place
                   FROM memory.main.{table})
        SELECT a.* EXCLUDE (place) REPLACE (b.dealt AS {column}) FROM a JOIN b USING (place) ORDER BY place""")


def values(connection: duckdb.DuckDBPyConnection, sql: str) -> list[Counter]:
    cursor = connection.execute(sql)
    width, rows = len(cursor.description), cursor.fetchall()
    return [Counter(plain(row[i]) for row in rows) for i in range(width)]


def one(job: tuple[str, int]) -> dict:
    suite, number = job
    connection, catalogue, queries = open_suite(suite)
    sql = queries[number]
    result = {"suite": suite, "query": number}
    try:
        found = analyse(sql, catalogue)
    except LineageError as error:
        return result | {"refused": f"{type(error).__name__}: {error.reason}"}
    claims = [{str(node): kind for node, kind in found.sources(column).items()} for column in found.columns]
    before = values(connection, sql)
    seen: list[set[str]] = [set() for _ in before]
    runs, errors, rng = 0, 0, random.Random(number)
    for table, columns in catalogue.items():
        if not re.search(rf"\b{table}\b", sql, re.I):
            continue
        for column in columns:
            if not re.search(rf"\b{column}\b", sql, re.I):  # these suites never use *, except for count(*)
                continue
            for _ in range(TRIALS):
                shuffled(connection, table, column, rng.randrange(10**6))
                runs += 1
                try:
                    after = values(connection, sql)
                except duckdb.Error:
                    errors += 1
                    continue
                for sources, old, new in zip(seen, before, after, strict=True):
                    if old != new:
                        sources.add(f"{table}.{column}")
        connection.execute(f"DROP TABLE IF EXISTS temp.{table}")
    return result | {
        "outputs": len(claims), "rows": sum(before[0].values()), "runs": runs, "failed_runs": errors,
        "claimed": sum(map(len, claims)), "claimed_values": sum(kind == VALUE for c in claims for kind in c.values()),
        "seen": sum(map(len, seen)),
        "missed": [f"{column} depends on {source}" for column, claim, sources in
                   zip(found.columns, claims, seen, strict=True) for source in sorted(sources - set(claim))],
    }


def main() -> None:
    started = perf_counter()
    jobs = [(suite, number) for suite in SUITES for number in open_suite(suite)[2]]
    with ProcessPoolExecutor(3) as pool:
        done = list(pool.map(one, jobs, chunksize=4))
    summary = {}
    for suite in SUITES:
        mine = [result for result in done if result["suite"] == suite]
        checked = [result for result in mine if "refused" not in result]
        summary[suite] = {
            "queries": len(mine), "supported": len(checked),
            "refused_because": dict(Counter(result["refused"] for result in mine if "refused" in result)),
            "gave_no_rows": sum(result["rows"] == 0 for result in checked),
            **{key: sum(result[key] for result in checked) for key in ("outputs", "runs", "failed_runs", "claimed",
                                                                      "claimed_values", "seen")},
            "queries_with_a_missed_dependency": [result["query"] for result in checked if result["missed"]],
        }
    save("public_queries", {"summary": summary, "scale": {suite: scale for suite, (_, scale) in SUITES.items()},
                            "trials": TRIALS, "minutes": round((perf_counter() - started) / 60, 1), "queries": done})


if __name__ == "__main__":
    main()
