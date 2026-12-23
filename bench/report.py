"""Copy numbers from results/*.json into the tables in the README and docs.

  python -m bench.report           rewrite the tables
  python -m bench.report --check   fail if a table no longer matches its result file
"""
from __future__ import annotations

import json
import re
import sys

from .common import RESULTS, ROOT

DOCUMENTS = [ROOT / "README.md", ROOT / "docs" / "benchmarks.md", ROOT / "docs" / "interview.md"]
METHODS = {"engine": "This engine", "sqlglot": "sqlglot's lineage", "names": "Name matching"}
RULES = {"ranking": "This project: where failures begin, then score",
         "furthest by column": "Where failures begin, column lineage",
         "furthest": "Where failures begin, table lineage", "score only": "Score only",
         "nearest": "Nearest failing table"}
VERSIONS = {"rootcause_guessed": "1. Score with guessed rates", "rootcause_measured": "2. Score with measured rates",
            "rootcause": "3. Where failures begin, then score"}


def read(name: str) -> dict:
    return json.loads((RESULTS / f"{name}.json").read_text())


def percent(share: float, digits: int = 0) -> str:
    return f"{share * 100:.{digits}f}%"


def with_range(share: float, bounds: list[float]) -> str:
    return f"{percent(share)} ({percent(bounds[0])} to {percent(bounds[1])})"


