# Benchmarks

Apple M4, 10 cores, 16 GB, macOS. Python 3.13.5, sqlglot 30.41.0, DuckDB 2.0.1. Other projects were running on the same machine, so the load average is recorded and times are medians. `make bench` rewrites every file and table here.

<!-- table:about -->
| File | Date | Commit | Load average at the end |
| --- | ---: | ---: | ---: |
| `results/accuracy.json` | 2026-12-23 | 10ef261 | 3.8 |
| `results/running.json` | 2026-12-23 | 10ef261 | 4.9 |
| `results/public_queries.json` | 2026-12-23 | 10ef261 | 4.1 |
| `results/rootcause.json` | 2026-12-23 | 10ef261 | 4.9 |
| `results/speed.json` | 2026-12-23 | 10ef261 | 4.6 |
<!-- end -->

`results/rootcause_guessed.json` and `results/rootcause_measured.json` are earlier versions, kept for comparison. `results/mutations.json` comes from `make mutants`.

## Labelled queries

51 queries, 110 output columns. A dependency is one (output, source column, kind). Intervals are bootstrapped over whole queries, because columns of one query are alike.

<!-- table:labelled_counts -->
| Method and kind | Right | Wrong | Missed | Precision (95%) | Recall (95%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| This engine, value | 113 | 0 | 0 | 100% (100% to 100%) | 100% (100% to 100%) |
| This engine, filter | 195 | 0 | 0 | 100% (100% to 100%) | 100% (100% to 100%) |
| This engine, either | 308 | 0 | 0 | 100% (100% to 100%) | 100% (100% to 100%) |
| sqlglot's lineage, value | 113 | 14 | 0 | 89% (82% to 96%) | 100% (100% to 100%) |
| sqlglot's lineage, filter | 0 | 0 | 195 | none reported | 0% |
| sqlglot's lineage, either | 127 | 0 | 181 | 100% (100% to 100%) | 41% (34% to 50%) |
| Name matching, value | 95 | 35 | 18 | 73% (65% to 81%) | 84% (75% to 93%) |
| Name matching, filter | 179 | 129 | 16 | 58% (49% to 66%) | 92% (86% to 96%) |
| Name matching, either | 301 | 137 | 7 | 69% (63% to 74%) | 98% (95% to 100%) |
<!-- end -->

"Either" ignores the kind and asks only whether the dependency exists.

On values alone, the engine matches the label in 51 queries and sqlglot in 43 (8 to 0, exact sign test p = 0.008). **This is not a quality difference.** In all 8, sqlglot reports a column that our definition calls a filter: window keys, `ORDER BY` inside an aggregate, `FILTER (WHERE ...)`, the right side of `EXCEPT` and `INTERSECT`, and the second column of `USING`. With "either", its precision is 100%.

A perfect score needs suspicion. The labels and the engine share an author and a definition, and the labels were committed first (`61395ba`), so the engine could not shape them. Nine expected positions of refusals were corrected afterwards: the first ones were miscounted or pointed at the start of the query instead of the word at fault. No lineage label was changed.

**The 28 queries to refuse:** the engine refuses all. sqlglot's lineage answers 23 and raises an error for 5. Some of its answers are right, since it handles more SQL. Others are about unknown or ambiguous columns, where no right answer exists.

## Running queries

`verify/running.py` knows nothing about SQL and imports nothing from the engine. For each source column, five times: fill the tables with 9 random rows, run, change the column, run again, and compare the values in each output column. A second change puts huge numbers or marked text into half of the rows, and looks for them in the output.

The generator writes joins of all kinds, CTEs, nested and correlated subqueries, set operations, windows, `QUALIFY`, `DISTINCT` and limits. Output names are drawn from real column names, so aliases hide columns. 1,500 were generated from seeds not used in development; DuckDB rejected 66. The rest have 2.8 `SELECT`s and 2.0 joins on average.

<!-- table:running -->
| Method | Missed, of 14,506 dependencies seen | Missed, of 2,634 values seen |
| --- | ---: | ---: |
| This engine | 0 | 0 |
| sqlglot's lineage | 9,159 | 0 |
| Name matching | 108 | 727 |
<!-- end -->

No query showed a missed dependency. With 1,434 queries, the 95% interval for the share that would is 0 to 0.27%, for queries like these.

**How much was confirmed?** 14,506 of the 23,138 reported dependencies were seen (63%), and 2,634 of 4,851 values (54%). The rest are not known to be wrong. A join key may never match in 9 rows, and a comparison hides a marker.

**Public queries.** TPC-H and TPC-DS from DuckDB's extensions, at scale 0.01, two shuffles for each column named in the query:

<!-- table:public -->
| Suite | Queries | Supported | Reported dependencies seen when run | Queries with a missed one | Queries that gave no rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| TPC-H | 22 | 22 | 477 of 738 | 0 | 0 |
| TPC-DS | 99 | 90 | 4,255 of 10,127 | 0 | 27 |
<!-- end -->

The nine refusals are all `ROLLUP`. On the first run 13 were refused; four of them only because of `DECIMAL(15, 4)`, which was then added to the allow-list. 12 of the 2,938 TPC-DS runs failed, because shuffled data made a subquery return two rows.

## Planted bugs

<!-- table:mutations -->
| Planted bug | Labels | Running queries |
| --- | ---: | ---: |
| The right side of a UNION is ignored | caught | caught |
| UNION and INTERSECT do not compare rows | caught | caught |
| The right side of EXCEPT supplies values | caught | missed |
| Window keys are ignored | caught | caught |
| ON conditions are ignored | caught | caught |
| WHERE prefers the alias | caught | caught |
| HAVING prefers the column | caught | missed |
| A right join with USING takes the left column | missed | caught |
| A full join with USING takes only the left column | caught | caught |
| ORDER BY with LIMIT is ignored | caught | caught |
| DISTINCT is ignored | caught | caught |
| The rows of a subquery are ignored | caught | caught |
| Filters inside a CTE are lost | missed | caught |
| A semi join leaves its columns visible | missed | caught |
| A filter on the path counts as a value | caught | missed |
<!-- end -->

Running cannot see an answer that claims too much, which explains the two bugs about values. It missed the `HAVING` bug because few generated queries reach it. The labels missed three because no labelled query had that shape. Tests for those three were added afterwards.

## Finding the cause

Every fault on every table and column (192), each with two sets of data. From the failed checks on reports, one is drawn as the alert. The rules must name the broken table. If a rule names several, it gets a share of the point.

- **Unrelated fault:** a second failure elsewhere, one that does not raise this alert on its own.
- **Unchecked:** each table that is not a report loses its checks with probability 40%.

<!-- table:cause_details -->
| Condition and rule | Right (95%) | This project better | Worse | p |
| --- | ---: | ---: | ---: | ---: |
| One fault: this project: where failures begin, then score | 99% (98% to 100%) |  |  |  |
| One fault: where failures begin, column lineage | 99% (98% to 100%) | 0 | 0 | 1.000 |
| One fault: where failures begin, table lineage | 99% (98% to 100%) | 0 | 0 | 1.000 |
| One fault: score only | 81% (77% to 86%) | 54 | 0 | < 0.001 |
| One fault: nearest failing table | 52% (46% to 58%) | 143 | 0 | < 0.001 |
| Plus an unrelated fault: this project: where failures begin, then score | 80% (75% to 84%) |  |  |  |
| Plus an unrelated fault: where failures begin, column lineage | 79% (75% to 83%) | 17 | 11 | 0.345 |
| Plus an unrelated fault: where failures begin, table lineage | 67% (62% to 71%) | 67 | 11 | < 0.001 |
| Plus an unrelated fault: score only | 68% (63% to 73%) | 49 | 13 | < 0.001 |
| Plus an unrelated fault: nearest failing table | 38% (32% to 43%) | 149 | 18 | < 0.001 |
| 40% of tables unchecked: this project: where failures begin, then score | 70% (65% to 75%) |  |  |  |
| 40% of tables unchecked: where failures begin, column lineage | 70% (65% to 75%) | 0 | 0 | 1.000 |
| 40% of tables unchecked: where failures begin, table lineage | 70% (65% to 75%) | 0 | 0 | 1.000 |
| 40% of tables unchecked: score only | 72% (68% to 77%) | 32 | 50 | 0.060 |
| 40% of tables unchecked: nearest failing table | 51% (45% to 56%) | 60 | 0 | < 0.001 |
| Both: this project: where failures begin, then score | 59% (54% to 65%) |  |  |  |
| Both: where failures begin, column lineage | 59% (53% to 65%) | 7 | 5 | 0.774 |
| Both: where failures begin, table lineage | 51% (46% to 56%) | 39 | 5 | < 0.001 |
| Both: score only | 59% (54% to 64%) | 43 | 53 | 0.358 |
| Both: nearest failing table | 38% (33% to 44%) | 75 | 8 | < 0.001 |
<!-- end -->

"Better" and "worse" count single cases, and p is an exact sign test. The ranking puts the right table in its first three in 99%, 93%, 95% and 86% of cases, in the order of the table.

Healthy builds: 2 false alarms in 8,920 checks on 40 builds.

### Three versions

The first plan was a score for each candidate: how well does "this column broke" explain which checks failed? Each version ran once, on data the others had not used.

<!-- table:cause_versions -->
| Version | One fault | Plus an unrelated fault | 40% of tables unchecked | Both |
| --- | ---: | ---: | ---: | ---: |
| 1. Score with guessed rates | 68% | 60% | 54% | 48% |
| Same data: where failures begin, column lineage | 100% | 81% | 69% | 59% |
| 2. Score with measured rates | 86% | 69% | 71% | 53% |
| Same data: where failures begin, column lineage | 100% | 82% | 72% | 62% |
| 3. Where failures begin, then score | 99% | 80% | 70% | 59% |
| Same data: where failures begin, column lineage | 99% | 79% | 70% | 59% |
<!-- end -->

1. **Guessed rates**, fixed in advance: 80% of checks fail downstream through values, 30% through filters. Much worse than the simple rule. Most checks do not fail even when something upstream breaks, so healthy checks counted far too strongly against the real cause.
2. **Measured rates**, learned from faults in *other* tables only. Better, but still behind with one failure.
3. **The simple rule first, the score second.** This is what the app uses. The score only orders tables where failures begin side by side. Compared with the simple rule alone, that is no clear gain (p = 0.34 with an unrelated fault). An earlier run of version 3, with other second faults drawn, gave p = 0.04. One of two is not evidence.

We stopped there. What the score does add is an order for the remaining suspects.

### What the checks notice

One fault, before any rule is applied:

<!-- table:detection -->
| Failure | Cases | Some check failed | A check on the broken table failed | A report raised an alert |
| --- | ---: | ---: | ---: | ---: |
| column removed | 52 | 52 | 52 | 31 |
| lost rows | 36 | 36 | 36 | 32 |
| not rebuilt | 22 | 9 | 6 | 9 |
| nulls | 142 | 134 | 134 | 110 |
| renamed values | 24 | 24 | 24 | 24 |
| repeated rows | 36 | 34 | 34 | 32 |
| stale | 8 | 8 | 8 | 6 |
| wrong unit | 64 | 64 | 64 | 62 |
<!-- end -->

"Not rebuilt" is hard to see because one day in sixty changes little, and some models have no date to check.

## Speed

Each CTE reads the one before, joins the source and passes on 12 columns.

<!-- table:speed -->
| CTEs | Characters | Graph edges | Parsing alone | This engine, with parsing | sqlglot's lineage |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 50 | 50 | 0.1 ms | 0.3 ms | 2.7 ms |
| 5 | 1,286 | 214 | 1.7 ms | 4.4 ms | 18.7 ms |
| 10 | 2,831 | 419 | 3.4 ms | 9.6 ms | 37.9 ms |
| 20 | 5,951 | 829 | 8.0 ms | 21.4 ms | 98.2 ms |
| 40 | 12,191 | 1,649 | 14.9 ms | 50.9 ms | 202.5 ms |
<!-- end -->

sqlglot does more work here: it rewrites the query and keeps an expression for each step. The comparison shows only that the engine is fast enough to run on every save.

Tracing one column in a synthetic graph, where each column reads two columns from the layer before:

<!-- table:graph -->
| Tables | Columns | Edges | Columns reached | Upstream | Downstream |
| --- | ---: | ---: | ---: | ---: | ---: |
| 100 | 1,000 | 2,720 | 43 | 0.0 ms | 0.0 ms |
| 1,000 | 10,000 | 33,320 | 2,428 | 2.8 ms | 1.0 ms |
| 5,000 | 50,000 | 169,320 | 14,428 | 21.6 ms | 7.8 ms |
| 10,000 | 100,000 | 339,320 | 29,428 | 48.7 ms | 18.1 ms |
<!-- end -->
