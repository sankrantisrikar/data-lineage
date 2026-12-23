"""Finds dependencies by running the query, with no knowledge of SQL.

Fill small tables with random rows, run the query in DuckDB, change one source column, run it again.
- Change check: if the values in an output column change, it depends on that source column.
- Marker check: put huge numbers or a marked text in the source column. If they come out, a value got through.

This file must not import anything from `lineage`. Its worth is that it cannot share a mistake with the engine.
"""
from __future__ import annotations

import random
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

import duckdb

Schema = Mapping[str, Mapping[str, str]]  # table -> column -> "int" or "text"
Rows = dict[str, dict[str, list]]  # table -> column -> values

ROW_COUNT = 9
LARGEST_NORMAL = 100_000  # outputs of unmarked data stay below this, or the marker check is skipped
MARKER_NUMBER = 1_000_000_000
MARKER_TEXT = "\u2691"


@dataclass
class Seen:
    changed: dict[str, set[str]] = field(default_factory=dict)  # output -> "table.column" of sources
    marked: dict[str, set[str]] = field(default_factory=dict)
    runs: int = 0
    failed_runs: int = 0


def read_schema(schema_sql: str) -> dict[str, dict[str, str]]:
    return {table: {name: "int" if kind == "INTEGER" else "text" for name, kind in re.findall(r"(\w+) ([A-Z]+)", body)}
            for table, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\);", schema_sql, re.S)}


def random_value(kind: str, rng: random.Random):
    if rng.random() < 0.08:
        return None
    return rng.randint(0, 7) if kind == "int" else rng.choice("abcd")


def random_rows(schema: Schema, rng: random.Random) -> Rows:
    return {table: {name: [random_value(kind, rng) for _ in range(ROW_COUNT)] for name, kind in columns.items()}
            for table, columns in schema.items()}


def store(connection: duckdb.DuckDBPyConnection, table: str, columns: Mapping[str, str], data: dict[str, list]) -> None:
    types = ", ".join(f"{name} {'BIGINT' if kind == 'int' else 'VARCHAR'}" for name, kind in columns.items())
    connection.execute(f"CREATE OR REPLACE TABLE {table} ({types})")
    rows = list(zip(*data.values(), strict=True))
    marks = "(" + ", ".join("?" * len(columns)) + ")"
    connection.execute(f"INSERT INTO {table} VALUES {', '.join([marks] * len(rows))}", [v for row in rows for v in row])


def run(connection: duckdb.DuckDBPyConnection, sql: str) -> list[list]:
    """The result as columns, by position."""
    cursor = connection.execute(sql)
    width = len(cursor.description)
    rows = cursor.fetchall()
    return [[plain(row[i]) for row in rows] for i in range(width)]


def plain(value):
    """Adding the same floats in another order may change the last digits. That is not a dependency."""
    return float(f"{float(value):.9g}") if isinstance(value, float | Decimal) else value


def is_marked(value) -> bool:
    if isinstance(value, bool):
        return False
    return abs(value) > 10 * LARGEST_NORMAL if isinstance(value, int | float) else MARKER_TEXT in str(value)


def looks_normal(result: list[list]) -> bool:
    return all(abs(value) < LARGEST_NORMAL for column in result for value in column if isinstance(value, int | float))


def new_values(old: list, kind: str, rng: random.Random) -> list:
    """Redraw the whole column, or only one row. Small changes reach conditions that big ones destroy."""
    if rng.random() < 0.5:
        return [random_value(kind, rng) for _ in old]
    values = list(old)
    values[rng.randrange(len(old))] = random_value(kind, rng)
    return values


def marked_values(old: list, kind: str, rng: random.Random) -> list:
    """Mark about half of the rows, so that the others still join and pass filters."""
    def mark(value):
        return MARKER_NUMBER + rng.randint(0, 7) if kind == "int" else f"{value or 'a'}{MARKER_TEXT}"
    return [mark(value) if rng.random() < 0.5 else value for value in old]


def observe(sql: str, outputs: list[str], schema: Schema, seed: int, trials: int = 8) -> Seen:
    """Try each source column `trials` times, each time from fresh random tables."""
    rng = random.Random(seed)
    seen = Seen({name: set() for name in outputs}, {name: set() for name in outputs})
    used = {table: columns for table, columns in schema.items() if re.search(rf"\b{table}\b", sql, re.I)}
    connection = duckdb.connect(config={"threads": 1})
    for _ in range(trials):
        data = random_rows(used, rng)
        for table, columns in used.items():
            store(connection, table, columns, data[table])
        before = run(connection, sql)
        assert len(before) == len(outputs), f"{len(before)} columns came out, {len(outputs)} were expected"
        normal = looks_normal(before)
        for table, columns in used.items():
            for name, kind in columns.items():
                for change, found in ((new_values, seen.changed), (marked_values, seen.marked)):
                    if change is marked_values and not normal:
                        continue
                    store(connection, table, columns, data[table] | {name: change(data[table][name], kind, rng)})
                    seen.runs += 1
                    try:
                        after = run(connection, sql)
                    except duckdb.Error:  # for example, a marker too large for its type
                        seen.failed_runs += 1
                        continue
                    for output, old, new in zip(outputs, before, after, strict=True):
                        differs = Counter(old) != Counter(new)
                        if differs:
                            seen.changed[output].add(f"{table}.{name}")
                        if found is seen.marked and any(value is not None and is_marked(value) for value in new):
                            found[output].add(f"{table}.{name}")
            store(connection, table, columns, data[table])
    connection.close()
    return seen
