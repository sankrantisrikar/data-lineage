"""The allow-list: which SQL this engine handles. Anything not named here is refused, with its position."""
from __future__ import annotations

from sqlglot import exp

from .errors import Unsupported
from .sqltext import SqlText, extent

# For these node types the resolver reads named parts, so any other part must be refused.
KNOWN_PARTS: dict[type[exp.Expression], set[str]] = {
    exp.Select: {"with_", "distinct", "expressions", "from_", "joins", "where", "group", "having", "qualify",
                 "order", "limit", "offset"},
    exp.Union: {"with_", "this", "expression", "distinct", "order", "limit", "offset"},
    exp.Intersect: {"with_", "this", "expression", "distinct", "order", "limit", "offset"},
    exp.Except: {"with_", "this", "expression", "distinct", "order", "limit", "offset"},
    exp.Subquery: {"this", "alias"},
    exp.With: {"expressions"},
    exp.CTE: {"this", "alias"},
    exp.Table: {"this", "alias"},
    exp.TableAlias: {"this", "columns"},
    exp.From: {"this"},
    exp.Join: {"this", "side", "kind", "on", "using"},
    exp.Where: {"this"},
    exp.Group: {"expressions"},
    exp.Having: {"this"},
    exp.Qualify: {"this"},
    exp.Order: {"this", "expressions"},
    exp.Limit: {"expression"},
    exp.Offset: {"expression"},
    exp.Distinct: {"expressions", "on"},
    exp.Star: {"except_"},
    exp.Column: {"this", "table"},
    exp.Window: {"this", "partition_by", "order", "spec", "over"},
    exp.Filter: {"this", "expression"},
    exp.In: {"this", "expressions", "query"},
    exp.Exists: {"this"},
}

# For these, the resolver visits every part, so the parts need no list.
PLAIN = {
    exp.Identifier, exp.Literal, exp.Null, exp.Boolean, exp.Var, exp.DataType, exp.DataTypeParam, exp.Interval,
    exp.Alias, exp.Paren, exp.Tuple, exp.Ordered, exp.WindowSpec, exp.Case, exp.If, exp.Cast, exp.TryCast,
    exp.And, exp.Or, exp.Not, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Is, exp.NullSafeEQ,
    exp.NullSafeNEQ, exp.Between, exp.Like, exp.ILike, exp.Any, exp.All,
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.IntDiv, exp.Mod, exp.Neg, exp.DPipe,
}

FUNCTIONS = {
    exp.Sum, exp.Count, exp.Avg, exp.Min, exp.Max, exp.AnyValue, exp.Median, exp.Stddev, exp.StddevSamp,
    exp.StddevPop, exp.Variance, exp.GroupConcat, exp.ArrayAgg,
    exp.Coalesce, exp.Nullif, exp.Greatest, exp.Least, exp.Abs, exp.Round, exp.Floor, exp.Ceil, exp.Sqrt,
    exp.Upper, exp.Lower, exp.Length, exp.Trim, exp.Substring, exp.Concat, exp.Replace, exp.StrPosition,
    exp.Extract, exp.Year, exp.Month, exp.Day, exp.DateTrunc, exp.TimestampTrunc, exp.DateDiff, exp.TsOrDsToDate,
    exp.RowNumber, exp.Rank, exp.DenseRank, exp.PercentRank, exp.Ntile, exp.Lag, exp.Lead, exp.FirstValue,
    exp.LastValue,
}
ALLOWED = PLAIN | FUNCTIONS | set(KNOWN_PARTS)

ALLOWED = PLAIN | FUNCTIONS | set(KNOWN_PARTS)

