import pytest

from lineage import views
from lineage.checks import run_checks
from lineage.graph import ROWS, Node
from lineage.rootcause import furthest_failing, nearest_failing, rank_causes, saved_rates
from lineage.warehouse import (
    MODELS,
    SOURCES,
    Fault,
    build,
    column_types,
    possible_faults,
    warehouse_lineage,
    with_failed_builds,
)


def failures(*faults, seed=1):
    built = build(seed, faults)
    return built, [result for result in run_checks(built) if result.failed]


def test_a_healthy_shop_passes_every_check():
    assert [failures(seed=seed)[1] for seed in (1, 2, 3)] == [[], [], []]


def test_lineage_finds_the_same_columns_as_the_database():
    for model in MODELS:
        assert warehouse_lineage().models[model].columns == list(column_types()[model])


def test_every_failed_check_was_predicted():
    """Break every table and column in every way. No check may fail where the lineage says nothing can change."""
    lineage, failed_checks = warehouse_lineage(), 0
    for fault in possible_faults():
        built, failed = failures(fault)
        graph = with_failed_builds(lineage, list(built.failed_models))
        reached = graph.downstream(Node(fault.table, fault.column or ROWS))
        surprises = [str(result.check.node) for result in failed
                     if result.check.node not in reached and result.check.node.table != fault.table]
        assert not surprises, f"{fault} changed {surprises}"
        failed_checks += len(failed)
    assert failed_checks > 900


def test_a_failed_model_keeps_yesterdays_rows():
    built, failed = failures(Fault("raw_orders", "column_removed", "status"))
    assert "status" in built.failed_models["orders_clean"]
    assert built.connection.execute("SELECT max(ordered_on)::VARCHAR FROM orders_clean").fetchone() == ("2026-06-29",)
    names = {result.check.name for result in failed if result.check.node.table == "orders_clean"}
    assert {"build", "freshness"} <= names


def suspects(alert, *faults):
    built = build(1, faults)
    results = run_checks(built)
    graph = with_failed_builds(warehouse_lineage(), list(built.failed_models))
    return rank_causes(graph, warehouse_lineage().parents, alert, results, saved_rates()), results


def test_the_cause_is_named_through_a_filter():
    ranked, results = suspects(Node("daily_sales", "revenue"), Fault("raw_orders", "renamed_values", "status"))
    assert str(ranked[0].node) == "raw_orders.status"
    failing = {result.check.node.table for result in results if result.failed}
    assert nearest_failing(warehouse_lineage().parents, Node("daily_sales", "revenue"), failing) == {"order_totals"}


def test_column_lineage_ignores_a_failure_that_cannot_matter():
    """Payments are broken too, but revenue does not use the amount paid."""
    alert = Node("daily_sales", "revenue")
    faults = Fault("raw_order_items", "wrong_unit", "unit_price"), Fault("raw_payments", "wrong_unit", "amount")
    ranked, results = suspects(alert, *faults)
    assert ranked[0].table == "raw_order_items"
    assert "raw_payments" not in [suspect.table for suspect in ranked if suspect.is_origin]
    failing = {result.check.node.table for result in results if result.failed}
    assert furthest_failing(warehouse_lineage().parents, alert, failing) == {"raw_order_items", "raw_payments"}


def test_a_lost_refund_is_not_noticed_by_any_report():
    shown = views.break_source("raw_refunds", "lost_rows", "")
    assert shown["alerts"] == [] and "daily_sales" in shown["reports_that_differ"]


def test_trace_ends_at_sources():
    shown = views.trace("daily_sales", "margin")
    values = {node for node, kind in shown["reached"].items() if kind == "value" and node.split(".")[0] in SOURCES}
    assert values == {"raw_order_items.quantity", "raw_order_items.unit_price", "raw_products.unit_cost",
                      "raw_refunds.amount"}
    assert shown["reached"]["raw_orders.status"] == "filter"


@pytest.mark.parametrize("table", MODELS)
def test_every_trace_can_be_drawn(table):
    known = {f"{name}.{column}" for name, columns in column_types().items() for column in [*columns, ROWS]}
    for column in column_types()[table]:
        shown = views.trace(table, column)
        assert set(shown["reached"]) <= known
        assert all({link["from"], link["to"]} <= known for link in shown["links"])
        assert all(step["marks"] for step in shown["steps"])
