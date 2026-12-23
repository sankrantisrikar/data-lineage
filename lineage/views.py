"""Turns lineage, checks and suspects into plain data for the page. No web code here."""
from __future__ import annotations

from functools import lru_cache

from .checks import Result, all_checks, run_checks
from .errors import LineageError
from .graph import FILTER, ROWS, VALUE, Edge, Graph, Node
from .resolve import analyse
from .rootcause import nearest_failing, rank_causes, saved_rates
from .warehouse import (
    FAULTS,
    MODELS,
    REPORTS,
    SOURCES,
    Built,
    Fault,
    build,
    column_types,
    model_sql,
    possible_faults,
    reports_that_differ,
    warehouse_lineage,
    with_failed_builds,
)

EXAMPLES = {
    "Supported": """WITH spend AS (
  SELECT customer_id, sum(net) AS total
  FROM order_totals
  WHERE ordered_on >= DATE '2026-06-01'
  GROUP BY customer_id
)
SELECT c.country, sum(s.total) AS june_revenue
FROM spend AS s
JOIN raw_customers AS c USING (customer_id)
GROUP BY c.country""",
    "Not supported": """SELECT category, sum(revenue) AS revenue
FROM order_lines
GROUP BY ROLLUP (category)""",
    "Ambiguous name": """SELECT order_id, paid
FROM order_totals
JOIN payments_by_order
  ON order_totals.order_id = payments_by_order.order_id""",
    "A trap": """SELECT order_id AS customer_id, net AS gross
FROM order_totals
WHERE gross > 100""",
}


class BadRequest(ValueError):
    pass


def warehouse() -> dict:
    """Every table with its columns and its place on the map."""
    lineage = warehouse_lineage()
    depth = {table: 0 for table in SOURCES}
    for model in MODELS:
        depth[model] = 1 + max(depth[parent] for parent in lineage.parents[model])
    return {
        "tables": [{"name": table, "kind": "source" if table in SOURCES else "report" if table in REPORTS else "model",
                    "depth": depth[table], "columns": list(column_types()[table])} for table in SOURCES + MODELS],
        "sql": {model: model_sql(model) for model in MODELS},
        "checks": len(all_checks()),
        "faults": [{"table": f.table, "kind": f.kind, "column": f.column, "text": FAULTS[f.kind]}
                   for f in possible_faults() if f.table in SOURCES],
        "examples": EXAMPLES,
    }


@lru_cache(maxsize=200)
def trace(table: str, column: str) -> dict:
    """The way back from one column: the columns on it, the links between tables, and the SQL behind each link."""
    if column not in column_types().get(table, {}):
        raise BadRequest("There is no such column.")
    lineage = warehouse_lineage()
    start = Node(table, column)
    reached = lineage.graph.upstream(start)
    steps = []
    for model in reversed(MODELS):
        targets = [node for node in (start, *reached) if node.table == model and node.column != ROWS]
        if targets:
            steps.append({"model": model, "marks": marks(lineage.models[model].graph, start, reached),
                          "columns": {node.column: reached.get(node, VALUE) for node in targets}})
    return {"start": str(start), "reached": on_the_map(reached), "links": links(reached | {start: VALUE}),
            "steps": steps}


def on_the_map(reached: dict[Node, str]) -> dict[str, str]:
    """Without the CTEs and subqueries inside a model."""
    return {str(node): kind for node, kind in reached.items() if "/" not in node.table}


def links(reached: dict[Node, str]) -> list[dict]:
    """Direct links between tables, where both ends are on the way."""
    found = []
    for model, lineage in warehouse_lineage().models.items():
        for column in [*lineage.columns, ROWS]:
            target = Node(model, column)
            if target not in reached:
                continue
            for source, kind in lineage.graph.upstream(target).items():
                if source in reached and source.table in warehouse_lineage().parents[model]:
                    found.append({"from": str(source), "to": str(target), "kind": kind})
    return found