# Better wording, and the word to point at, for common refusals. Anything else gets a general message.
REASONS = {
    (exp.With, "recursive"): ("recursive CTEs are not supported", "RECURSIVE"),
    (exp.Join, "method"): ("natural, positional and as-of joins are not supported", None),
    (exp.Group, "all"): ("GROUP BY ALL is not supported; name the columns", None),
    (exp.Select, "windows"): ("named windows are not supported; write the window in place", None),
    (exp.Star, "replace"): ("* REPLACE is not supported", None),
    (exp.Star, "rename"): ("* RENAME is not supported", None),
    (exp.Table, "db"): ("table names with a schema are not supported", None),
}

# Better wording for common refusals, and the word to point at. Anything else gets a general message.
REASONS: dict[tuple, tuple[str, str]] = {
    (exp.With, "recursive"): ("recursive CTEs are not supported", "RECURSIVE"),
    (exp.Join, "method"): ("natural, positional and as-of joins are not supported", ""),
    (exp.Group, "all"): ("GROUP BY ALL is not supported; name the columns", "GROUP BY"),
    (exp.Select, "windows"): ("named windows are not supported; write the window in place", "WINDOW"),
    (exp.Union, "by_name"): ("UNION BY NAME is not supported", "UNION"),
    (exp.Subquery, "pivots"): ("PIVOT is not supported", "PIVOT"),
    (exp.Table, "pivots"): ("PIVOT is not supported", "PIVOT"),
    (exp.Star, "replace"): ("* REPLACE is not supported", ""),
    (exp.Star, "rename"): ("* RENAME is not supported", ""),
    (exp.Table, "db"): ("table names with a schema are not supported", ""),
}
REASONS_BY_TYPE = {
    exp.Lateral: ("lateral joins are not supported", "LATERAL"),
    exp.Unnest: ("UNNEST is not supported", "UNNEST"),
    exp.Values: ("VALUES lists are not supported", "VALUES"),
    exp.Rollup: ("ROLLUP is not supported", "ROLLUP"),
    exp.Cube: ("CUBE is not supported", "CUBE"),
    exp.GroupingSets: ("GROUPING SETS is not supported", "GROUPING SETS"),
}


def check(tree: exp.Expression, text: SqlText) -> None:
    """Raise Unsupported for the first thing in the tree that is not on the list."""
    if not isinstance(tree, exp.Query):
        raise unsupported(tree, text, f"only SELECT queries are supported, not {type(tree).__name__.upper()}", start=0)
    for node in tree.walk():
        if isinstance(node, exp.Select) and not node.expressions:
            raise unsupported(node, text, "this SELECT has no columns", "SELECT")
        if type(node) not in ALLOWED:
            reason, word = REASONS_BY_TYPE.get(type(node), (_not_listed(node), ""))
            raise unsupported(node, text, reason, word)
        for part, value in node.args.items():
            if value and part not in KNOWN_PARTS.get(type(node), node.args):
                general = f"{type(node).__name__} with {part} is not supported"
                raise unsupported(node, text, *REASONS.get((type(node), part), (general, "")))
    selects = sum(1 for _ in tree.find_all(exp.Select))
    written = sum(token.token_type.name == "SELECT" for token in text.tokens)
    if selects != written:
        raise unsupported(tree, text, "FROM without SELECT is not supported", start=text.word("FROM", 0))


def _not_listed(node: exp.Expression) -> str:
    if isinstance(node, exp.Func):
        name = node.name if isinstance(node, exp.Anonymous) else node.sql_name().lower()
        return f"function {name} is not on the supported list"
    return f"{type(node).__name__} is not on the supported list"


def unsupported(node: exp.Expression, text: SqlText, reason: str, word: str = "",
                start: int | None = None) -> Unsupported:
    if start is None:
        start = position(node, text)
        start = text.word(word, start) if word else start
    return Unsupported(reason, *text.line_and_column(start))


def position(node: exp.Expression, text: SqlText) -> int:
    """Where to point. The parser gives no position for clauses, so use the nearest thing that has one."""
    around: exp.Expression | None = node
    while around is not None:
        found = extent(around)
        if found:
            return text.piece_at(found[0]).start if isinstance(node, exp.Join) else found[0]
        around = around.parent
    return 0
