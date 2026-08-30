"""The 5.3 divergence metric: how far a cold-booted instance drifts from a
continuously-running one, as a function of archived sessions N.

This is a different measurement from the cold-boot score and must never be
reported as the same number. The score asks how much of an artifact a reader can
reconstruct. This asks whether an instance rebuilt from the artifact behaves the
same way.

Metric. A held-out task battery is presented to both instances. Each task is a
forced choice between k options, constructed so that the options are
indistinguishable without accumulated state and separable with it. Divergence at
N is the proportion of tasks on which the two instances choose differently:

    D(N) = 1 - (1/T) * sum_t [ choice_continuous(t) == choice_coldboot(t) ]

Why forced choice rather than a judge. A judge model comparing free-text
outputs introduces a second instrument with its own failure modes on top of one
the study has already shown to fail silently. A forced choice is graded by string
equality, which cannot be talked into anything. The cost is that it measures only
divergence the battery is designed to expose, which is stated as a limitation
rather than smoothed over.

Chance floor. With k options and no shared state, two instances agree at rate
1/k, so D approaches 1 - 1/k, not 1. Divergence must be read against that floor,
and expected_floor() computes it for the battery in use. A raw D of 0.5 on a
two-option battery is chance: it means the archive carried nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

from analysis.stats import bootstrap_ci, mean


def divergence(continuous: dict[str, str], coldboot: dict[str, str]) -> dict:
    """Both arguments map task id -> chosen option id."""
    shared = sorted(set(continuous) & set(coldboot))
    if not shared:
        raise ValueError("no tasks answered by both instances")
    agree = [1.0 if continuous[t] == coldboot[t] else 0.0 for t in shared]
    d = 1.0 - mean(agree)
    lo, hi = bootstrap_ci([1.0 - a for a in agree])
    return {"divergence": d, "ci_lo": lo, "ci_hi": hi, "n_tasks": len(shared),
            "disagreed_on": [t for t, a in zip(shared, agree) if a == 0.0]}


def expected_floor(battery: list[dict]) -> float:
    """Divergence two unrelated instances would show by chance alone."""
    if not battery:
        return float("nan")
    return mean([1.0 - 1.0 / len(t["options"]) for t in battery])


def divergence_curve(runs: dict[int, dict], battery: list[dict]) -> dict:
    """runs maps N -> {"continuous": {...}, "coldboot": {...}}."""
    floor = expected_floor(battery)
    points = []
    for n in sorted(runs):
        d = divergence(runs[n]["continuous"], runs[n]["coldboot"])
        d["N"] = n
        d["above_chance"] = d["divergence"] > floor
        points.append(d)
    return {"chance_floor": floor, "points": points,
            "note": ("Divergence at or above the chance floor means the archive "
                     "conveyed nothing usable, not that the archive is merely "
                     "imperfect.")}


def load_battery(path: str | Path) -> list[dict]:
    return json.loads(Path(path).read_text())["tasks"]