def p_value(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def table(heads: list[str], rows: list[list]) -> str:
    lines = [heads, ["---"] + ["---:"] * (len(heads) - 1), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def labelled_table() -> str:
    rows = []
    for method, title in METHODS.items():
        scores = read("accuracy")["scores"][method]
        cells = [percent(scores[kind][part])
                 for kind in ("value", "filter", "either") for part in ("precision", "recall")]
        if method == "sqlglot":
            cells[2] = "none reported"
        rows.append([title, *cells])
    return table(["Method", "Value precision", "Value recall", "Filter precision", "Filter recall", "Either precision",
                  "Either recall"], rows)


def labelled_counts() -> str:
    rows = []
    for method, title in METHODS.items():
        for kind in ("value", "filter", "either"):
            score = read("accuracy")["scores"][method][kind]
            if score["right"] + score["wrong"]:
                rows.append([f"{title}, {kind}", score["right"], score["wrong"], score["missed"],
                             with_range(score["precision"], score["precision_95"]),
                             with_range(score["recall"], score["recall_95"])])
            else:
                rows.append([f"{title}, {kind}", 0, 0, score["missed"], "none reported", percent(score["recall"])])
    return table(["Method and kind", "Right", "Wrong", "Missed", "Precision (95%)", "Recall (95%)"], rows)


def running_table() -> str:
    found = read("running")
    heads = [f"Missed, of {found['seen']:,} dependencies seen",
             f"Missed, of {found['seen_values']:,} values seen"]
    return table(["Method", *heads],
                 [[title, f"{found['missed'][method]['dependencies']:,}", f"{found['missed'][method]['values']:,}"]
                  for method, title in METHODS.items()])


def public_table() -> str:
    rows = [[name, found["queries"], found["supported"], f"{found['seen']:,} of {found['claimed']:,}",
             len(found["queries_with_a_missed_dependency"]), found["gave_no_rows"]]
            for name, found in zip(("TPC-H", "TPC-DS"), read("public_queries")["summary"].values(), strict=True)]
    return table(["Suite", "Queries", "Supported", "Reported dependencies seen when run", "Queries with a missed one",
                  "Queries that gave no rows"], rows)


def cause_table() -> str:
    accuracy = read("rootcause")["accuracy"]
    return table(["Rule", *(condition.capitalize() for condition in accuracy)], [
        [title, *(percent(methods[rule]["first"]) for methods in accuracy.values())] for rule, title in RULES.items()])


def cause_details() -> str:
    rows = []
    for condition, methods in read("rootcause")["accuracy"].items():
        for rule, title in RULES.items():
            found = methods[rule]
            compared = ["", "", ""] if rule == "ranking" else [found["ranking_better"], found["ranking_worse"],
                                                               p_value(found["p"])]
            rows.append([f"{condition.capitalize()}: {title.lower()}", with_range(found["first"], found["first_95"]),
                         *compared])
    return table(["Condition and rule", "Right (95%)", "This project better", "Worse", "p"], rows)


def cause_versions() -> str:
    conditions = list(read("rootcause")["accuracy"])
    rows = []
    for name, title in VERSIONS.items():
        accuracy = read(name)["accuracy"]
        rows.append([title, *(percent(accuracy[c]["ranking"]["first"]) for c in conditions)])
        rows.append(["Same data: where failures begin, column lineage",
                     *(percent(accuracy[c]["furthest by column"]["first"]) for c in conditions)])
    return table(["Version", *(condition.capitalize() for condition in conditions)], rows)


def detection_table() -> str:
    heads = ["Failure", "Cases", "Some check failed", "A check on the broken table failed", "A report raised an alert"]
    return table(heads, [
        [kind.replace("_", " "), found["cases"], found["noticed_anywhere"], found["noticed_at_the_broken_table"],
         found["reached_a_report"]] for kind, found in read("rootcause")["by_kind"].items()])


def speed_table() -> str:
    heads = ["CTEs", "Characters", "Graph edges", "Parsing alone", "This engine, with parsing", "sqlglot's lineage"]
    return table(heads, [
        [row["ctes"], f"{row['characters']:,}", f"{row['edges']:,}",
         *(f"{row[part]['median']:.1f} ms" for part in ("parse_only", "engine", "sqlglot_lineage"))]
        for row in read("speed")["queries"]])


def graph_table() -> str:
    return table(["Tables", "Columns", "Edges", "Columns reached", "Upstream", "Downstream"], [
        [f"{row['tables']:,}", f"{row['columns']:,}", f"{row['edges']:,}", f"{row['reached']:,}",
         *(f"{row[part]['median']:.1f} ms" for part in ("upstream", "downstream"))] for row in read("speed")["graphs"]])


def mutation_table() -> str:
    def word(caught: bool) -> str:
        return "caught" if caught else "missed"
    return table(["Planted bug", "Labels", "Running queries"], [
        [bug[0].upper() + bug[1:], word(found["labels"]), word(found["running"])]
        for bug, found in read("mutations")["caught"].items()])


def about_table() -> str:
    names = ("accuracy", "running", "public_queries", "rootcause", "speed")
    return table(["File", "Date", "Commit", "Load average at the end"], [
        [f"`results/{name}.json`", about["date"][:10], about["commit"], about["load_average_at_end"]]
        for name in names for about in [read(name)["about"]]])


TABLES = {"labelled": labelled_table, "labelled_counts": labelled_counts, "running": running_table,
          "public": public_table,
          "cause": cause_table, "cause_details": cause_details, "cause_versions": cause_versions,
          "detection": detection_table, "speed": speed_table, "graph": graph_table, "mutations": mutation_table,
          "about": about_table}


def filled(text: str) -> str:
    return re.sub(r"(<!-- table:(\w+) -->\n).*?(<!-- end -->)",
                  lambda found: f"{found[1]}{TABLES[found[2]]()}\n{found[3]}", text, flags=re.S)


def main() -> None:
    check = "--check" in sys.argv
    stale = []
    for document in DOCUMENTS:
        text = document.read_text()
        new = filled(text)
        if new != text:
            stale.append(document.name)
            if not check:
                document.write_text(new)
    if check and stale:
        raise SystemExit(f"These tables do not match results/: {', '.join(stale)}. Run python -m bench.report")
    print("Tables match the results." if check or not stale else f"Updated {', '.join(stale)}")


if __name__ == "__main__":
    main()
