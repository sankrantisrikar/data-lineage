"""Finds the piece of SQL text around a position: one select item, one join, or one clause.

The parser gives positions for names, but not for whole clauses. This works on the token list instead.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType as T

SET_OPERATIONS = {T.UNION, T.INTERSECT, T.EXCEPT}
CLAUSES = {T.WHERE: "where", T.GROUP_BY: "group by", T.HAVING: "having", T.QUALIFY: "qualify",
           T.ORDER_BY: "order by", T.LIMIT: "limit", T.OFFSET: "offset", T.WINDOW: "window"}
JOIN_WORDS = {T.JOIN, T.LEFT, T.RIGHT, T.FULL, T.INNER, T.CROSS, T.SEMI, T.ANTI, T.NATURAL, T.OUTER, T.ASOF,
              T.POSITIONAL}


@dataclass(frozen=True)
class Piece:
    clause: str
    start: int
    end: int  # exclusive


class SqlText:
    def __init__(self, sql: str):
        self.sql = sql
        self.tokens = sqlglot.tokenize(sql, dialect="duckdb")
        self._starts = [token.start for token in self.tokens]
        self._depths = self._measure_depths()
        self.pieces: list[Piece] = []
        for index, token in enumerate(self.tokens):
            if token.token_type == T.SELECT:
                self._cut_select(index)

    def _measure_depths(self) -> list[int]:
        """Bracket depth of each token. A bracket counts as being outside itself."""
        depths, depth = [], 0
        for token in self.tokens:
            if token.token_type in (T.R_PAREN, T.R_BRACKET, T.R_BRACE):
                depth -= 1
            depths.append(depth)
            if token.token_type in (T.L_PAREN, T.L_BRACKET, T.L_BRACE):
                depth += 1
        return depths

    def _cut_select(self, first: int) -> None:
        """Cut one SELECT into its select items, joins and clauses."""
        depth, clause, begin = self._depths[first], "select", first + 1
        index = begin
        while index < len(self.tokens):
            token = self.tokens[index]
            kind = token.token_type
            if self._depths[index] < depth or (self._depths[index] == depth and kind in SET_OPERATIONS | {T.SEMICOLON}):
                break
            if self._depths[index] == depth:
                started = self._clause_started(index, clause)
                if started:
                    self._add_piece(clause, begin, index)
                    clause, begin = started, index + (kind == T.COMMA)
            index += 1
        self._add_piece(clause, begin, index)

    def _clause_started(self, index: int, clause: str) -> str | None:
        kind = self.tokens[index].token_type
        previous = self.tokens[index - 1].token_type
        following = self.tokens[index + 1].token_type if index + 1 < len(self.tokens) else None
        if kind == T.COMMA and clause in ("select", "from", "join"):
            return "select" if clause == "select" else "join"
        if kind == T.FROM and previous != T.DISTINCT:  # not "IS DISTINCT FROM"
            return "from"
        if kind in JOIN_WORDS and clause in ("from", "join") and previous not in JOIN_WORDS and following != T.L_PAREN:
            return "join"
        return CLAUSES.get(kind)

    def _add_piece(self, clause: str, begin: int, stop: int) -> None:
        if begin < stop:
            self.pieces.append(Piece(clause, self.tokens[begin].start, self.tokens[stop - 1].end + 1))

    def piece_at(self, position: int) -> Piece:
        """The smallest piece that contains the position."""
        around = [piece for piece in self.pieces if piece.start <= position < piece.end]
        return min(around, key=lambda piece: piece.end - piece.start, default=Piece("query", 0, len(self.sql)))

    def token_after(self, position: int, kinds: set[T]) -> tuple[int, int] | None:
        for token in self.tokens[bisect_right(self._starts, position):]:
            if token.token_type in kinds:
                return token.start, token.end + 1
        return None

    def word(self, text: str, near: int) -> int:
        """Position of a keyword: the closest one to `near`, or `near` itself if the word is not there."""
        found = [token.start for token in self.tokens if " ".join(token.text.upper().split()) == text]
        return min(found, key=lambda start: abs(start - near), default=near)

    def line_and_column(self, position: int) -> tuple[int, int]:
        before = self.sql[:position]
        return before.count("\n") + 1, position - (before.rfind("\n") + 1) + 1


def extent(node: exp.Expression) -> tuple[int, int] | None:
    """First and last position of the names, functions and literals inside a syntax node."""
    marks = [part.meta for part in node.walk() if "start" in part.meta]
    if not marks:
        return None
    return min(mark["start"] for mark in marks), max(mark["end"] for mark in marks) + 1
