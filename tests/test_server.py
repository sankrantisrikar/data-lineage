import json
import urllib.error
import urllib.parse
import urllib.request

import pytest


def get(link, path, **query):
    address = link + path + ("?" + urllib.parse.urlencode(query) if query else "")
    try:
        with urllib.request.urlopen(address, timeout=60) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_the_map_has_every_table(link):
    status, shop = get(link, "api/warehouse")
    names = {table["name"] for table in shop["tables"]}
    assert status == 200 and len(names) == 18 and set(shop["sql"]) < names


def test_lineage_of_a_typed_query(link):
    status, answer = get(link, "api/analyse", sql="SELECT sum(net) AS total FROM order_totals WHERE paid > 0")
    assert status == 200
    assert answer["columns"][0]["sources"] == {"order_totals.net": "value", "order_totals.paid": "filter"}


def test_a_refusal_is_an_answer_with_a_position(link):
    status, answer = get(link, "api/analyse", sql="SELECT net\nFROM order_totals\nNATURAL JOIN raw_orders")
    assert status == 200 and (answer["refused"], answer["line"], answer["column"]) == ("Unsupported", 3, 1)


@pytest.mark.parametrize(("path", "query"), [
    ("api/trace", {"table": "daily_sales", "column": "nothing"}),
    ("api/trace", {}),
    ("api/break", {"table": "raw_orders", "kind": "explode"}),
    ("api/break", {"table": "raw_orders; DROP TABLE raw_orders", "kind": "lost_rows"}),
    ("api/break", {"table": "raw_orders", "kind": "nulls", "column": "status = 1; --"}),
    ("api/analyse", {"sql": "x" * 5001}),
])
def test_bad_requests_get_a_reason(link, path, query):
    status, body = get(link, path, **query)
    assert status == 400 and body["error"]


@pytest.mark.parametrize("path", ["../server.py", "%2e%2e/server.py", "static/app.js", "missing.html"])
def test_only_page_files_are_served(link, path):
    assert get(link, path)[0] == 404


def test_typed_sql_is_never_run(link):
    """The server only reads the text, so even a destructive statement does nothing but get refused."""
    status, answer = get(link, "api/analyse", sql="DROP TABLE raw_orders")
    assert status == 200 and answer["refused"] == "Unsupported"
