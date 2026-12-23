"""What every result file records, and the statistics used in more than one benchmark."""
from __future__ import annotations

import json
import os
import platform
import random
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from math import comb, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"


def save(name: str, result: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    code = ["lineage", "verify", "warehouse", "fixtures", "bench"]
    changed = subprocess.run(["git", "status", "--porcelain", "--", *code], cwd=ROOT, capture_output=True,
                             text=True).stdout.strip()
    about = {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": git.stdout.strip() + (" with uncommitted changes" if changed else ""),
        "machine": f"{platform.system()} {platform.machine()}, {os.cpu_count()} cores",
        "python": platform.python_version(),
        "sqlglot": version("sqlglot"),
        "duckdb": version("duckdb"),
        "load_average_at_end": round(os.getloadavg()[0], 1),
    }
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps({"about": about, **result}, indent=1) + "\n")
    print(f"Wrote {path}")


def wilson(hits: int, total: int) -> list[float]:
    """95% interval for a share. It behaves near 0% and 100%, where the usual formula does not."""
    if not total:
        return [0.0, 1.0]
    z, share = 1.96, hits / total
    middle = (share + z * z / (2 * total)) / (1 + z * z / total)
    half = z * sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return [max(0.0, middle - half), min(1.0, middle + half)]


def sign_test(first_better: int, second_better: int) -> float:
    """Exact two-sided p-value for paired results. Ties carry no information and are left out."""
    n, k = first_better + second_better, min(first_better, second_better)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n) if n else 1.0


def resample(items: list, statistic, repeats: int = 2000, seed: int = 0) -> list[float]:
    """95% bootstrap interval. Whole queries are redrawn, because columns of one query are alike."""
    rng = random.Random(seed)
    values = sorted(statistic(rng.choices(items, k=len(items))) for _ in range(repeats))
    return [values[int(0.025 * repeats)], values[int(0.975 * repeats) - 1]]
