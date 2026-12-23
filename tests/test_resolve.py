import duckdb
import pytest

from lineage.errors import Unresolved, Unsupported
from lineage.fixtures import SCHEMA_SQL, catalogue, labelled, refused
from lineage.resolve import Resolver, analyse
from verify.compare import compare, engine_claims

TABLES = catalogue()


def sources(sql, output):
    return engine_claims(sql)[output]


# Each pair of queries differs only in what a repeated name means. DuckDB is asked as well.
NAME_RULES = [
    ("where: the column", "SELECT amount AS day FROM orders WHERE day > 3",
     {"orders.amount": "value", "orders.day": "filter"}),
    ("group by: the column", "SELECT max(amount) AS day FROM orders GROUP BY day",
     {"orders.amount": "value", "orders.day": "filter"}),
    ("qualify: the column", "SELECT amount AS day FROM orders QUALIFY rank() OVER (ORDER BY day) < 3",
     {"orders.amount": "value", "orders.day": "filter"}),
    ("having: the alias", "SELECT max(amount) AS day FROM orders GROUP BY id HAVING day > 3",
     {"orders.amount": "value", "orders.id": "filter"}),
    ("having, inside an aggregate: the column", "SELECT max(amount) AS day FROM orders GROUP BY id HAVING max(day) > 3",
     {"orders.amount": "value", "orders.id": "filter", "orders.day": "filter"}),
    ("having, a grouping column: the column", "SELECT max(amount) AS id FROM orders GROUP BY id HAVING id > 3",
     {"orders.amount": "value", "orders.id": "filter"}),
    ("order by a name: the alias", "SELECT amount AS day FROM orders ORDER BY day LIMIT 2", {"orders.amount": "value"}),
    ("order by an expression: the column", "SELECT amount AS day FROM orders ORDER BY day + 0, amount LIMIT 2",
     {"orders.amount": "value", "orders.day": "filter"}),
]


@pytest.mark.parametrize(("sql", "expected"), [rule[1:] for rule in NAME_RULES], ids=[rule[0] for rule in NAME_RULES])
def test_alias_or_column(sql, expected):
    (output,) = engine_claims(sql)
    assert sources(sql, output) == expected
    seen = compare(sql, seed=5, trials=25)
    assert seen.changed[output] == set(expected), "running the query shows a different set"


def test_every_edge_points_at_the_sql_that_caused_it():
    """The text at each position must be the name of the source column, or an accepted stand-in."""
    checked = 0
    for query in labelled():
        for edge in analyse(query.sql, TABLES).graph.edges:
            if edge.at is None:
                continue
            text = query.sql[slice(*edge.at)].lower()
            named = text.split(".")[-1].strip() == edge.source.column
            stand_in = ("*" in text or text.isdigit() or edge.source.column == "*" or "/" in edge.source.table
                        or edge.source.table == "query" or text in ("union", "except", "intersect"))
            assert named or stand_in, (query.name, edge, text)
            start, end = edge.fragment
            assert start <= edge.at[0] < end
            checked += named
    assert checked > 200


def test_a_reference_that_is_skipped_stops_the_answer(monkeypatch):
    """The accounting guard: pretend that a developer forgot the WHERE clause."""
    original = Resolver.clause
    monkeypatch.setattr(Resolver, "clause", lambda self, node, part, *rest: None if part == "where"
                        else original(self, node, part, *rest))
    with pytest.raises(Unsupported, match="never resolved"):
        analyse("SELECT id FROM orders WHERE amount > 1", TABLES)


def test_names_ignore_case():
    assert sources('SELECT O.Amount AS Total FROM Orders o WHERE "STATUS" = \'a\'', "total") == {
        "orders.amount": "value", "orders.status": "filter"}


def test_a_table_with_no_used_column_still_counts():
    found = analyse("SELECT o.id FROM orders o CROSS JOIN products", TABLES)
    assert found.tables("id") == {"orders", "products"}


def test_three_tables_joined_with_one_using_name():
    joins = "orders FULL JOIN refunds USING (day) FULL JOIN events USING (day)"
    sql = f"SELECT day, count(*) AS n FROM {joins} GROUP BY day"
    assert sources(sql, "day") == {"orders.day": "value", "refunds.day": "value", "events.day": "value"}


def test_gaps_that_the_mutation_check_found_in_the_labels():
    """Planted bugs got past the labels here. Running the queries caught them."""
    right = "SELECT customer_id FROM orders RIGHT JOIN events USING (customer_id)"
    assert sources(right, "customer_id") == {"events.customer_id": "value", "orders.customer_id": "filter"}
    counted = "WITH paid AS (SELECT id FROM orders WHERE status = 'a') SELECT count(*) AS n FROM paid"
    assert sources(counted, "n") == {"orders.status": "filter"}
    semi = "SELECT * FROM customers SEMI JOIN orders ON orders.customer_id = customers.id"
    assert analyse(semi, TABLES).columns == TABLES["customers"]


def test_nested_brackets_and_comments():
    sql = """SELECT /* amount */ ((id)) AS x -- status
             FROM (((SELECT id FROM orders)))"""
    assert sources(sql, "x") == {"orders.id": "value"}


@pytest.mark.parametrize("sql", ["", "   ", ";", "-- only a comment", "SELECT", "SELECT id FROM orders LIMIT id",
                                 "SELECT 'open", "WITH", "((((", "SELECT id FROM orders ORDER BY 7 LIMIT 1"])
def test_broken_text_gives_a_clean_refusal(sql):
    with pytest.raises((Unsupported, Unresolved)) as caught:
        analyse(sql, TABLES)
    assert caught.value.line >= 1 and caught.value.column >= 1


@pytest.mark.parametrize("expression", ["abs(" * 3000 + "id" + ")" * 3000, "id" + " + id" * 5000],
                         ids=["nested calls", "long sum"])
def test_a_very_deep_query_is_refused_not_a_crash(expression):
    with pytest.raises(Unsupported):
        analyse(f"SELECT {expression} AS x FROM orders", TABLES)


def test_labelled_queries_are_valid_sql():
    with duckdb.connect() as connection:
        connection.execute(SCHEMA_SQL)
        for query in labelled():
            names = [column[0] for column in connection.execute(query.sql).description]
            assert names == list(query.expected), query.name


def test_the_document_lists_what_is_refused():
    """Every refusal the README promises is in the fixtures."""
    names = " ".join(query.name for query in refused())
    for word in ("recursive", "natural", "lateral", "pivot", "unnest", "values", "rollup", "unknown_function"):
        assert word in names
