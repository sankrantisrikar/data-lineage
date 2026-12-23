"""Data checks: freshness, columns, row counts, empty values and averages, on every table.

Limits come from healthy builds with other random data. They never see a fault.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from statistics import mean, stdev

import duckdb

from .graph import ROWS, Node
from .warehouse import DATE_COLUMN, MODELS, SOURCES, TODAY, Built, build, column_types

HISTORY_SEEDS = range(1001, 1021)
WIDTH = 4  # standard deviations
SMALLEST_BAND = 0.02  # never call a change below 2% a failure


@dataclass(frozen=True)
class Check:
    node: Node  # the column it is about, or "*" for the rows of the table
    name: str


@dataclass(frozen=True)
class Result:
    check: Check
    failed: bool
    detail: str


def all_checks() -> list[Check]:
    checks = []
    for table in SOURCES + MODELS:
        rows = Node(table, ROWS)
        checks.append(Check(rows, "row count"))
        checks += [Check(rows, "freshness")] if table in DATE_COLUMN else []
        checks += [Check(rows, "build")] if table in MODELS else []
        for column, kind in column_types()[table].items():
            checks += [Check(Node(table, column), "column exists"), Check(Node(table, column), "empty values")]
            checks += [Check(Node(table, column), "average")] if kind == "number" else []
            checks += [Check(Node(table, column), "known values")] if kind == "text" else []
    return checks


def measure(connection: duckdb.DuckDBPyConnection) -> dict[Check, float | frozenset]:
    """One query per table. A missing column gives no measurement."""
    found = {}
    present = {(table, column) for table, column in connection.execute(
        "SELECT table_name, column_name FROM duckdb_columns() WHERE schema_name = 'main'").fetchall()}
    for table in SOURCES + MODELS:
        wanted = []
        for check in all_checks():
            column = check.node.column
            if check.node.table != table or check.name in ("build", "column exists"):
                continue
            date = DATE_COLUMN.get(table)
            if (table, date if check.name == "freshness" else column) not in present and check.name != "row count":
                continue
            wanted.append((check, {
                "row count": "count(*)",
                "freshness": f"DATE '{TODAY}' - max({date})",
                "empty values": f"count(*) FILTER (WHERE {column} IS NULL) / greatest(count(*), 1)",
                "average": f"avg({column})",
                "known values": f"list(DISTINCT {column}) FILTER (WHERE {column} IS NOT NULL)",
            }[check.name]))
        row = connection.execute(f"SELECT {', '.join(sql for _, sql in wanted)} FROM {table}").fetchone()
        for (check, _), value in zip(wanted, row, strict=True):
            if value is not None:
                found[check] = frozenset(value) if isinstance(value, list) else float(value)
    return found


@cache
def limits() -> dict[Check, tuple[float, float] | frozenset]:
    history = [measure(build(seed).connection) for seed in HISTORY_SEEDS]
    result = {}
    for check in history[0]:
        values = [day[check] for day in history]
        if isinstance(values[0], frozenset):
            result[check] = frozenset().union(*values)
        else:
            middle = mean(values)
            width = max(WIDTH * stdev(values), SMALLEST_BAND * abs(middle), 0.001)
            result[check] = (middle - width, middle + width)
    return result


def run_checks(built: Built) -> list[Result]:
    measured = measure(built.connection)
    return [_judge(check, measured, built) for check in all_checks()]


def _judge(check: Check, measured: dict, built: Built) -> Result:
    table, column = check.node.table, check.node.column
    if check.name == "build":
        error = built.failed_models.get(table)
        return Result(check, error is not None, error or "ran")
    if check.name == "column exists":
        missing = Check(check.node, "empty values") not in measured
        return Result(check, missing, f"{column} is missing" if missing else "present")
    allowed = limits()[check]
    if check not in measured:
        return Result(check, check.name == "freshness" or check.name == "average", "nothing to measure")
    value = measured[check]
    if isinstance(allowed, frozenset):
        unknown = sorted(value - allowed)
        return Result(check, bool(unknown), f"new values: {', '.join(unknown)}" if unknown else "all known")
    low, high = allowed
    return Result(check, not low <= value <= high, f"{_text(value)}, expected {_text(low)} to {_text(high)}")


def _text(number: float) -> str:
    return f"{number:,.0f}" if abs(number) >= 100 else f"{number:.2f}".rstrip("0").rstrip(".")
