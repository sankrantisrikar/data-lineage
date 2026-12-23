"""Two other ways to get column lineage, to compare with."""
from __future__ import annotations

import re

from sqlglot import exp
from sqlglot.lineage import lineage as sqlglot_lineage

from lineage.graph import FILTER, VALUE

from .running import Schema


def by_sqlglot(sql: str, schema: Schema) -> dict[str, dict[str, str]]:
    """sqlglot's own lineage module. It reports the columns inside expressions, and has no notion of a filter."""
    roots = sqlglot_lineage(None, sql, {table: dict(columns) for table, columns in schema.items()}, dialect="duckdb")
    return {output: {f"{node.expression.name}.{node.name.split('.')[-1]}".lower(): VALUE
                     for node in root.walk() if isinstance(node.expression, exp.Table)}
            for output, root in roots.items()}


def by_name(sql: str, outputs: list[str], schema: Schema) -> dict[str, dict[str, str]]:
    """What a text search gives. A column of a mentioned table counts if its name appears in the query.

    If it appears in the text before `AS output`, or is itself called like the output, it is a value.
    """
    words = set(re.findall(r"\w+", sql.lower()))
    result = {}
    for output in outputs:
        expression = " ".join(re.findall(rf"([^,\n]*)\bAS {re.escape(output)}\b", sql, re.I)).lower()
        in_expression = set(re.findall(r"\w+", expression)) | {output}
        result[output] = {f"{table}.{column}": VALUE if column in in_expression else FILTER
                          for table, columns in schema.items() if table in words
                          for column in columns if column in words}
    return result
