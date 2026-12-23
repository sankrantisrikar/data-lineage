"""Reads the labelled and refused queries in fixtures/."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "fixtures"
SCHEMA_SQL = (FOLDER / "schema.sql").read_text()


@dataclass
class Labelled:
    name: str
    sql: str
    expected: dict[str, dict[str, str]] = field(default_factory=dict)  # output -> {source: kind}


@dataclass
class Refused:
    name: str
    sql: str
    error: str
    line: int
    column: int


def catalogue(schema_sql: str = SCHEMA_SQL) -> dict[str, list[str]]:
    return {table: [part.split()[0] for part in columns.split(",")]
            for table, columns in re.findall(r"CREATE TABLE (\w+) \((.*?)\);", schema_sql, re.S)}


def _blocks(file: str) -> list[tuple[str, list[str], str]]:
    """(name, comment lines, SQL) for each query in a file."""
    blocks = (FOLDER / file).read_text().split("-- name: ")[1:]
    result = []
    for block in blocks:
        name, *lines = block.strip().split("\n")
        comments = [line[3:] for line in lines if line.startswith("-- ")]
        result.append((name, comments, "\n".join(line for line in lines if not line.startswith("--")).strip()))
    return result


def labelled() -> list[Labelled]:
    queries = []
    for name, comments, sql in _blocks("labelled.sql"):
        lines = dict(comment.split(" = ", 1) for comment in comments)
        for_all = _parse_label(lines.pop("all", "none"))
        queries.append(Labelled(name, sql, {output: for_all | _parse_label(label) for output, label in lines.items()}))
    return queries


def _parse_label(label: str) -> dict[str, str]:
    if label == "none":
        return {}
    pairs = (part.split(": ") for part in label.split("; "))
    return {source: kind for kind, sources in pairs for source in sources.split(", ")}


def refused() -> list[Refused]:
    queries = []
    for name, comments, sql in _blocks("refused.sql"):
        error, line, column = re.fullmatch(r"expect: (\w+) (\d+):(\d+)", comments[0]).groups()
        queries.append(Refused(name, sql, error, int(line), int(column)))
    return queries
