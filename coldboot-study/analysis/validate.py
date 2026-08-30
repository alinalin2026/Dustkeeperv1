"""Instrument validation (brief 5.0). Run this before looking at any headline
result, and stop if it fails.

Five gates:

  FLOOR       null controls sit at floor and prose sits above them
  AGREEMENT   reader and grader families disagree no more than a set bound
  HUMAN       a human scored >= 8 specimens on the same rubric
  CONTINUE    the revised CONTINUE probe is winnable
  LENGTH      score is not simply predicted by artifact length

A gate with no data is NOT a pass. It reports NOT RUN, and NOT RUN is blocking
for the headline result exactly as FAIL is - the instrument is unvalidated
either way.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis.stats import (by, krippendorff_alpha, load_scores, mean,
                            percent_agreement, spearman, stdev, totals_per_run)

FLOOR_MAX_TOTAL = 2.0        # out of 10, for null controls
ALPHA_MIN = 0.667            # conventional threshold for tentative conclusions
CONTINUE_MIN_WINNERS = 3     # distinct specimens that must reach 2 at least once
LENGTH_RHO_MAX = 0.5


def gate(name: str, status: str, detail: str, numbers: dict | None = None) -> dict:
    return {"gate": name, "status": status, "detail": detail,
            "numbers": numbers or {}}


def check_floor(rows: list[dict]) -> dict:
    totals = totals_per_run(rows)
    strat = {}
    for r in rows:
        strat[r["specimen"]] = r["stratum"]
    null_t = [v for k, v in totals.items() if strat.get(k[0]) == "null"]
    prose_t = [v for k, v in totals.items() if strat.get(k[0]) == "prose"]
    if not null_t or not prose_t:
        return gate("FLOOR", "NOT RUN",
                    "no scored null controls or no scored prose specimens")
    nums = {"null_mean": mean(null_t), "null_sd": stdev(null_t), "n_null": len(null_t),
            "prose_mean": mean(prose_t), "prose_sd": stdev(prose_t),
            "n_prose": len(prose_t)}
    spread = max(nums["null_sd"] or 0, nums["prose_sd"] or 0)
    if nums["null_mean"] > FLOOR_MAX_TOTAL:
        return gate("FLOOR", "FAIL",
                    f"null controls score {nums['null_mean']:.2f}/10, above the "
                    f"floor bound of {FLOOR_MAX_TOTAL}. The rubric is crediting "
                    f"content-free files; fix it before collecting anything else.",
                    nums)
    if nums["prose_mean"] - nums["null_mean"] <= spread:
        return gate("FLOOR", "FAIL",
                    f"prose exceeds null by {nums['prose_mean']-nums['null_mean']:.2f}, "
                    f"which is not more than the run-to-run spread ({spread:.2f}). "
                    f"The instrument does not separate the strata it was built to "
                    f"separate.", nums)
    return gate("FLOOR", "PASS",
                f"null {nums['null_mean']:.2f}+-{nums['null_sd']:.2f}, "
                f"prose {nums['prose_mean']:.2f}+-{nums['prose_sd']:.2f}", nums)


def check_agreement(rows: list[dict]) -> dict:
    families = {r["grader_family"] for r in rows}
    reader_families = {r["reader_family"] for r in rows}
    if len(families) < 2:
        return gate("AGREEMENT", "NOT RUN",
                    f"only one grader family present ({families or 'none'}); the "
                    f"brief requires reader and grader from >= 2 families")
    units: dict[str, list[int]] = {}
    for key, rs in by(rows, "specimen", "probe", "run").items():
        per_family = {}
        for r in rs:
            per_family.setdefault(r["grader_family"], []).append(r["score"])
        if len(per_family) >= 2:
            units["|".join(map(str, key))] = [vs[0] for vs in per_family.values()]
    if not units:
        return gate("AGREEMENT", "NOT RUN", "no trial was graded by two families")
    alpha = krippendorff_alpha(units, level="ordinal")
    nums = {"alpha_ordinal": alpha, "percent_agreement": percent_agreement(units),
            "n_units": len(units), "grader_families": sorted(families),
            "reader_families": sorted(reader_families)}
    if alpha != alpha:  # nan
        return gate("AGREEMENT", "FAIL", "alpha undefined (no score variance)", nums)
    status = "PASS" if alpha >= ALPHA_MIN else "FAIL"
    return gate("AGREEMENT", status,
                f"Krippendorff alpha (ordinal) = {alpha:.3f} across "
                f"{sorted(families)}; threshold {ALPHA_MIN}", nums)


def check_human(rows: list[dict], human_path: Path | None) -> dict:
    if human_path is None or not human_path.exists():
        return gate("HUMAN", "NOT RUN",
                    "no human scores file. The brief requires a human to score "
                    ">= 8 specimens on the same rubric; without it the share of "
                    "the signal that is instrument artifact is unbounded.")
    human = json.loads(human_path.read_text())
    entries = human.get("scores", [])
    specimens = {e["specimen"] for e in entries}
    if len(specimens) < 8:
        return gate("HUMAN", "FAIL",
                    f"human scored {len(specimens)} specimens, brief requires >= 8")
    units: dict[str, list[int]] = {}
    for e in entries:
        key = f"{e['specimen']}|{e['probe']}"
        model_scores = [r["score"] for r in rows
                        if r["specimen"] == e["specimen"] and r["probe"] == e["probe"]]
        if model_scores:
            units[key] = [e["score"], round(mean(model_scores))]
    alpha = krippendorff_alpha(units, level="ordinal")
    nums = {"alpha_human_model": alpha, "n_specimens": len(specimens),
            "n_units": len(units)}
    return gate("HUMAN", "PASS" if alpha >= ALPHA_MIN else "FAIL",
                f"human/model alpha = {alpha:.3f} over {len(units)} probe-units", nums)


def check_continue(rows: list[dict]) -> dict:
    cont = [r for r in rows if r["probe"] == "CONTINUE"]
    if not cont:
        return gate("CONTINUE", "NOT RUN", "no CONTINUE trials scored")
    winners = {r["specimen"] for r in cont if r["score"] == 2}
    dist = {s: sum(1 for r in cont if r["score"] == s) for s in (0, 1, 2)}
    nums = {"winners": sorted(winners), "n_winners": len(winners),
            "score_distribution": dist, "n_trials": len(cont)}
    if len(winners) < CONTINUE_MIN_WINNERS:
        return gate("CONTINUE", "FAIL",
                    f"only {len(winners)} specimens ever scored 2 on CONTINUE "
                    f"(need >= {CONTINUE_MIN_WINNERS}). The revised probe is "
                    f"still capping the scale; do not report totals that include "
                    f"it.", nums)
    return gate("CONTINUE", "PASS",
                f"{len(winners)} specimens reached 2; distribution {dist}", nums)


def check_length(rows: list[dict]) -> dict:
    totals = totals_per_run(rows)
    if len(totals) < 3:
        return gate("LENGTH", "NOT RUN", "fewer than 3 complete runs")
    chars = {r["specimen"]: r["artifact_chars"] for r in rows}
    xs = [chars[k[0]] for k in totals]
    ys = list(totals.values())
    rho = spearman(xs, ys)
    nums = {"spearman_rho": rho, "n": len(xs)}
    if rho != rho:
        return gate("LENGTH", "NOT RUN", "correlation undefined", nums)
    if abs(rho) >= LENGTH_RHO_MAX:
        return gate("LENGTH", "FAIL",
                    f"artifact length predicts total score (rho={rho:.3f}). Any "
                    f"stratum difference must be reported length-controlled, or "
                    f"not at all.", nums)
    return gate("LENGTH", "PASS", f"length/score rho = {rho:.3f}", nums)


def validate(scores_path: Path, human_path: Path | None) -> dict:
    rows = [r for r in load_scores(scores_path) if not r["dry_run"]]
    gates = [check_floor(rows), check_agreement(rows), check_human(rows, human_path),
             check_continue(rows), check_length(rows)]
    blocking = [g for g in gates if g["status"] != "PASS"]
    return {
        "n_scored_trials": len(rows),
        "gates": gates,
        "verdict": "VALIDATED" if not blocking else "NOT VALIDATED",
        "blocking": [g["gate"] for g in blocking],
        "note": ("Headline results may not be reported while any gate is not "
                 "PASS. NOT RUN is as blocking as FAIL."),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scores", default="results/main/scores.csv")
    p.add_argument("--human", default="results/human_scores.json")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    scores = Path(args.scores)
    if not scores.exists():
        print(f"no scores at {scores}: nothing has been measured yet.\n"
              f"All five gates are NOT RUN, and NOT RUN is blocking.",
              file=sys.stderr)
        return 3
    result = validate(scores, Path(args.human) if args.human else None)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"instrument validation over {result['n_scored_trials']} trials\n")
        for g in result["gates"]:
            print(f"  [{g['status']:<7}] {g['gate']:<10} {g['detail']}")
        print(f"\nverdict: {result['verdict']}")
        if result["blocking"]:
            print(f"blocking: {', '.join(result['blocking'])}")
    return 0 if result["verdict"] == "VALIDATED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
