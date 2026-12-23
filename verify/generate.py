"""Writes random queries that DuckDB accepts, full of the things that confuse lineage tools.

Output names are drawn from the names of real columns, so an alias often hides a different column.
Every query gives the same set of rows whatever the scan order: anything that depends on order uses all columns as keys.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

Column = tuple[str, str]  # name, "int" or "text"
NAMES = ["id", "name", "amount", "day", "status", "kind", "score", "customer_id", "region", "total", "x"]


@dataclass
class Source:
    alias: str
    columns: list[Column]


@dataclass
class View:
    """What an expression may use."""
    sources: list[Source]
    outer: View | None = None

    def references(self, kind: str) -> list[str]:
        """Columns of this type, written without the table name where that is allowed."""
        names = [name for source in self.sources for name, _ in source.columns]
        found = []
        for source in self.sources:
            for name, column_kind in source.columns:
                if column_kind == kind:
                    found.append(f"{source.alias}.{name}")
                    if names.count(name) == 1:
                        found.append(name)
        return found


@dataclass
class Generator:
    schema: dict[str, dict[str, str]]
    rng: random.Random
    ctes: dict[str, list[Column]] = field(default_factory=dict)
    counter: int = 0

    def chance(self, probability: float) -> bool:
        return self.rng.random() < probability

    def fresh(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    def query(self) -> tuple[str, list[str]]:
        """The SQL and the names of its output columns."""
        parts: dict[str, str] = {}
        for _ in range(self.rng.choice([0, 0, 1, 1, 2])):
            sql, columns = self.body(depth=1)
            name = self.fresh("cte")
            parts[name] = f"{name} AS (\n{sql}\n)"
            self.ctes[name] = columns
        sql, columns = self.body(depth=2)
        # DuckDB never checks a CTE that nothing reads, so an unused one could be invalid without an error.
        used, rest = [], sql
        for name in reversed(parts):
            if f"{name} AS " in rest:
                used.insert(0, parts[name])
                rest += parts[name]
        return ("WITH " + ", ".join(used) + "\n" if used else "") + sql, [name for name, _ in columns]

    def body(self, depth: int, kinds: list[str] | None = None) -> tuple[str, list[Column]]:
        if depth and kinds is None and self.chance(0.2):
            left, columns = self.select(depth - 1)
            right, _ = self.select(depth - 1, [kind for _, kind in columns])
            operation = self.rng.choice(["UNION ALL", "UNION ALL", "UNION", "EXCEPT", "INTERSECT"])
            return f"{left}\n{operation}\n{right}", columns
        return self.select(depth, kinds)

    # FROM

    def source(self, depth: int) -> tuple[str, Source]:
        alias = self.fresh("t")
        if depth and self.chance(0.25):
            sql, columns = self.body(depth - 1)
            return f"({sql}) AS {alias}", Source(alias, columns)
        choices = {**{table: list(columns.items()) for table, columns in self.schema.items()}, **self.ctes}
        table = self.rng.choice([*self.schema, *list(self.ctes) * 4])
        return f"{table} AS {alias}", Source(alias, choices[table])

    def from_clause(self, depth: int) -> tuple[str, View]:
        sql, first = self.source(depth)
        view = View([first])
        for _ in range(self.rng.choice([0, 0, 1, 1, 2])):
            other_sql, other = self.source(depth)
            side = self.rng.choice(["", "", "LEFT ", "LEFT ", "RIGHT ", "FULL ", "SEMI ", "ANTI "])
            left, right = view.references("int"), View([other]).references("int")
            if not left or not right:
                sql += f" CROSS JOIN {other_sql}"
            else:
                left = [name for name in left if "." in name]
                right = [name for name in right if "." in name]
                sql += f"\n{side}JOIN {other_sql} ON {self.rng.choice(left)} = {self.rng.choice(right)}"
                if self.chance(0.2):
                    sql += f" AND {self.rng.choice(right)} > {self.rng.randint(0, 3)}"
                if side in ("SEMI ", "ANTI "):
                    continue
            view.sources.append(other)
        return sql, view

    def using_query(self) -> tuple[str, list[Column]]:
        """USING needs one name on both sides, so it gets its own shape."""
        shared = [("orders", "events", "customer_id"), ("orders", "refunds", "day"), ("customers", "products", "id"),
                  ("orders", "events", "day")]
        left, right, key = self.rng.choice(shared)
        side = self.rng.choice(["", "LEFT ", "RIGHT ", "FULL "])
        free = [(f"{alias}.{name}", kind) for alias, table in (("l", left), ("r", right))
                for name, kind in self.schema[table].items() if name != key]
        picked = self.rng.sample(free, 2)
        names = self.rng.sample(NAMES, 3)
        items = [f"{key} AS {names[0]}", f"{picked[0][0]} AS {names[1]}", f"{picked[1][0]} AS {names[2]}"]
        sql = f"SELECT {', '.join(items)}\nFROM {left} AS l {side}JOIN {right} AS r USING ({key})"
        return sql, list(zip(names, ["int", picked[0][1], picked[1][1]], strict=True))

    # Expressions

    def value(self, view: View, kind: str, depth: int) -> str:
        columns = view.references(kind)
        if not columns:
            return str(self.rng.randint(0, 5)) if kind == "int" else "'z'"
        column = self.rng.choice(columns)
        shape = self.rng.randrange(8)
        if shape == 0:
            return f"CASE WHEN {self.condition(view, 0)} THEN {column} ELSE {self.rng.choice(columns)} END"
        if shape == 1:
            return f"coalesce({column}, {self.rng.choice(columns)})"
        if shape == 2:
            other = self.rng.choice(columns)
            return f"{column} {self.rng.choice('+-')} {other}" if kind == "int" else f"{column} || {other}"
        if shape == 3 and depth and kind == "int":
            return self.scalar_subquery(view)
        return column

    def scalar_subquery(self, view: View) -> str:
        table = self.rng.choice(list(self.schema))
        inner = View([Source(self.fresh("s"), list(self.schema[table].items()))])
        columns = [name for name in inner.references("int") if "." in name]
        outer = self.rng.choice([name for name in view.references("int") if "." in name])
        function = self.rng.choice(["max", "min", "count", "sum"])
        return (f"(SELECT {function}({self.rng.choice(columns)}) FROM {table} AS {inner.sources[0].alias} "
                f"WHERE {self.rng.choice(columns)} = {outer})")

    def condition(self, view: View, depth: int) -> str:
        numbers, texts = view.references("int"), view.references("text")
        shapes = []
        if numbers:
            number = self.rng.choice(numbers)
            shapes += [f"{number} > {self.rng.randint(0, 4)}", f"{number} <= {self.rng.choice(numbers)}",
                       f"{number} BETWEEN 1 AND {self.rng.randint(3, 6)}", f"{number} IS NOT NULL"]
            if depth:
                table = self.rng.choice(list(self.schema))
                alias = self.fresh("s")
                inner = [f"{alias}.{name}" for name, kind in self.schema[table].items() if kind == "int"]
                outer = self.rng.choice([name for name in numbers if "." in name])
                shapes += [f"{number} IN (SELECT {self.rng.choice(inner)} FROM {table} AS {alias})",
                           f"EXISTS (SELECT 1 FROM {table} AS {alias} WHERE {self.rng.choice(inner)} = {outer} "
                           f"AND {self.rng.choice(inner)} > {self.rng.randint(0, 3)})"]
        if texts:
            shapes += [f"{self.rng.choice(texts)} IN ('a', 'b')", f"{self.rng.choice(texts)} <> 'c'"]
        if not shapes:
            return "1 = 1"
        first = self.rng.choice(shapes)
        return f"({first} {self.rng.choice(['AND', 'OR'])} {self.rng.choice(shapes)})" if self.chance(0.2) else first

    # SELECT

    def select(self, depth: int, kinds: list[str] | None = None) -> tuple[str, list[Column]]:
        if kinds is None and self.chance(0.1):
            return self.using_query()
        from_sql, view = self.from_clause(depth)
        where = f"\nWHERE {self.condition(view, depth)}" if self.chance(0.4) else ""
        if kinds is None and self.chance(0.1) and len(view.sources) == 1:
            return f"SELECT *\nFROM {from_sql}{where}", view.sources[0].columns
        kinds = kinds or [self.rng.choice(["int", "int", "text"]) for _ in range(self.rng.randint(1, 4))]
        names = self.rng.sample(NAMES, len(kinds))
        shape = self.rng.choice(["plain", "plain", "group", "group", "window"])
        if shape == "group":
            items, after = self.grouped(view, kinds)
        elif shape == "window":
            items, after = self.windowed(view, kinds)
        else:
            items, after = [self.value(view, kind, depth) for kind in kinds], ""
        if self.chance(0.25):
            where, after = self.mention_an_alias(items, names, kinds, where, after, shape)
        distinct = "DISTINCT " if self.chance(0.12) else ""
        listed = ", ".join(f"{item} AS {name}" for item, name in zip(items, names, strict=True))
        if self.chance(0.12):  # every column is a sort key, so ties are identical rows
            by_name = self.chance(0.5)
            keys = self.rng.sample(names if by_name else range(1, len(kinds) + 1), len(kinds))
            after += f"\nORDER BY {', '.join(map(str, keys))} LIMIT {self.rng.randint(1, 5)}"
            return f"(SELECT {distinct}{listed}\nFROM {from_sql}{where}{after})", list(zip(names, kinds, strict=True))
        return f"SELECT {distinct}{listed}\nFROM {from_sql}{where}{after}", list(zip(names, kinds, strict=True))

    def mention_an_alias(self, items: list[str], names: list[str], kinds: list[str], where: str, after: str,
                         shape: str) -> tuple[str, str]:
        """Use an output name inside the query. It may mean the alias or a column, and DuckDB decides which.

        Sometimes DuckDB finds it ambiguous or illegal. Callers skip those queries.
        """
        first = self.rng.randrange(len(items))
        test = f"{names[first]} > {self.rng.randint(0, 3)}" if kinds[first] == "int" else f"{names[first]} <> 'b'"
        if shape == "group":
            return where, after if "HAVING" in after else f"{after}\nHAVING {test}"
        if self.chance(0.5) and shape == "plain":
            return where or f"\nWHERE {test}", after
        later = [index for index in range(first + 1, len(items)) if kinds[index] == kinds[first]]
        if later:
            items[self.rng.choice(later)] = f"coalesce({names[first]}, {names[first]})"
        return where, after

    def grouped(self, view: View, kinds: list[str]) -> tuple[list[str], str]:
        every = [name for kind in ("int", "text") for name in view.references(kind) if "." in name]
        keys = self.rng.sample(every, min(len(every), self.rng.randint(1, 2)))
        items = []
        for kind in kinds:
            usable = [key for key in keys if key in view.references(kind)]
            if usable and self.chance(0.5):
                items.append(self.rng.choice(usable))
            else:
                items.append(self.aggregate(view, kind))
        having = f"\nHAVING {self.aggregate(view, 'int')} > {self.rng.randint(0, 3)}" if self.chance(0.3) else ""
        return items, f"\nGROUP BY {', '.join(keys)}{having}"

    def aggregate(self, view: View, kind: str) -> str:
        functions = ["sum", "min", "max", "count", "count distinct"] if kind == "int" else ["min", "max"]
        function = self.rng.choice(functions)
        inner = self.value(view, kind, 0)
        call = f"count(DISTINCT {inner})" if function == "count distinct" else f"{function}({inner})"
        return f"{call} FILTER (WHERE {self.condition(view, 0)})" if self.chance(0.15) else call

    def windowed(self, view: View, kinds: list[str]) -> tuple[list[str], str]:
        every = [name for kind in ("int", "text") for name in view.references(kind)]
        items = []
        for kind in kinds:
            keys = f"PARTITION BY {self.rng.choice(every)} " if self.chance(0.6) else ""
            order = f"ORDER BY {self.rng.choice(every)}"
            functions = [f"max({self.value(view, kind, 0)})", f"min({self.value(view, kind, 0)})"]
            if kind == "int":
                functions += [f"sum({self.value(view, 'int', 0)})", "rank()", "dense_rank()", "count(*)"]
            items.append(f"{self.rng.choice(functions)} OVER ({keys}{order})")
        qualify = ""
        if self.chance(0.3):
            qualify = f"\nQUALIFY rank() OVER (ORDER BY {self.rng.choice(every)}) <= {self.rng.randint(2, 6)}"
        return items, qualify


def generate(schema: dict[str, dict[str, str]], seed: int) -> tuple[str, list[str]]:
    return Generator(schema, random.Random(seed)).query()
