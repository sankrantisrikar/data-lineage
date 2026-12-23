"""Precision and recall on the labelled queries, for the engine, sqlglot's lineage and name matching."""
from __future__ import annotations

from collections import Counter

from lineage.errors import LineageError
from lineage.fixtures import catalogue, labelled, refused
from lineage.graph import FILTER, VALUE
from lineage.resolve import analyse
from verify.baselines import by_name, by_sqlglot
from verify.compare import SCHEMA, engine_claims

from .common import resample, save, sign_test

METHODS = {
    "engine": lambda query: engine_claims(query.sql),
    "sqlglot": lambda query: by_sqlglot(query.sql, SCHEMA),
    "names": lambda query: by_name(query.sql, list(query.expected), SCHEMA),
}


def triples(answer: dict[str, dict[str, str]], kind: str | None) -> set[tuple]:
    """(output, source, kind). With no kind, only whether a dependency exists."""
    return {(output, source, kind and found) for output, sources in answer.items()
            for source, found in sources.items() if kind in (None, found)}


def count(expected: dict, answer: dict, kind: str | None) -> Counter:
    want, got = triples(expected, kind), triples(answer, kind)
    return Counter(right=len(want & got), wrong=len(got - want), missed=len(want - got))


def precision(counts: list[Counter]) -> float:
    total = sum(counts, Counter())
    return total["right"] / max(1, total["right"] + total["wrong"])


def recall(counts: list[Counter]) -> float:
    total = sum(counts, Counter())
    return total["right"] / max(1, total["right"] + total["missed"])


def score(counts: list[Counter]) -> dict:
    total = sum(counts, Counter())
    return {**{key: total[key] for key in ("right", "wrong", "missed")},
            "precision": precision(counts), "precision_95": resample(counts, precision),
            "recall": recall(counts), "recall_95": resample(counts, recall)}


def what_happens(sql: str, method: str) -> str:
    try:
        if method == "engine":
            analyse(sql, catalogue())
        else:
            by_sqlglot(sql, SCHEMA)
    except LineageError:
        return "refused with a position"
    except Exception:  # sqlglot raises many types
        return "raised an error"
    return "answered"


def main() -> None:
    queries = labelled()
    answers = {method: [run(query) for query in queries] for method, run in METHODS.items()}
    kinds = {"value": VALUE, "filter": FILTER, "either": None}
    scores = {method: {name: score([count(query.expected, answer, kind)
                                    for query, answer in zip(queries, answers[method], strict=True)])
                       for name, kind in kinds.items()} for method in METHODS}

    def values_right(method: str) -> list[bool]:
        return [triples(query.expected, VALUE) == triples(answer, VALUE)
                for query, answer in zip(queries, answers[method], strict=True)]

    engine, other = values_right("engine"), values_right("sqlglot")
    only_engine = sum(a and not b for a, b in zip(engine, other, strict=True))
    only_sqlglot = sum(b and not a for a, b in zip(engine, other, strict=True))
    save("accuracy", {
        "queries": len(queries),
        "outputs": sum(len(query.expected) for query in queries),
        "scores": scores,
        "queries_with_every_value_right": {method: sum(values_right(method)) for method in METHODS},
        "engine_against_sqlglot_on_values": {
            "only_engine_right": only_engine, "only_sqlglot_right": only_sqlglot,
            "p": sign_test(only_engine, only_sqlglot)},
        "sqlglot_value_differences": {
            query.name: {
                "extra": sorted(f"{o} <- {s}" for o, s, _ in triples(answer, VALUE) - triples(query.expected, VALUE)),
                "missing": sorted(f"{o} <- {s}" for o, s, _ in triples(query.expected, VALUE) - triples(answer, VALUE))}
            for query, answer in zip(queries, answers["sqlglot"], strict=True)
            if triples(answer, VALUE) != triples(query.expected, VALUE)},
        "refused_set": {query.name: {method: what_happens(query.sql, method) for method in ("engine", "sqlglot")}
                        for query in refused()},
    })


if __name__ == "__main__":
    main()
