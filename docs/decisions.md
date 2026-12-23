# Design decisions

Sections 1 to 10 were written before the engine existed. What changed later is at the end, with the reason.

## 1. The question

For one output column of a query, or of a chain of queries: **which source columns can change it, and how?** Then the same graph answers two more questions. If a source breaks, what is affected? If a report looks wrong, which upstream table is the likely cause?

## 2. Two kinds of dependency

| Kind | Rule | Example, for `total` in `SELECT sum(amount) AS total FROM orders WHERE status = 'paid'` |
|---|---|---|
| **value** | The column is part of the expression that computes the output | `orders.amount` |
| **filter** | The column only decides which rows take part | `orders.status` |

Details that need a rule:

- `WHERE`, `JOIN ... ON`, `USING`, `GROUP BY`, `HAVING`, `QUALIFY`, `DISTINCT`, and `ORDER BY` with a `LIMIT` choose rows, so they are filters.
- `PARTITION BY` and `ORDER BY` inside a window choose the rows of the window, so they are filters. So is an aggregate's `FILTER (WHERE ...)`.
- A `CASE` condition is part of the expression, so it is a **value**. `status = 'paid'` and `CASE WHEN status = 'paid' THEN true ELSE false END` then get the same answer. Other tools, such as OpenLineage, call the second one indirect.
- `UNION`, `INTERSECT` and `EXCEPT` compare whole rows, so every column filters every other. `UNION ALL` compares nothing.
- The right side of `INTERSECT` and `EXCEPT` only filters.
- `ORDER BY` without `LIMIT` changes no value and is ignored.
- If a column does both for one output, it is reported once, as a value.
- With an inner or left `USING (k)`, the plain name `k` is the left table's column. Right: the right one. Full: both.

## 3. One graph, weakest link

Every query becomes a graph. A node is a column of a table, a CTE or a subquery. Each of these also has one node named `*`, meaning "which rows exist". Edges carry a kind and the position of the SQL that caused them.

- `sum(amount) AS total` gives a value edge `orders.amount -> total`.
- `WHERE status = 'paid'` gives a filter edge `orders.status -> *`, and `*` filters every column of that query.

**A source is a value dependency if some path to it uses value edges only. Otherwise it is a filter.** Nothing else is needed: a filter inside a CTE three queries upstream follows the same rule, and queries join into one warehouse graph because the output node of one is the input node of the next.

## 4. Never a silent partial answer

Three guards, because a wrong lineage graph is worse than none:

1. **Allow-list.** Every node type and every clause in the syntax tree must be on a list. A block-list would miss what the parser learns next year.
2. **Accounting.** After the analysis, every column reference in the tree must have been resolved. If one was not, the query is refused, even though nothing else complained.
3. **No guessing.** Unknown tables, unknown columns and ambiguous names are errors. `SELECT *` needs the catalogue.

Refusals carry line, column and reason. `Unsupported` means the SQL may be fine but we do not handle it. `Unresolved` means a name could not be matched.

## 5. SQL subset

DuckDB dialect. One `SELECT`, with CTEs, subqueries (also correlated), all join sides, semi and anti joins, set operations, `*` and `* EXCLUDE`, windows, `QUALIFY`, `DISTINCT ON`, aggregates with `FILTER`, and a list of common functions.

Refused: recursive CTEs, `NATURAL` and lateral joins, `PIVOT`, `UNNEST` and other table functions, `VALUES`, `GROUPING SETS`, `ROLLUP`, `CUBE`, `GROUP BY ALL`, named windows, functions not on the list (a macro could read a table), and everything that is not a `SELECT`.

DuckDB's rules for a name that is both a column and an alias differ by clause. They were found by running queries, not from memory:

| Clause | Which wins |
|---|---|
| `SELECT`, `WHERE`, `GROUP BY`, `QUALIFY` | the column |
| `ORDER BY x` | the alias |
| `ORDER BY x + 1` | the column |
| `HAVING x > 1`, where `x` is not a grouping column | the alias |

## 6. Parser

sqlglot parses, and nothing more. Its `lineage` module is used only as a baseline. Resolving names is the point of the project.

## 7. How we know it is right

1. **Labelled queries.** The expected answers were written by reading the SQL, and committed before the engine existed. Claude wrote them; Srikar has not yet checked them by hand.
2. **Changing data in DuckDB.** Fill the tables with random rows and run the query. Change one source column and run it again. If the set of values in an output column changes, it depends on that source. This knows nothing about SQL. It runs on generated queries and on public benchmark queries we did not write.
3. **Markers.** Put a huge number or a unique text in a source column. If it comes out of an output column, a *value* reached it. This checks the kind, in one direction.

**What running cannot show.** A dependency that never showed up is not proof of a wrong answer:
- The change can cancel out (`x - x`), or the condition may never hold in small random tables.
- Values are compared as an unordered set of values for each column, so a change that only swaps two rows is missed.
- It cannot tell a value from a filter. The marker check helps only when the marker survives: `x > 5` hides it.

So these checks find **missed** dependencies. They do not prove that a reported one is real. The labels do that.

## 8. Baselines

- **sqlglot's own lineage**: the obvious choice. It has no filters, so filter recall is zero by design. That is why the kinds are scored separately.
- **Name matching**: a source column counts if its name appears in the query, as with a text search. In the output's own expression it is a value, elsewhere a filter.

## 9. Observability

A synthetic plant shop: source tables and SQL models, built for real in DuckDB. Checks on each table: freshness, columns, row count, and per column the share of nulls and the mean. Limits are learned from clean days and never see a failure.

**Finding the cause.** One broken source makes many checks fail. Each column (or `*`) of each table is a candidate. A candidate predicts that checks downstream of it fail and all others pass:

    score = sum over checks of log P(what the check said | candidate) - log P(what it said | nothing wrong)

A downstream check fails with probability 0.8 through a value path and 0.3 through a filter path. Any other check fails with probability 0.02. These numbers were fixed in advance and are not tuned.

Compared with **blame the nearest failing table** (walk upstream from the alert, take the first failing table) and with **blame the furthest failing table**, which is a stronger rule and may well be enough when there is one failure and every table is checked. Harder cases: an unrelated failure at the same time, and tables with no checks.

## 10. Stack

Python, sqlglot and DuckDB. The server is the standard library's and the page is plain HTML, CSS and JavaScript. The browser only draws.

Out of scope: other dialects, lineage from query logs, stored procedures, scheduling, and any claim of full SQL support.

## 11. What changed after the design

- **Finding the cause.** The planned score (section 9) lost to the simpler rule, with guessed and then with measured rates. The app now starts from the tables where failures begin and uses the score only to order suspects. All three versions are in [benchmarks.md](benchmarks.md#three-versions).
- **Failed builds need their own edges.** If a source column is renamed, a model that reads it does not run, and all its rows stay old. The lineage of the SQL does not contain that, so edges from everything the model reads to all its rows are added while the model fails.
- **Positions of refusals.** Nine expected positions in `fixtures/refused.sql` were corrected after the first run: they were miscounted, or pointed at the start of the query and not at the word at fault. The lineage labels were not changed.
- **`DECIMAL(15, 4)`** was refused at first, because its numbers are a node type that was not on the allow-list. TPC-DS showed it. The guard worked as intended, and the type was added.
- **Unused CTEs.** The engine refused some generated queries that DuckDB accepted. DuckDB does not check a CTE that nothing reads, and those were invalid. The engine still refuses them, and the generator no longer writes them.
- **Two outputs with one name** are refused, because DuckDB renames the second one (`id_1`) in some places and not in others.
- **The page** shows failures on source tables only. The benchmark also breaks the models.
