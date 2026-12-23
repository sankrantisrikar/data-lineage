# Interview notes

## In one minute

A report number can be wrong because of a column that never appears in it. I built an engine that reads SQL and finds, for each output column, the source columns that supply its value and those that only filter it. It becomes one graph for the whole warehouse. The same graph shows what a broken source can affect, and where a failure started. I checked it by running queries, not only with my own examples.

## Critical code paths

| Read this | To explain |
|---|---|
| `lineage/graph.py`, `_reach` | The weakest-link rule: two walks, one over value edges, one over all |
| `lineage/resolve.py`, `Resolver.select` | The order of the clauses, and why it is that order |
| `lineage/resolve.py`, `look_up` | What a name means: merged `USING` column, table column, alias, outer query |
| `lineage/resolve.py`, `feed` | Why window keys are filters and `CASE` conditions are values |
| `lineage/support.py`, `check`, and the end of `Resolver.run` | The allow-list, and the check that every reference was used |
| `verify/running.py`, `observe` | Finding dependencies with no knowledge of SQL |
| `lineage/rootcause.py`, `rank_causes` | Where failures begin, and what the score adds |

## Likely questions

**Why not use sqlglot's lineage?** For values it is just as good: it found all 113. It has no filters, and it answers some queries that it should not.

**Why does every CTE have a `*` node?** `WHERE` affects every output in the same way. Without the node, 5 filters and 20 outputs need 100 edges. With it, 25. It also stands for "rows are missing", so a lost load has a place in the graph.

**The graph has cycles. Is that a problem?** `HAVING total > 1` makes the rows depend on `total`, and `total` on the rows. The walk marks what it has seen, so it ends.

**How can running a query check your work, if you also wrote the check?** It never looks at the SQL. It changes a column and compares outputs. It can miss things, but it cannot make the same mistake in reading SQL.

**What does it miss?** Changes that cancel out, conditions that never hold in small data, swapped rows, and anything reported in excess. That last one is why the labels are still needed. In the planted-bug test, each missed 3 of 15.

**100% on 51 queries. Do you believe it?** Not by itself. The definition, the labels and the engine come from the same place. The stronger evidence is 1,434 generated and 112 public queries with nothing missed.

**What went wrong?** The cause ranking. My scoring formula lost to "start where the failures begin". I kept the results of all three versions.

**How would you support Snowflake?** The parser already reads it. The name rules must be tested again on Snowflake, because the order of alias and column differs, and so does upper and lower case.

## Answer these without help

1. In `SELECT max(amount) AS day FROM orders GROUP BY id HAVING day > 3`, which columns does the output depend on, and how? What if `HAVING` were `WHERE`?
2. Why is an allow-list safer than a block-list here, and what does the accounting check catch that the allow-list does not?
3. With one failure, table lineage finds the cause as often as column lineage. When is column lineage worth it, and why?

## Résumé bullets

- Built a column-level SQL lineage engine in Python that separates columns supplying a value from those that only filter; no missed dependency in 1,434 generated queries (171,290 runs in DuckDB) or in the 112 of 121 TPC-H and TPC-DS queries it supports.
- Used the lineage graph to trace failed data checks to the broken table: 99% correct on 306 injected single-failure alerts in a synthetic warehouse, against 52% for blaming the nearest failing table, and 80% against 38% with an unrelated failure present.
