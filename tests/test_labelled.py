"""The engine must agree with every label, and refuse what it should, at the right place."""
import pytest

from lineage.errors import LineageError
from lineage.fixtures import catalogue, labelled, refused
from lineage.resolve import analyse
from verify.compare import engine_claims


@pytest.mark.parametrize("query", labelled(), ids=lambda query: query.name)
def test_matches_the_label(query):
    assert engine_claims(query.sql) == query.expected


@pytest.mark.parametrize("query", refused(), ids=lambda query: query.name)
def test_refuses_at_the_right_place(query):
    with pytest.raises(LineageError) as caught:
        analyse(query.sql, catalogue())
    error = caught.value
    assert (type(error).__name__, error.line, error.column) == (query.error, query.line, query.column), error
