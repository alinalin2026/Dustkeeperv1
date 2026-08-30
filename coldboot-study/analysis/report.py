"""Headline tables: the 5.1 stratum comparison and the 5.2 ablation deltas.

This refuses to print by default unless instrument validation passes. That is
deliberate: the failure mode the brief warns about is a broken instrument
producing a positive result, and the cheapest guard against it is making the
positive result physically hard to obtain.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis.stats import (by, diff_ci, load_scores, mean, stdev, summarise,
                            totals_per_run)
from analysis.validate import validate
from harness.ablate import VARIANTS
from harness.prompts import PROBE_ORDER


def stratum_table(rows: list[dict]) -> dict:
    out = {}
    strata = sorted({r["stratum"] for r in rows})
    for stratum in strata:
        sub = [r for r in rows if r["stratum"] == stratum]
        per_probe = {}
        for probe in PROBE_ORDER:
            xs = [r["score"] for r in sub if r["probe"] == probe]
            per_probe[probe] = summarise([float(x) for x in xs])
        totals = totals_per_run(sub)
        out[stratum] = {"per_probe": per_probe,
                        "total": summarise(list(totals.values()))}
    return out


def ablation_table(rows: list[dict]) -> dict:
    """Per-probe delta (variant minus its own base specimen) with a bootstrap CI.

    Each variant is compared against the specimen it was derived from, not
    against the prose stratum mean, so specimen-to-specimen variation does not
    leak into the ablation effect.
    """
    base = {}
    for key, rs in by([r for r in rows if r["variant"] == "base"],
                      "specimen", "probe").items():
        base[key] = [float(r["score"]) for r in rs]

    out = {}
    for variant in VARIANTS:
        per_probe = {}
        for probe in PROBE_ORDER:
            paired_v, paired_b = [], []
            for key, rs in by([r for r in rows if r["variant"] == variant
                               and r["probe"] == probe], "source_id").items():
                b = base.get((key[0], probe))
                if not b:
                    continue
                paired_v.extend(float(r["score"]) for r in rs)
                paired_b.extend(b)
            per_probe[probe] = diff_ci(paired_v, paired_b) if paired_v else None
        totals_v = totals_per_run([r for r in rows if r["variant"] == variant])
        totals_b = totals_per_run([r for r in rows if r["variant"] == "base"
                                   and r["stratum"] == "prose"])
        per_probe["TOTAL"] = (diff_ci(list(totals_v.values()), list(totals_b.values()))
                              if totals_v and totals_b else None)
        out[variant] = per_probe
    return out


def _fmt(s: dict) -> str:
    return f"{s['mean']:.2f} +- {s['sd']:.2f} (n={s['n']})"


def render(rows: list[dict]) -> str:
    lines = ["## 5.1 Main comparison (H1)", ""]
    table = stratum_table(rows)
    head = "| stratum | " + " | ".join(PROBE_ORDER) + " | TOTAL /10 |"
    lines += [head, "|" + "---|" * (len(PROBE_ORDER) + 2)]
    for stratum, data in table.items():
        cells = [_fmt(data["per_probe"][p]) for p in PROBE_ORDER]
        lines.append(f"| {stratum} | " + " | ".join(cells) + " | "
                     + _fmt(data["total"]) + " |")
    lines += ["", "Any difference smaller than the run-to-run spread in the same "
                  "row is not a difference.", "", "## 5.2 Ablation (H2)", ""]
    abl = ablation_table(rows)
    lines += ["| variant | " + " | ".join(PROBE_ORDER + ["TOTAL"]) + " |",
              "|" + "---|" * (len(PROBE_ORDER) + 2)]
    for variant, per_probe in abl.items():
        cells = []
        for probe in PROBE_ORDER + ["TOTAL"]:
            d = per_probe.get(probe)
            cells.append("no data" if not d else
                         f"{d['delta']:+.2f} [{d['lo']:+.2f}, {d['hi']:+.2f}]")
        lines.append(f"| {variant} | " + " | ".join(cells) + " |")
    lines += ["", "Deltas are variant minus base, paired by specimen; brackets are "
                  "95% bootstrap intervals. An interval spanning zero is not an "
                  "effect."]
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scores", default="results/main/scores.csv")
    p.add_argument("--human", default="results/human_scores.json")
    p.add_argument("--json", action="store_true")
    p.add_argument("--force-unvalidated", action="store_true",
                   help="print tables even though validation did not pass; every "
                        "table is stamped as unvalidated")
    args = p.parse_args(argv)

    scores = Path(args.scores)
    if not scores.exists():
        print(f"no scores at {scores}", file=sys.stderr)
        return 3
    rows = [r for r in load_scores(scores) if not r["dry_run"]]
    if not rows:
        print("no non-dry-run trials in scores.csv: nothing has been measured.",
              file=sys.stderr)
        return 3

    v = validate(scores, Path(args.human) if args.human else None)
    if v["verdict"] != "VALIDATED" and not args.force_unvalidated:
        print("instrument is NOT VALIDATED; refusing to print headline results.",
              file=sys.stderr)
        print(f"blocking gates: {', '.join(v['blocking'])}", file=sys.stderr)
        print("rerun with --force-unvalidated only to inspect, never to report.",
              file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps({"validation": v, "strata": stratum_table(rows),
                          "ablations": ablation_table(rows)}, indent=2))
        return 0
    if v["verdict"] != "VALIDATED":
        print("!! UNVALIDATED INSTRUMENT - these numbers are not results !!\n")
    print(render(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
