"""The lineage graph: nodes are columns, edges say how one column affects another.

Every table, CTE and subquery also has one node named "*". It stands for "which rows exist".
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

VALUE = "value"  # the column is part of the expression that computes the target
FILTER = "filter"  # the column only decides which rows take part
ROWS = "*"


@dataclass(frozen=True, order=True)
class Node:
    table: str
    column: str

    def __str__(self) -> str:
        return f"{self.table}.{self.column}"


@dataclass(frozen=True)
class Edge:
    source: Node
    target: Node
    kind: str
    clause: str = "rows"  # the SQL clause that caused the edge; "rows" for the implicit edge from "*" to a column
    at: tuple[int, int] | None = None  # position of the reference itself in the SQL text
    fragment: tuple[int, int] | None = None  # position of the clause or select item around it


class Graph:
    def __init__(self, edges: Iterable[Edge] = ()):
        self.edges: list[Edge] = []
        self._into: dict[Node, list[Edge]] = defaultdict(list)
        self._out_of: dict[Node, list[Edge]] = defaultdict(list)
        for edge in edges:
            self.add(edge)

    def add(self, edge: Edge) -> None:
        self.edges.append(edge)
        self._into[edge.target].append(edge)
        self._out_of[edge.source].append(edge)

    def upstream(self, start: Node) -> dict[Node, str]:
        """Everything that can affect `start`, with the kind of the best path."""
        return self._reach(start, self._into, lambda edge: edge.source)

    def downstream(self, start: Node) -> dict[Node, str]:
        """Everything that `start` can affect, with the kind of the best path."""
        return self._reach(start, self._out_of, lambda edge: edge.target)

    def _reach(self, start: Node, edges: dict[Node, list[Edge]], other_end) -> dict[Node, str]:
        """A path is as strong as its weakest edge, so a value needs a path made of value edges only."""
        by_value = _walk(start, edges, other_end, value_only=True)
        by_any = _walk(start, edges, other_end, value_only=False)
        return {node: VALUE if node in by_value else FILTER for node in by_any}

    def path_edges(self, start: Node) -> list[Edge]:
        """The edges on any path that ends at `start`."""
        reached = {start, *self.upstream(start)}
        return [edge for edge in self.edges if edge.target in reached]


def _walk(start: Node, edges: dict[Node, list[Edge]], other_end, value_only: bool) -> set[Node]:
    seen: set[Node] = set()
    waiting = [start]
    while waiting:
        for edge in edges.get(waiting.pop(), ()):
            node = other_end(edge)
            if node not in seen and node != start and (edge.kind == VALUE or not value_only):
                seen.add(node)
                waiting.append(node)
    return seen
