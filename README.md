# Data Lineage

Click a number in a report and see every source column behind it, the SQL that connects them, and which upstream table broke it.

[![tests](https://github.com/sankrantisrikar/data-lineage/actions/workflows/ci.yml/badge.svg)](https://github.com/sankrantisrikar/data-lineage/actions/workflows/ci.yml)

![The guided demo: tracing a margin to four source columns, adding the columns that only filter, breaking a source, naming the cause, a failure no report notices, and a refused query](docs/media/demo.gif)

This is a real recording of the app running locally ([video](docs/media/demo.mp4)). You can also [click through a recorded run](https://sankrantisrikar.github.io/data-lineage/demo/). That page replays saved answers; nothing is computed behind it, but every column and every source failure can be chosen.

```bash
git clone https://github.com/sankrantisrikar/data-lineage.git
cd data-lineage
make demo
```

Needs Python 3.13 (tested on macOS and in a 2-core Linux container). No API key and no account. The shop and its data are invented.

## The problem

A revenue figure looks wrong. It comes from a query on a table that comes from another query, five steps deep. Which source column could have caused it?

Searching for the name does not work: names change at every step, and the same name means different columns. Table-level lineage says too much, because every table seems to depend on everything. Tools that follow values miss another kind of cause. In `sum(amount) WHERE status = 'paid'`, the total never contains `status`, but a change in `status` changes the total.

## How it works

```mermaid
flowchart LR
    a["SQL of each model"] --> b["Parser (sqlglot)"]
    b --> c["Allow-list:<br>refuse what is not supported"]
    c --> d["Resolver:<br>what does each name mean?"]
    d --> e["One graph,<br>value and filter edges"]
    e --> f["Trace a column"]
    e --> g["What could a failure affect?"]
    h["Checks on the real tables"] --> i["Where did it start?"]
    e --> i
```

- **Two kinds of dependency.** A *value* column is part of the expression that computes the output. A *filter* column only decides which rows take part.
- **The one rule:** a path is as strong as its weakest edge. A source is a value only if some path to it has value edges all the way. This works the same inside one query and across the whole warehouse: [`lineage/graph.py`](lineage/graph.py).
- **The resolver** handles aliases, CTEs, subqueries, joins, set operations, `*` and windows: [`lineage/resolve.py`](lineage/resolve.py). sqlglot only parses.
- **No silent partial answers.** Anything not on the allow-list is refused with its line and column. After each analysis, every column reference must have been used, or the query is refused too.

![The first step of the demo: the daily margin traced through three layers to four source columns, with the SQL beside the map](docs/media/map.png)

## Results

**51 labelled queries**, with 113 value and 195 filter dependencies. The labels were written and committed before the engine.

<!-- table:labelled -->
| Method | Value precision | Value recall | Filter precision | Filter recall | Either precision | Either recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| This engine | 100% | 100% | 100% | 100% | 100% | 100% |
| sqlglot's lineage | 89% | 100% | none reported | 0% | 100% | 41% |
| Name matching | 73% | 84% | 58% | 92% | 69% | 98% |
<!-- end -->

- **On values, sqlglot is as good.** It found all 113. Its 14 "wrong" ones are columns we call filters, such as window keys: a different definition, not an error.
- **The difference is filters**, 63% of the labelled dependencies. sqlglot's lineage does not report them.
- A perfect score on our own labels is weak evidence. So we also ran the queries.

**Running queries, without reading SQL.** Fill small tables with random rows, change one source column in DuckDB, and see which outputs change. 1,434 generated queries, 171,290 runs.

<!-- table:running -->
| Method | Missed, of 14,506 dependencies seen | Missed, of 2,634 values seen |
| --- | ---: | ---: |
| This engine | 0 | 0 |
| sqlglot's lineage | 9,159 | 0 |
| Name matching | 108 | 727 |
<!-- end -->

**Public queries we did not write**, checked the same way:

<!-- table:public -->
| Suite | Queries | Supported | Reported dependencies seen when run | Queries with a missed one | Queries that gave no rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| TPC-H | 22 | 22 | 477 of 738 | 0 | 0 |
| TPC-DS | 99 | 90 | 4,255 of 10,127 | 0 | 27 |
<!-- end -->

**Finding the broken table.** We broke the shop in 192 ways, with two sets of data each. 306 of these 384 failures raised an alert on a report. How often does each rule name the right table?

<!-- table:cause -->
| Rule | One fault | Plus an unrelated fault | 40% of tables unchecked | Both |
| --- | ---: | ---: | ---: | ---: |
| This project: where failures begin, then score | 99% | 80% | 70% | 59% |
| Where failures begin, column lineage | 99% | 79% | 70% | 59% |
| Where failures begin, table lineage | 99% | 67% | 70% | 51% |
| Score only | 81% | 68% | 72% | 59% |
| Nearest failing table | 52% | 38% | 51% | 38% |
<!-- end -->

- **With one failure, plain table lineage is enough.** Column lineage helps when something unrelated is broken too.
- **Our scoring idea did not pay off.** The first version, with guessed numbers, was worse than the simple rule. The final version starts from the simple rule, and the score adds nothing we can measure to the first answer. [All three versions](docs/benchmarks.md#three-versions).
- With 40% of tables unchecked, every rule is wrong at least a quarter of the time.

Methods, intervals, speed and raw files: [docs/benchmarks.md](docs/benchmarks.md).

## What was tested

167 automated tests, including these attempts to break it:

| Attempt | Result |
|---|---|
| 28 queries with unsupported SQL or bad names | All refused, at the expected line and column |
| One name for both an alias and a column | DuckDB's rule differs by clause. All 8 cases match what DuckDB does |
| Remove the code that reads `WHERE` | The engine notices the unused column and refuses to answer |
| Break every table and column of the shop in every way | No check failed where the lineage said nothing could change |
| Plant 15 bugs one at a time ([script](scripts/mutation_check.py)) | All caught, but **the labels alone missed 3 and running alone missed 3**. Neither is enough |
| Lose half of the refunds | **No report notices**, although two of them are now wrong. The demo shows this |

## Design trade-offs

| Choice | Gains | Costs |
|---|---|---|
| Refuse what is not on a list | No wrong answer that looks complete | Refuses some SQL that sqlglot answers correctly |
| A `CASE` condition is a value | Two ways to write the same test get the same answer | Differs from OpenLineage, which calls it indirect |
| Report every possible dependency | Nothing seen in 171,290 runs was missed | Many never matter in practice: 37% were not seen to change anything |
| One dialect (DuckDB) | Every rule can be checked by running it | Snowflake or BigQuery resolve some names differently |

## Limitations

- **A subset of one dialect.** No recursive CTEs, `PIVOT`, `UNNEST`, `ROLLUP`, lateral joins or `SELECT *` without a catalogue. The [full list](docs/decisions.md#5-sql-subset) is short to read.
- **The labels were written by Claude** and have not been checked by hand by Srikar.
- Running finds missed dependencies only. It cannot prove that a reported one matters, and it checks values only when a marker survives. [Where it is blind](docs/decisions.md#7-how-we-know-it-is-right).
- 27 of the 90 supported TPC-DS queries returned no rows at our small scale, so running says little about them.
- The failures are ones we thought of, in a shop we built. Real warehouses are larger and break in other ways.
- It reads SQL files. It does not connect to a warehouse, a scheduler or query logs.

## Commands

| Command | What it runs |
|---|---|
| `make demo` | The app, on a free local port |
| `make test` | All tests, about a minute. Browser tests are skipped if no browser is installed |
| `make lint` | Style, and that every table matches its result file |
| `make bench` | Every benchmark, about 5 minutes, then refreshes the tables. Downloads DuckDB's TPC extensions once |
| `make mutants` | Plants 15 bugs and shows which tests notice |
| `make record` | Re-creates the screenshot, video and replay |

`lineage/` is the engine, checks, server and page. `verify/` runs and generates queries, `warehouse/` is the shop, `fixtures/` holds the labels, `bench/` writes `results/`. Design history is in [docs/decisions.md](docs/decisions.md), interview notes in [docs/interview.md](docs/interview.md).

## Credits and license

Built by Srikar Sankranti with substantial help from Claude, Anthropic's AI model, which wrote much of the code, tests and documentation under my direction.

[sqlglot](https://github.com/tobymao/sqlglot) (MIT) parses the SQL and is the baseline. [DuckDB](https://duckdb.org) (MIT) runs it. The TPC-H and TPC-DS queries come from DuckDB's extensions at run time; none are stored here, and our numbers are not TPC results. The code is under the [MIT License](LICENSE).
