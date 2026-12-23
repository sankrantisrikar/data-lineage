"""Turns one SQL query into a lineage graph.

Read `Resolver.select` first: it handles the clauses in the order in which SQL defines names.
`feed` then connects every column inside an expression to a target node, and `look_up` decides what a name means.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from .errors import LineageError, Unresolved, Unsupported
from .graph import FILTER, ROWS, VALUE, Edge, Graph, Node
from .sqltext import SET_OPERATIONS, SqlText, extent
from .support import check, position

Catalogue = Mapping[str, Sequence[str]]  # table name -> column names, in lower case


@dataclass
class Relation:
    """Something with rows and columns: a table, a CTE, a subquery or the query itself."""
    rows: Node
    columns: dict[str, Node]


@dataclass
class Merged:
    """A column joined with USING: one name that stands for a column on each side."""
    nodes: list[Node]
    members: set[str]  # the aliases of the relations it was merged from


@dataclass
class Scope:
    """The names visible at one point of a query."""
    ctes: dict[str, Relation]
    outer: Scope | None
    relations: dict[str, Relation] = field(default_factory=dict)
    merged: dict[str, Merged] = field(default_factory=dict)
    aliases: dict[str, Node] = field(default_factory=dict)
    alias_first: frozenset[str] = frozenset()  # names for which a select alias wins over a column


@dataclass
class QueryLineage:
    name: str
    columns: list[str]
    graph: Graph

    def sources(self, column: str) -> dict[Node, str]:
        """Source table columns that can change this output column, with the kind."""
        return {node: kind for node, kind in self.graph.upstream(Node(self.name, column)).items()
                if node.column != ROWS and self._is_source(node)}

    def tables(self, column: str) -> set[str]:
        """Source tables whose rows matter, including tables of which no column is used."""
        return {node.table for node in self.graph.upstream(Node(self.name, column)) if self._is_source(node)}

    def _is_source(self, node: Node) -> bool:
        return node.table != self.name and not node.table.startswith(self.name + "/")


def analyse(sql: str, catalogue: Catalogue, name: str = "query") -> QueryLineage:
    """Lineage of every output column, or a LineageError that says why not and where."""
    try:
        return _analyse(sql, catalogue, name)
    except RecursionError:
        raise Unsupported("this query is nested too deeply", 1, 1) from None


def _analyse(sql: str, catalogue: Catalogue, name: str) -> QueryLineage:
    text = None
    try:
        text = SqlText(sql)
        statements = [tree for tree in sqlglot.parse(sql, dialect="duckdb") if tree is not None]
    except TokenError as error:
        raise Unsupported(f"cannot read this SQL: {error}", 1, 1) from error
    except ParseError as error:
        place = error.errors[0]
        raise Unsupported(f"cannot parse this SQL near {place['highlight']!r}",
                          *text.line_and_column(_error_position(place, text))) from error
    if not statements:
        raise Unsupported("there is no query here", 1, 1)
    if len(statements) > 1:
        raise Unsupported("one query at a time, please", *text.line_and_column(_second_statement(text)))
    check(statements[0], text)
    return Resolver(text, catalogue, name).run(statements[0])


def _error_position(place: dict, text: SqlText) -> int:
    line_start = sum(len(line) + 1 for line in text.sql.split("\n")[: place["line"] - 1])
    return line_start + place["col"] - len(place["highlight"])


def _second_statement(text: SqlText) -> int:
    ends = [index for index, token in enumerate(text.tokens) if token.token_type.name == "SEMICOLON"]
    return text.tokens[ends[0] + 1].start


class Resolver:
    def __init__(self, text: SqlText, catalogue: Catalogue, name: str):
        self.text, self.catalogue, self.name = text, catalogue, name
        self.graph = Graph()
        self.resolved: set[int] = set()  # ids of the column references that were looked up
        self.names_used: set[str] = set()

    def run(self, tree: exp.Query) -> QueryLineage:
        result = self.query(tree, self.name, ctes={}, outer=None)
        for column in tree.find_all(exp.Column):
            if id(column) not in self.resolved:
                reason = f"{column.sql()} was never resolved, so the answer would be partial"
                raise self.error(Unsupported, column, reason)
        return QueryLineage(self.name, list(result.columns), self.graph)

    # Queries

    def query(self, node: exp.Expression, name: str, ctes: dict[str, Relation], outer: Scope | None) -> Relation:
        if isinstance(node, exp.Subquery):
            return self.query(node.this, name, ctes, outer)
        if isinstance(node, exp.Table):
            raise self.error(Unsupported, node, "a table in brackets is not supported")
        ctes = dict(ctes)
        for cte in node.args["with_"].expressions if node.args.get("with_") else ():
            body = self.query(cte.this, self.unique(f"{self.name}/{cte.alias.lower()}"), ctes, outer)
            ctes[cte.alias.lower()] = self.rename(body, cte.args["alias"])
        if isinstance(node, exp.SetOperation):
            return self.set_operation(node, name, ctes, outer)
        return self.select(node, name, ctes, outer)

    def select(self, node: exp.Select, name: str, ctes: dict[str, Relation], outer: Scope | None) -> Relation:
        result = Relation(Node(name, ROWS), {})
        scope = Scope(ctes, outer)
        if node.args.get("from_"):
            self.add_relation(node.args["from_"].this, result, scope)
        for join in node.args.get("joins") or ():
            self.join(join, result, scope)

        for item in node.expressions:
            self.select_item(item, result, scope)

        self.clause(node, "where", result, scope)
        group_keys = self.group_by(node, result, scope)
        self.clause(node, "having", result, replace(scope, alias_first=frozenset(scope.aliases) - group_keys))
        self.clause(node, "qualify", result, scope)
        self.distinct(node, result, scope)
        self.order_by(node, result, scope)
        self.rows_filter_columns(result)
        return result

    def set_operation(self, node: exp.SetOperation, name: str, ctes: dict, outer: Scope | None) -> Relation:
        left = self.query(node.this, self.unique(f"{name}/left"), ctes, outer)
        right = self.query(node.expression, self.unique(f"{name}/right"), ctes, outer)
        at = self.text.token_after(extent(node.this)[1] - 1, SET_OPERATIONS)
        if len(left.columns) != len(right.columns):
            reason = f"the two sides have {len(left.columns)} and {len(right.columns)} columns"
            raise Unresolved(reason, *self.text.line_and_column(at[0]))
        result = Relation(Node(name, ROWS), {column: Node(name, column) for column in left.columns})
        self.connect(left.rows, result.rows, FILTER, at)
        self.connect(right.rows, result.rows, FILTER, at)

        is_union = isinstance(node, exp.Union)
        compares_rows = not is_union or node.args.get("distinct")
        for target, from_left, from_right in zip(result.columns.values(), left.columns.values(), right.columns.values(),
                                                 strict=True):
            self.connect(from_left, target, VALUE, at)
            if is_union:
                self.connect(from_right, target, VALUE, at)
            if compares_rows:
                self.connect(from_left, result.rows, FILTER, at)
                self.connect(from_right, result.rows, FILTER, at)
        self.order_by(node, result, Scope(ctes, outer, aliases=dict(result.columns)))
        self.rows_filter_columns(result)
        return result

    # FROM and JOIN

    def add_relation(self, node: exp.Expression, result: Relation, scope: Scope) -> str:
        """Make a table, CTE or subquery visible, and note that its rows matter. Returns its alias."""
        if isinstance(node, exp.Table):
            table = node.name.lower()
            if table in scope.ctes:
                relation = scope.ctes[table]
            elif table in self.catalogue:
                columns = {column: Node(table, column) for column in self.catalogue[table]}
                relation = Relation(Node(table, ROWS), columns)
            else:
                raise self.error(Unresolved, node, f"unknown table {table}")
            alias = node.alias_or_name.lower()
        else:
            alias = node.alias.lower() or f"subquery {len(scope.relations) + 1}"
            relation = self.query(node, self.unique(f"{self.name}/{alias}"), scope.ctes, scope.outer)
        if alias in scope.relations:
            raise self.error(Unresolved, node, f"two tables are both called {alias}")
        scope.relations[alias] = self.rename(relation, node.args.get("alias"))
        self.connect(relation.rows, result.rows, FILTER, extent(node))
        return alias

    def join(self, node: exp.Join, result: Relation, scope: Scope) -> None:
        before = Scope(scope.ctes, None, dict(scope.relations), dict(scope.merged))
        alias = self.add_relation(node.this, result, scope)
        for name in node.args.get("using") or ():
            self.join_using(name, alias, node.side, before, result, scope)
        if node.args.get("on"):
            self.feed(node.args["on"], result.rows, FILTER, scope)
        if node.kind in ("SEMI", "ANTI"):  # the right side filters, but its columns are not visible afterwards
            del scope.relations[alias]
            scope.merged = before.merged

    def join_using(self, name: exp.Identifier, alias: str, side: str, before: Scope, result: Relation,
                   scope: Scope) -> None:
        key = name.name.lower()
        left = self.look_up(name, key, None, before)
        right = self.look_up(name, key, alias, scope)
        for node in left + right:
            self.connect(node, result.rows, FILTER, extent(name))
        members = before.merged[key].members if key in before.merged else {
            other for other, relation in before.relations.items() if key in relation.columns}
        nodes = {"RIGHT": right, "FULL": left + right}.get(side, left)
        scope.merged[key] = Merged(nodes, members | {alias})

    def rename(self, relation: Relation, alias: exp.TableAlias | None) -> Relation:
        """Apply a column list, as in `t(a, b)`."""
        new_names = [column.name.lower() for column in alias.args.get("columns") or ()] if alias else []
        if len(new_names) > len(relation.columns):
            raise self.error(Unresolved, alias, "more column names than columns")
        old_names = list(relation.columns)
        names = new_names + old_names[len(new_names):]
        if len(set(names)) != len(names):
            raise self.error(Unsupported, alias, "two columns have the same name")
        return Relation(relation.rows, dict(zip(names, relation.columns.values(), strict=True)))

    # SELECT

    def select_item(self, item: exp.Expression, result: Relation, scope: Scope) -> None:
        if item.is_star:
            for name, nodes in self.expand_star(item, scope):
                target = self.new_output(name, item, result, scope)
                for node in nodes:
                    self.connect(node, target, VALUE, extent(item))
            return
        name = item.alias_or_name.lower() or f"column {len(result.columns) + 1}"
        visible = replace(scope, aliases=dict(scope.aliases))  # an item sees only the aliases before it
        target = self.new_output(name, item, result, scope)
        self.feed(item.unalias(), target, VALUE, visible)

    def new_output(self, name: str, item: exp.Expression, result: Relation, scope: Scope) -> Node:
        if name in result.columns:
            raise self.error(Unsupported, item, f"two output columns are called {name}; give one an alias")
        result.columns[name] = scope.aliases[name] = Node(result.rows.table, name)
        return result.columns[name]

    def expand_star(self, item: exp.Expression, scope: Scope) -> list[tuple[str, list[Node]]]:
        star = item.this if isinstance(item, exp.Column) else item
        self.resolved.add(id(item))
        excluded = set()
        for column in star.args.get("except_") or ():
            self.resolved.add(id(column))
            excluded.add(column.name.lower())
        only = item.table.lower() if isinstance(item, exp.Column) else None
        if only and only not in scope.relations:
            raise self.error(Unresolved, item, f"unknown table {only}")

        found: list[tuple[str, list[Node]]] = []
        merged_done = set()
        for alias, relation in scope.relations.items():
            if only not in (None, alias):
                continue
            for name, node in relation.columns.items():
                merged = scope.merged.get(name) if only is None else None
                if merged and alias in merged.members:
                    if name not in merged_done:
                        found.append((name, merged.nodes))
                    merged_done.add(name)
                else:
                    found.append((name, [node]))
        missing = excluded - {name for name, _ in found}
        if missing:
            raise self.error(Unresolved, item, f"EXCLUDE names unknown columns: {', '.join(sorted(missing))}")
        return [(name, nodes) for name, nodes in found if name not in excluded]

    # Clauses that choose rows

    def clause(self, node: exp.Expression, part: str, result: Relation, scope: Scope) -> None:
        if node.args.get(part):
            self.feed(node.args[part].this, result.rows, FILTER, scope)

    def group_by(self, node: exp.Select, result: Relation, scope: Scope) -> frozenset[str]:
        """Returns the names of the plain grouping columns."""
        keys = set()
        for key in node.args["group"].expressions if node.args.get("group") else ():
            self.feed_key(key, result, scope)
            if isinstance(key, exp.Column):
                keys.add(key.name.lower())
        return frozenset(keys)

    def distinct(self, node: exp.Select, result: Relation, scope: Scope) -> None:
        distinct = node.args.get("distinct")
        if not distinct:
            return
        if distinct.args.get("on"):
            self.feed(distinct.args["on"], result.rows, FILTER, scope)
        else:
            for column in result.columns.values():
                self.connect(column, result.rows, FILTER, extent(node.expressions[0]))

    def order_by(self, node: exp.Query, result: Relation, scope: Scope) -> None:
        """Order matters only if something then cuts the list. Names are checked in any case."""
        distinct = node.args.get("distinct")
        cuts = node.args.get("limit") or node.args.get("offset") or (
            isinstance(distinct, exp.Distinct) and distinct.args.get("on"))
        target = result if cuts else None
        for item in node.args["order"].expressions if node.args.get("order") else ():
            bare = isinstance(item.this, exp.Column)
            self.feed_key(item.this, target, replace(scope, alias_first=frozenset(scope.aliases)) if bare else scope,
                          outputs=result)
        for part in ("limit", "offset"):
            if node.args.get(part) and not isinstance(node.args[part].expression, exp.Literal):
                raise self.error(Unsupported, node.args[part], f"{part.upper()} must be a plain number")

    def feed_key(self, key: exp.Expression, result: Relation | None, scope: Scope,
                 outputs: Relation | None = None) -> None:
        """A GROUP BY or ORDER BY key: an expression, or a number that means an output column."""
        target = result.rows if result else None
        if isinstance(key, exp.Literal) and not key.is_string:
            columns = list((outputs or result).columns.values())
            number = int(key.this)
            if not 1 <= number <= len(columns):
                raise self.error(Unresolved, key, f"there is no output column number {number}")
            self.connect(columns[number - 1], target, FILTER, extent(key))
        else:
            self.feed(key, target, FILTER, scope)

    def rows_filter_columns(self, result: Relation) -> None:
        for column in result.columns.values():
            self.graph.add(Edge(result.rows, column, FILTER))

    # Expressions

    def feed(self, node: exp.Expression, target: Node | None, kind: str, scope: Scope) -> None:
        """Connect every column inside an expression to the target."""
        if isinstance(node, exp.Column):
            self.resolved.add(id(node))
            for source in self.look_up(node, node.name.lower(), node.table.lower() or None, scope):
                self.connect(source, target, kind, extent(node))
        elif isinstance(node, exp.Query):
            self.nested_query(node, target, kind, scope)
        elif isinstance(node, exp.Exists):
            self.nested_query(node.this, target, kind, scope, only_rows=True)
        elif isinstance(node, exp.Window):
            self.feed(node.this, target, kind, scope)
            for key in [*(node.args.get("partition_by") or ()), node.args.get("order")]:
                if key:
                    self.feed(key, target, FILTER, scope)
        elif isinstance(node, exp.Filter):  # sum(x) FILTER (WHERE ...)
            self.feed(node.this, target, kind, scope)
            self.feed(node.expression.this, target, FILTER, scope)
        elif isinstance(node, exp.Order) and node.this:  # string_agg(x, ',' ORDER BY y)
            self.feed(node.this, target, kind, scope)
            for key in node.expressions:
                self.feed(key, target, FILTER, scope)
        else:
            if isinstance(node, exp.AggFunc) and scope.alias_first:
                scope = replace(scope, alias_first=frozenset())  # inside an aggregate, a name is a column again
            for part in node.iter_expressions():
                self.feed(part, target, kind, scope)

    def nested_query(self, node: exp.Query, target: Node | None, kind: str, scope: Scope, only_rows=False) -> None:
        """A subquery inside an expression. It can see the names of the query around it."""
        inner = self.query(node, self.unique(f"{self.name}/subquery"), scope.ctes, outer=scope)
        if not only_rows:
            for column in inner.columns.values():
                self.connect(column, target, kind, extent(node))
        self.connect(inner.rows, target, FILTER, extent(node))

    def look_up(self, node: exp.Expression, name: str, table: str | None, scope: Scope | None) -> list[Node]:
        """What a column name means here. More than one node only for a full join with USING."""
        while scope is not None:
            if table is not None:
                if table in scope.relations:
                    if name not in scope.relations[table].columns:
                        raise self.error(Unresolved, node, f"{table} has no column {name}")
                    return [scope.relations[table].columns[name]]
            else:
                if name in scope.alias_first:
                    return [scope.aliases[name]]
                if name in scope.merged:
                    return scope.merged[name].nodes
                matches = [relation for relation in scope.relations.values() if name in relation.columns]
                if len(matches) > 1:
                    raise self.error(Unresolved, node, f"{name} is ambiguous: more than one table has it")
                if matches:
                    return [matches[0].columns[name]]
                if name in scope.aliases:
                    return [scope.aliases[name]]
            scope = scope.outer
        raise self.error(Unresolved, node, f"unknown {'table' if table else 'column'} {table or name}")

    # Helpers

    def connect(self, source: Node, target: Node | None, kind: str, at: tuple[int, int] | None) -> None:
        if target is None or source == target:
            return
        piece = self.text.piece_at(at[0]) if at else None
        self.graph.add(Edge(source, target, kind, piece.clause if piece else "query", at,
                            (piece.start, piece.end) if piece else None))

    def unique(self, name: str) -> str:
        """Two subqueries may share an alias, but not a node name."""
        candidate, number = name, 2
        while candidate in self.names_used:
            candidate, number = f"{name} {number}", number + 1
        self.names_used.add(candidate)
        return candidate

    def error(self, kind: type[LineageError], node: exp.Expression, reason: str) -> LineageError:
        return kind(reason, *self.text.line_and_column(position(node, self.text)))
