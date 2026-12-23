"""Plant one bug at a time in a copy of the engine, and see which kind of test notices.

  python -m scripts.mutation_check

The labels and the running-based check are run separately, to show what each is worth on its own.
A clean copy runs first, because a broken harness would look like a catch.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUITES = {"labels": ["tests/test_labelled.py"], "running": ["tests/test_running.py", "-k", "generated_queries"]}
BUGS = [  # what goes wrong, file, right text, wrong text
    ("the right side of a UNION is ignored", "resolve.py",
     "self.connect(from_right, target, VALUE, at)", "self.connect(from_left, target, VALUE, at)"),
    ("UNION and INTERSECT do not compare rows", "resolve.py",
     'compares_rows = not is_union or node.args.get("distinct")', "compares_rows = False"),
    ("the right side of EXCEPT supplies values", "resolve.py",
     "            if is_union:\n", "            if True:\n"),
    ("window keys are ignored", "resolve.py",
     "                if key:\n                    self.feed(key, target, FILTER, scope)",
     "                if key:\n                    self.feed(key, None, FILTER, scope)"),
    ("ON conditions are ignored", "resolve.py",
     'self.feed(node.args["on"], result.rows, FILTER, scope)', 'self.feed(node.args["on"], None, FILTER, scope)'),
    ("WHERE prefers the alias", "resolve.py", 'self.clause(node, "where", result, scope)',
     'self.clause(node, "where", result, replace(scope, alias_first=frozenset(scope.aliases)))'),
    ("HAVING prefers the column", "resolve.py",
     "replace(scope, alias_first=frozenset(scope.aliases) - group_keys)", "scope"),
    ("a right join with USING takes the left column", "resolve.py", '"RIGHT": right', '"RIGHT": left'),
    ("a full join with USING takes only the left column", "resolve.py", '"FULL": left + right', '"FULL": left'),
    ("ORDER BY with LIMIT is ignored", "resolve.py", "target = result if cuts else None", "target = None"),
    ("DISTINCT is ignored", "resolve.py", "        if not distinct:\n", "        if True:\n"),
    ("the rows of a subquery are ignored", "resolve.py",
     "self.connect(inner.rows, target, FILTER, extent(node))", "self.connect(inner.rows, None, FILTER, extent(node))"),
    ("filters inside a CTE are lost", "resolve.py",
     "self.connect(relation.rows, result.rows, FILTER, extent(node))",
     "self.connect(relation.rows, None, FILTER, extent(node))"),
    ("a semi join leaves its columns visible", "resolve.py", "            del scope.relations[alias]\n", ""),
    ("a filter on the path counts as a value", "graph.py", "(edge.kind == VALUE or not value_only)", "True"),
]


def passes(suite: str, bug: tuple | None) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder)
        for part in ("lineage", "verify", "tests", "fixtures", "warehouse"):
            shutil.copytree(ROOT / part, copy / part)
        shutil.copy(ROOT / "pyproject.toml", copy)
        if bug:
            _, name, right, wrong = bug
            file = copy / "lineage" / name
            code = file.read_text()
            assert code.count(right) == 1, f"'{right}' must appear once in {name}"
            file.write_text(code.replace(right, wrong))
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", *SUITES[suite]], cwd=copy,
                              capture_output=True, text=True)
        if done.returncode not in (0, 1):
            raise SystemExit(f"The tests did not run:\n{done.stdout}{done.stderr}")
        return done.returncode == 0


def main() -> None:
    for suite in SUITES:
        if not passes(suite, None):
            raise SystemExit(f"The {suite} fail on the clean copy, so this check proves nothing.")
    print("clean copy: both pass")
    caught = {}
    for bug in BUGS:
        caught[bug[0]] = {suite: not passes(suite, bug) for suite in SUITES}
        print(caught[bug[0]], bug[0], flush=True)
    path = ROOT / "results" / "mutations.json"
    path.write_text(json.dumps({"clean_copy_passes": True, "bugs": len(BUGS), "caught": caught}, indent=1) + "\n")
    if not all(any(found.values()) for found in caught.values()):
        raise SystemExit("Some planted bugs were missed by both.")


if __name__ == "__main__":
    main()
