"""How long analysis takes as queries grow, and how long a trace takes as the graph grows."""
from __future__ import annotations

from statistics import median
from time import perf_counter

from sqlglot import parse_one

from lineage.graph import FILTER, ROWS, VALUE, Edge, Graph, Node
from lineage.resolve import analyse
from verify.baselines import by_sqlglot

from .common import save

REPEATS = 7
SCHEMA = {"events": {f"c{i}": "int" for i in range(12)}}


def long_query(ctes: int) -> str:
    """Each CTE reads the one before it, joins the source again, and passes 12 columns on."""
    parts = ["s0 AS (SELECT * FROM events)"]
    for i in range(1, ctes):
        columns = ", ".join(f"a.c{c} + b.c{(c + 1) % 12} AS c{c}" for c in range(12))
        parts.append(f"s{i} AS (SELECT {columns} FROM s{i - 1} AS a JOIN events AS b ON a.c0 = b.c0 WHERE b.c1 > {i})")
    return "WITH " + ",\n".join(parts) + f"\nSELECT * FROM s{ctes - 1}"


def layered_graph(layers: int, width: int = 20, columns: int = 10) -> Graph:
    """`width` tables per layer. Every column reads one value from each of two tables in the layer before."""
    graph = Graph()
    for layer in range(1, layers):
        for table in range(width):
            name = f"m{layer}_{table}"
            parents = [f"m{layer - 1}_{(table + shift) % width}" for shift in (0, 1)]
            for column in range(columns):
                graph.add(Edge(Node(name, ROWS), Node(name, f"c{column}"), FILTER))
                for parent in parents:
                    graph.add(Edge(Node(parent, f"c{column}"), Node(name, f"c{column}"), VALUE))
            for parent in parents:
                graph.add(Edge(Node(parent, ROWS), Node(name, ROWS), FILTER))
                graph.add(Edge(Node(parent, "c0"), Node(name, ROWS), FILTER))
    return graph


def milliseconds(work) -> dict[str, float]:
    times = []
    for _ in range(REPEATS):
        started = perf_counter()
        work()
        times.append((perf_counter() - started) * 1000)
    return {"median": median(times), "fastest": min(times), "slowest": max(times)}


def main() -> None:
    queries = []
    for ctes in (1, 5, 10, 20, 40):
        sql = long_query(ctes)
        queries.append({"ctes": ctes, "characters": len(sql),
                        "edges": len(analyse(sql, {"events": list(SCHEMA["events"])}).graph.edges),
                        "parse_only": milliseconds(lambda sql=sql: parse_one(sql, dialect="duckdb")),
                        "engine": milliseconds(lambda sql=sql: analyse(sql, {"events": list(SCHEMA["events"])})),
                        "sqlglot_lineage": milliseconds(lambda sql=sql: by_sqlglot(sql, SCHEMA))})
        print(queries[-1])
    graphs = []
    for layers in (5, 50, 250, 500):
        graph = layered_graph(layers)
        last, first = Node(f"m{layers - 1}_0", "c1"), Node("m0_0", "c1")
        graphs.append({"tables": layers * 20, "columns": layers * 200, "edges": len(graph.edges),
                       "reached": len(graph.upstream(last)),
                       "upstream": milliseconds(lambda g=graph, n=last: g.upstream(n)),
                       "downstream": milliseconds(lambda g=graph, n=first: g.downstream(n))})
        print(graphs[-1])
    save("speed", {"repeats": REPEATS, "queries": queries, "graphs": graphs})


if __name__ == "__main__":
    main()
