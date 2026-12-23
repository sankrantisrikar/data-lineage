"""The synthetic plant shop: builds it in DuckDB, breaks it on request, and draws its lineage graph."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import duckdb

from .graph import FILTER, ROWS, Edge, Graph, Node
from .resolve import QueryLineage, analyse

FOLDER = Path(__file__).resolve().parent.parent / "warehouse"
TODAY = "2026-06-30"
SOURCES = ["raw_orders", "raw_order_items", "raw_products", "raw_refunds", "raw_payments", "raw_customers",
           "raw_visits"]
MODELS = ["orders_clean", "order_lines", "refunds_by_order", "payments_by_order", "order_totals", "category_sales",
          "channel_conversion", "daily_sales", "customer_value", "unpaid_orders", "country_sales"]  # in build order
REPORTS = ["category_sales", "channel_conversion", "daily_sales", "unpaid_orders", "country_sales"]
DATE_COLUMN = {"raw_orders": "ordered_on", "raw_payments": "paid_on", "raw_refunds": "refunded_on",
               "raw_visits": "visited_on", "orders_clean": "ordered_on", "order_totals": "ordered_on",
               "daily_sales": "day", "unpaid_orders": "ordered_on"}
DATED_BY_ORDER = {"raw_order_items"}  # no date of its own; yesterday's copy is found through raw_orders


def model_sql(name: str) -> str:
    return (FOLDER / "models" / f"{name}.sql").read_text().strip()


@dataclass(frozen=True)
class Fault:
    table: str
    kind: str
    column: str | None = None

    def __str__(self) -> str:
        return f"{self.table}{'.' + self.column if self.column else ''}: {FAULTS[self.kind]}"


FAULTS = {
    "stale": "no new rows for three days",
    "lost_rows": "half of the rows are missing",
    "repeated_rows": "four rows in ten arrive twice",
    "not_rebuilt": "yesterday's copy was never replaced",
    "nulls": "four values in ten are empty",
    "wrong_unit": "values are 100 times too large",
    "renamed_values": "every text value changed to upper case",
    "column_removed": "the column was renamed",
}
COLUMN_FAULTS = {"nulls", "wrong_unit", "renamed_values", "column_removed"}


@dataclass
class Built:
    connection: duckdb.DuckDBPyConnection
    failed_models: dict[str, str]  # model -> error message. The table then still holds yesterday's rows


def build(seed: int = 1, faults: tuple[Fault, ...] = ()) -> Built:
    """Build yesterday's warehouse, load today's data, rebuild every model, and break what `faults` says."""
    connection = duckdb.connect(config={"threads": 1})
    connection.execute((FOLDER / "sources.sql").read_text().replace("$seed", str(seed)))
    connection.execute("CREATE SCHEMA today")
    for table in SOURCES:
        connection.execute(f"CREATE TABLE today.{table} AS FROM main.{table}")
    for table in DATED_BY_ORDER:  # before raw_orders itself loses today's rows
        connection.execute(f"DELETE FROM {table} WHERE order_id IN "
                           f"(SELECT order_id FROM raw_orders WHERE ordered_on = DATE '{TODAY}')")
    for table in SOURCES:
        if table in DATE_COLUMN:
            connection.execute(f"DELETE FROM {table} WHERE {DATE_COLUMN[table]} = DATE '{TODAY}'")
    for model in MODELS:
        connection.execute(f"CREATE TABLE {model} AS {model_sql(model)}")

    failed: dict[str, str] = {}
    for table in SOURCES:
        connection.execute(f"CREATE OR REPLACE TABLE {table} AS FROM today.{table}")
        _break(connection, table, faults)
    for model in MODELS:
        if Fault(model, "not_rebuilt") in faults:
            continue
        try:
            connection.execute(f"CREATE OR REPLACE TABLE {model} AS {model_sql(model)}")
        except duckdb.Error as error:
            failed[model] = str(error).split("\n")[0]
        _break(connection, model, faults)
    return Built(connection, failed)


def reports_that_differ(broken: Built, healthy: Built) -> list[str]:
    """Reports whose rows are not the same as in a healthy build, whether or not a check noticed."""
    def rows(built: Built, report: str) -> list[str]:
        return sorted(map(repr, built.connection.execute(f"FROM {report}").fetchall()))
    return [report for report in REPORTS if rows(broken, report) != rows(healthy, report)]


def _break(connection: duckdb.DuckDBPyConnection, table: str, faults: tuple[Fault, ...]) -> None:
    for fault in faults:
        if fault.table == table and fault.kind != "not_rebuilt":
            connection.execute(_damage_sql(fault))


def _damage_sql(fault: Fault) -> str:
    table, column = fault.table, fault.column
    chance = "hash(rowid, 'fault') % 10"
    return {
        "stale": f"DELETE FROM {table} WHERE {DATE_COLUMN.get(table)} > DATE '{TODAY}' - 3",
        "lost_rows": f"DELETE FROM {table} WHERE {chance} < 5",
        "repeated_rows": f"INSERT INTO {table} SELECT * FROM {table} WHERE {chance} < 4",
        "nulls": f"UPDATE {table} SET {column} = NULL WHERE {chance} < 4",
        "wrong_unit": f"UPDATE {table} SET {column} = {column} * 100",
        "renamed_values": f"UPDATE {table} SET {column} = upper({column})",
        "column_removed": f"ALTER TABLE {table} RENAME COLUMN {column} TO {column}_v2",
    }[fault.kind]


@cache
def column_types(seed: int = 1) -> dict[str, dict[str, str]]:
    """Table -> column -> "number", "text", "date" or "key", read from a healthy build."""
    rows = build(seed).connection.execute(
        "SELECT table_name, column_name, data_type FROM duckdb_columns() "
        "WHERE schema_name = 'main' AND NOT internal ORDER BY table_name, column_index").fetchall()
    types: dict[str, dict[str, str]] = {table: {} for table in SOURCES + MODELS}
    for table, column, kind in rows:
        types[table][column] = ("key" if column.endswith("_id") else "text" if kind == "VARCHAR"
                                else "date" if kind == "DATE" else "number")
    return types


def possible_faults() -> list[Fault]:
    """Every fault that makes sense for every table and column."""
    faults = []
    for table, columns in column_types().items():
        faults += [Fault(table, "lost_rows"), Fault(table, "repeated_rows")]
        if table in MODELS:
            faults.append(Fault(table, "not_rebuilt"))
        elif table in DATE_COLUMN:
            faults.append(Fault(table, "stale"))
        for column, kind in columns.items():
            faults.append(Fault(table, "nulls", column))
            faults += [Fault(table, "column_removed", column)] if table in SOURCES else []
            faults += [Fault(table, "wrong_unit", column)] if kind == "number" else []
            faults += [Fault(table, "renamed_values", column)] if kind == "text" else []
    return faults


@dataclass
class WarehouseLineage:
    graph: Graph  # all models joined: the output of one is the input of the next
    models: dict[str, QueryLineage]
    parents: dict[str, set[str]]  # model -> tables it reads directly


@cache
def warehouse_lineage() -> WarehouseLineage:
    """Found from the SQL alone. Only the column names of the source tables come from the database."""
    catalogue = {table: list(column_types()[table]) for table in SOURCES}
    models, parents = {}, {}
    graph = Graph(Edge(Node(table, ROWS), Node(table, column), FILTER)
                  for table in SOURCES for column in catalogue[table])
    for model in MODELS:
        models[model] = analyse(model_sql(model), catalogue, model)
        parents[model] = set().union(*(models[model].tables(column) for column in models[model].columns))
        catalogue[model] = models[model].columns
        for edge in models[model].graph.edges:
            graph.add(edge)
    return WarehouseLineage(graph, models, parents)


def with_failed_builds(lineage: WarehouseLineage, failed_models: list[str]) -> Graph:
    """When a model does not run, all its rows stay old. So everything it reads can now affect all its rows."""
    extra = [Edge(edge.source, Node(model, ROWS), FILTER, "build")
             for model in failed_models for edge in lineage.models[model].graph.edges
             if edge.source.table in lineage.parents[model]]
    return Graph(lineage.graph.edges + extra)
