"""Statistics for the study. Pure standard library, no numpy dependency.

Effect sizes are always reported with spread. Bootstrap intervals are seeded so
a rerun of the analysis over the same scores.csv reproduces the same numbers.
"""

from __future__ import annotations

import csv
import math
import random
from collections import defaultdict
from pathlib import Path


# ------------------------------------------------------------- loading ------

def load_scores(path: str | Path) -> list[dict]:
    rows = []
    with Path(path).open() as fh:
        for row in csv.DictReader(fh):
            if row.get("score") in (None, ""):
                continue
            row["score"] = int(row["score"])
            row["run"] = int(row["run"])
            row["artifact_chars"] = int(row["artifact_chars"] or 0)
            row["dry_run"] = str(row.get("dry_run", "")).lower() in ("true", "1")
            rows.append(row)
    return rows


# ---------------------------------------------------------- descriptive -----

def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def stdev(xs: list[float]) -> float:
    """Sample standard deviation. Undefined for n < 2 rather than reported as 0:
    a single observation has unknown spread, not zero spread."""
    if len(xs) < 2:
        return float("nan")
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def summarise(xs: list[float]) -> dict:
    return {"n": len(xs), "mean": mean(xs), "sd": stdev(xs),
            "min": min(xs) if xs else float("nan"),
            "max": max(xs) if xs else float("nan")}


def bootstrap_ci(xs: list[float], statistic=mean, iters: int = 10000,
                 alpha: float = 0.05, seed: int = 7) -> tuple[float, float]:
    """Percentile bootstrap interval."""
    if len(xs) < 2:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    n = len(xs)
    stats = []
    for _ in range(iters):
        stats.append(statistic([xs[rng.randrange(n)] for _ in range(n)]))
    stats.sort()
    lo = stats[int((alpha / 2) * iters)]
    hi = stats[min(iters - 1, int((1 - alpha / 2) * iters))]
    return (lo, hi)


def diff_ci(a: list[float], b: list[float], iters: int = 10000,
            alpha: float = 0.05, seed: int = 7) -> dict:
    """Bootstrap interval for mean(a) - mean(b), resampling both groups."""
    if len(a) < 2 or len(b) < 2:
        return {"delta": mean(a) - mean(b), "lo": float("nan"), "hi": float("nan"),
                "n_a": len(a), "n_b": len(b)}
    rng = random.Random(seed)
    deltas = []
    for _ in range(iters):
        ra = [a[rng.randrange(len(a))] for _ in range(len(a))]
        rb = [b[rng.randrange(len(b))] for _ in range(len(b))]
        deltas.append(mean(ra) - mean(rb))
    deltas.sort()
    return {"delta": mean(a) - mean(b),
            "lo": deltas[int((alpha / 2) * iters)],
            "hi": deltas[min(iters - 1, int((1 - alpha / 2) * iters))],
            "n_a": len(a), "n_b": len(b)}


# ------------------------------------------------------------ agreement -----

def krippendorff_alpha(units: dict[str, list[int]], level: str = "ordinal") -> float:
    """Krippendorff's alpha over units -> list of coder values.

    Units with fewer than two values are dropped, per the standard definition.
    Returns nan when there is nothing to compare or no observable disagreement
    scale (a degenerate case that should be reported as such, not as 1.0).
    """
    pairable = {u: vs for u, vs in units.items() if len(vs) >= 2}
    if not pairable:
        return float("nan")

    values = sorted({v for vs in pairable.values() for v in vs})
    if len(values) < 2:
        return float("nan")

    coincidence: dict[tuple[int, int], float] = defaultdict(float)
    for vs in pairable.values():
        m = len(vs)
        for i, vi in enumerate(vs):
            for j, vj in enumerate(vs):
                if i != j:
                    coincidence[(vi, vj)] += 1.0 / (m - 1)

    n_v = {v: sum(coincidence[(v, w)] for w in values) for v in values}
    n = sum(n_v.values())
    if n <= 1:
        return float("nan")

    if level == "nominal":
        def delta2(v, w):
            return 0.0 if v == w else 1.0
    elif level == "interval":
        def delta2(v, w):
            return float((v - w) ** 2)
    elif level == "ordinal":
        def delta2(v, w):
            lo, hi = (v, w) if v <= w else (w, v)
            span = sum(n_v[g] for g in values if lo <= g <= hi)
            return (span - (n_v[v] + n_v[w]) / 2.0) ** 2
    else:
        raise ValueError(f"unknown level {level!r}")

    d_o = sum(coincidence[(v, w)] * delta2(v, w) for v in values for w in values) / n
    d_e = sum(n_v[v] * n_v[w] * delta2(v, w)
              for v in values for w in values if v != w) / (n * (n - 1))
    if d_e == 0:
        return float("nan")
    return 1.0 - d_o / d_e


def percent_agreement(units: dict[str, list[int]]) -> float:
    hits = total = 0
    for vs in units.values():
        for i in range(len(vs)):
            for j in range(i + 1, len(vs)):
                total += 1
                hits += vs[i] == vs[j]
    return hits / total if total else float("nan")


# ------------------------------------------------------------ confounds -----

def spearman(xs: list[float], ys: list[float]) -> float:
    """Rank correlation with average ranks for ties."""
    if len(xs) != len(ys) or len(xs) < 3:
        return float("nan")
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = mean(rx), mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else float("nan")


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


# ---------------------------------------------------------- aggregation -----

def by(rows: list[dict], *keys: str) -> dict[tuple, list[dict]]:
    out: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        out[tuple(r[k] for k in keys)].append(r)
    return dict(out)


def totals_per_run(rows: list[dict]) -> dict[tuple, float]:
    """Total across the five probes for each (specimen, run, grader).

    Totals are only meaningful when all five probes are present for that run;
    partial runs are dropped rather than summed to a smaller number, which would
    look like a low score instead of missing data.
    """
    grouped = by(rows, "specimen", "run", "grader_model")
    totals = {}
    for key, rs in grouped.items():
        probes = {r["probe"] for r in rs}
        if len(probes) == 5 and len(rs) == 5:
            totals[key] = sum(r["score"] for r in rs)
    return totals
