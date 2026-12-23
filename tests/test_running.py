"""Checks the engine, and the labels, against what happens when a query runs."""
import ast
from pathlib import Path

import pytest

from lineage.fixtures import labelled
from verify import running
from verify.compare import compare, compare_generated, engine_claims


@pytest.mark.parametrize("first", range(0, 80, 20))
def test_generated_queries_show_no_missed_dependency(first):
    done = [compare_generated(seed, trials=4) for seed in range(first, first + 20)]
    done = [result for result in done if result]
    assert len(done) >= 15, "DuckDB rejected too many queries"
    for result in done:
        assert not result.missed, f"{result.missed}\n{result.sql}"


def test_running_does_not_contradict_the_labels():
    """The labels are checked here without the engine."""
    seen_something = 0
    for number, query in enumerate(labelled()):
        result = compare(query.sql, seed=number, trials=6, analyser=lambda sql, query=query: query.expected)
        assert not result.missed, (query.name, result.missed)
        seen_something += any(result.changed.values())
    assert seen_something == len(labelled())


def without(kind):
    def analyser(sql):
        return {output: {source: found for source, found in sources.items() if found != kind}
                for output, sources in engine_claims(sql).items()}
    return analyser


@pytest.mark.parametrize("kind", ["value", "filter"])
def test_the_check_notices_missing_dependencies(kind):
    """A check that never fails proves nothing. Drop one kind of answer and it must complain."""
    caught = [compare_generated(seed, trials=3, analyser=without(kind)) for seed in range(12)]
    assert sum(bool(result and result.missed) for result in caught) >= 8


def test_the_check_notices_a_value_called_a_filter():
    def wrong(sql):
        return {output: dict.fromkeys(sources, "filter") for output, sources in engine_claims(sql).items()}
    result = compare("SELECT sum(amount) AS total FROM orders", seed=1, trials=3, analyser=wrong)
    assert result.missed == ["total gets a value from orders.amount"]


def test_known_blind_spots():
    """The documented limits of running: a cancelled value, and a swap of two rows."""
    cancelled = compare("SELECT amount - amount AS zero FROM orders WHERE amount IS NOT NULL", seed=1, trials=5)
    assert "orders.amount" in cancelled.claims["zero"]
    hidden = compare("SELECT amount > 100 AS big FROM orders", seed=1, trials=5)
    assert hidden.claims["big"] == {"orders.amount": "value"} and hidden.marked["big"] == set()


def test_the_check_shares_no_code_with_the_engine():
    tree = ast.parse(Path(running.__file__).read_text())
    imported = {name.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for name in node.names}
    imported |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"lineage", "sqlglot", ""}