def marks(graph: Graph, start: Node, reached: dict[Node, str]) -> list[dict]:
    """The pieces of one query that are on the way. A piece that carries any value counts as a value."""
    pieces: dict[tuple[int, int], dict] = {}
    for edge in graph.edges:
        if edge.source not in reached or not (edge.target == start or edge.target in reached) or not edge.fragment:
            continue
        if edge.source.column == ROWS:  # this says only "it reads this table"
            continue
        kind = _kind_on_the_way(edge, start, reached)
        piece = pieces.setdefault(edge.fragment, {"start": edge.fragment[0], "end": edge.fragment[1], "kind": kind,
                                                  "clause": edge.clause, "names": []})
        piece["kind"] = VALUE if VALUE in (kind, piece["kind"]) else FILTER
        name = {"start": edge.at[0], "end": edge.at[1], "kind": kind}
        if name not in piece["names"]:
            piece["names"].append(name)
    return sorted(pieces.values(), key=lambda piece: (piece["start"], -piece["end"]))


def _kind_on_the_way(edge: Edge, start: Node, reached: dict[Node, str]) -> str:
    target_kind = VALUE if edge.target == start else reached[edge.target]
    return VALUE if edge.kind == VALUE and target_kind == VALUE else FILTER


@lru_cache(maxsize=1)
def healthy_shop() -> Built:
    return build(1)


@lru_cache(maxsize=200)
def break_source(table: str, kind: str, column: str | None) -> dict:
    """Break one source for real, rebuild the shop, run every check, and rank the suspects for each alert."""
    fault = Fault(table, kind, column or None)
    if table not in SOURCES or fault not in possible_faults():
        raise BadRequest("There is no such failure.")
    lineage = warehouse_lineage()
    built = build(1, (fault,))
    graph = with_failed_builds(lineage, list(built.failed_models)) if built.failed_models else lineage.graph
    results = run_checks(built)
    failed = [result for result in results if result.failed]
    node = Node(table, fault.column or ROWS)
    reached = graph.downstream(node)
    return {
        "fault": {"table": table, "kind": kind, "column": fault.column, "text": FAULTS[kind]},
        "node": str(node), "reached": on_the_map(reached), "links": links(reached | {node: VALUE}),
        "failed": [{"node": str(r.check.node), "check": r.check.name, "detail": r.detail} for r in failed],
        "checks": len(results), "outside": [str(r.check.node) for r in failed
                                            if r.check.node not in reached and r.check.node.table != table],
        "alerts": alerts(graph, failed, results), "reports_that_differ": reports_that_differ(built, healthy_shop()),
    }


def alerts(graph: Graph, failed: list[Result], results: list[Result]) -> list[dict]:
    """One entry for each report column with a failed check, with the first three suspects."""
    parents = warehouse_lineage().parents
    failing_tables = {result.check.node.table for result in failed}
    found = {}
    for result in failed:
        node = result.check.node
        if node.table in REPORTS and str(node) not in found:
            suspects = rank_causes(graph, parents, node, results, saved_rates())[:3]
            found[str(node)] = {
                "node": str(node), "check": result.check.name, "detail": result.detail,
                "nearest": sorted(nearest_failing(parents, node, failing_tables)),
                "suspects": [{"table": s.table, "node": str(s.node), "is_origin": s.is_origin, "explained": s.explained,
                              "unexplained": s.unexplained, "healthy": s.healthy} for s in suspects]}
    return list(found.values())


def analyse_text(sql: str) -> dict:
    """Lineage of any query over the shop's tables, or the refusal."""
    catalogue = {table: list(columns) for table, columns in column_types().items()}
    try:
        found = analyse(sql, catalogue)
    except LineageError as error:
        return {"sql": sql, "refused": type(error).__name__, "reason": error.reason, "line": error.line,
                "column": error.column}
    return {"sql": sql, "columns": [
        {"name": column, "sources": {str(node): kind for node, kind in found.sources(column).items()},
         "marks": marks(found.graph, Node(found.name, column), found.graph.upstream(Node(found.name, column)))}
        for column in found.columns]}


