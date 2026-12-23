"""Compares what the engine claims with what running the query shows."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import duckdb

from lineage.fixtures import SCHEMA_SQL, catalogue
from lineage.graph import VALUE
from lineage.resolve import analyse

from .generate import generate
from .running import observe, read_schema

SCHEMA = read_schema(SCHEMA_SQL)
Claims = dict[str, dict[str, str]]  # output -> {"table.column": kind}


@dataclass
class Comparison:
    sql: str
    claims: Claims
    changed: dict[str, set[str]]
    marked: dict[str, set[str]]
    runs: int
    missed: list[str] = field(default_factory=list)  # seen when running, but not claimed

    def count_missed(self, claims: Claims) -> tuple[int, int]:
        """(dependencies missed, values missed or called a filter) for any method's claims."""
        dependencies = sum(len(seen - set(claims.get(output, {}))) for output, seen in self.changed.items())
        values = sum(len(seen - values_in(claims.get(output, {}))) for output, seen in self.marked.items())
        return dependencies, values


def values_in(claims: dict[str, str]) -> set[str]:
    return {source for source, kind in claims.items() if kind == VALUE}


def engine_claims(sql: str) -> Claims:
    found = analyse(sql, catalogue())
    return {output: {str(node): kind for node, kind in found.sources(output).items()} for output in found.columns}


def compare(sql: str, seed: int, trials: int, analyser: Callable[[str], Claims] = engine_claims) -> Comparison | None:
    """None if DuckDB rejects the query. Refusals by the analyser are not caught."""
    try:
        with duckdb.connect() as connection:
            connection.execute(SCHEMA_SQL)
            connection.execute(f"EXPLAIN {sql}")
    except duckdb.Error:
        return None
    claims = analyser(sql)
    try:
        seen = observe(sql, list(claims), SCHEMA, seed, trials)
    except duckdb.ConversionException:  # a text compared with a number, found only when it runs
        return None
    missed = []
    for output, sources in claims.items():
        unclaimed = seen.changed[output] - set(sources)
        not_a_value = seen.marked[output] - values_in(sources)
        missed += [f"{output} depends on {source}" for source in sorted(unclaimed)]
        missed += [f"{output} gets a value from {source}" for source in sorted(not_a_value)]
    return Comparison(sql, claims, seen.changed, seen.marked, seen.runs, missed)


def compare_generated(seed: int, trials: int = 5,
                      analyser: Callable[[str], Claims] = engine_claims) -> Comparison | None:
    sql, outputs = generate(SCHEMA, seed)
    result = compare(sql, seed, trials, analyser)
    if result and list(result.claims) != outputs:
        result.missed.append(f"expected outputs {outputs}, got {list(result.claims)}")
    return result
