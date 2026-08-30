"""Run the instrument over a corpus and log every raw response.

Usage:
    python -m harness.runner --reader anthropic:MODEL --grader openai:MODEL \
        --runs 5 --out results/main

    python -m harness.runner --dry-run          # mock clients, plumbing only

Design commitments:

- Every reader and grader response is written to raw.jsonl in full, including
  ones that fail to parse. A study whose intermediate outputs cannot be re-graded
  later is not reproducible.
- Runs are resumable and idempotent on (specimen, probe, run, reader, grader).
- Reader and grader must come from different families unless explicitly
  overridden, so the 5.0 independence check cannot lapse by accident.
- Grader calls are blind to stratum: the grader sees the artifact and the answer
  and is told nothing about where the artifact came from.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from .ablate import VARIANTS, ablate
from .corpus import load_corpus
from .models import ModelCallError, build_client
from .prompts import INSTRUMENT_VERSION, PROBE_ORDER, PROBES, reader_messages
from .rubric import RUBRIC_VERSION, GradeParseError, grader_messages, parse_grade

ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key(rec: dict) -> tuple:
    return (rec["specimen"], rec["probe"], rec["run"], rec["reader_model"],
            rec["grader_model"])


def _load_done(path: Path) -> set[tuple]:
    done = set()
    if not path.exists():
        return done
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("kind") == "trial" and rec.get("score") is not None:
            done.add(_key(rec))
    return done


def build_units(corpus_root: Path, include_ablations: bool) -> list[dict]:
    """One unit is one artifact text to be probed: a specimen or an ablated
    variant of one."""
    units = []
    for spec in load_corpus(corpus_root):
        units.append({"id": spec.id, "stratum": spec.stratum, "variant": "base",
                      "artifact": spec.artifact, "source_id": spec.id})
        if include_ablations and spec.stratum == "prose":
            for variant in VARIANTS:
                units.append({"id": f"{spec.id}{variant}", "stratum": "prose-ablation",
                              "variant": variant, "artifact": ablate(spec, variant),
                              "source_id": spec.id})
    return units


def run(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "raw.jsonl"
    done = _load_done(raw_path) if args.resume else set()

    reader = build_client(args.reader, args.temperature, role="reader")
    graders = [build_client(g, args.grader_temperature, role="grader")
               for g in args.grader]

    same_family = [g for g in graders if g.family == reader.family]
    if same_family and not args.allow_same_family:
        print(f"refusing to run: reader family {reader.family!r} also used as a "
              f"grader. The instrument-validation step in the brief requires "
              f"reader and grader from different families. Pass "
              f"--allow-same-family only to measure that confound deliberately.",
              file=sys.stderr)
        return 2
    if args.dry_run:
        print("DRY RUN: mock clients. Output is plumbing evidence, not data.")

    units = build_units(Path(args.corpus), include_ablations=not args.no_ablations)
    probes = args.probes or PROBE_ORDER
    total = len(units) * len(probes) * args.runs * len(graders)
    print(f"{len(units)} units x {len(probes)} probes x {args.runs} runs x "
          f"{len(graders)} graders = {total} trials")

    manifest = {
        "kind": "manifest", "started": _now(),
        "instrument_version": INSTRUMENT_VERSION, "rubric_version": RUBRIC_VERSION,
        "reader": reader.descriptor(),
        "graders": [g.descriptor() for g in graders],
        "runs": args.runs, "probes": probes, "dry_run": args.dry_run,
        "units": [{"id": u["id"], "stratum": u["stratum"], "variant": u["variant"],
                   "chars": len(u["artifact"])} for u in units],
    }
    with raw_path.open("a") as fh:
        fh.write(json.dumps(manifest) + "\n")

    n_done = n_err = 0
    with raw_path.open("a") as fh:
        for unit in units:
            for probe in probes:
                for run_i in range(args.runs):
                    seed = args.seed + run_i
                    msgs = reader_messages(unit["artifact"], probe, name=unit["id"])
                    try:
                        r = reader.complete(msgs["system"], msgs["user"], seed=seed)
                    except ModelCallError as exc:
                        n_err += 1
                        fh.write(json.dumps({
                            "kind": "error", "stage": "reader", "ts": _now(),
                            "specimen": unit["id"], "probe": probe, "run": run_i,
                            "error": str(exc)}) + "\n")
                        fh.flush()
                        continue
                    fh.write(json.dumps({
                        "kind": "reader_response", "ts": _now(),
                        "specimen": unit["id"], "source_id": unit["source_id"],
                        "stratum": unit["stratum"], "variant": unit["variant"],
                        "probe": probe, "run": run_i, "seed": seed,
                        "reader_model": reader.model, "reader_family": reader.family,
                        "text": r.text, "latency_s": r.latency_s, "usage": r.usage,
                        "dry_run": args.dry_run}) + "\n")
                    fh.flush()

                    for grader in graders:
                        rec_key = (unit["id"], probe, run_i, reader.model, grader.model)
                        if rec_key in done:
                            continue
                        gmsgs = grader_messages(unit["artifact"], probe,
                                                PROBES[probe], r.text,
                                                name=unit["id"])
                        try:
                            g = grader.complete(gmsgs["system"], gmsgs["user"],
                                                seed=seed)
                            grade = parse_grade(g.text)
                            err = None
                        except (ModelCallError, GradeParseError) as exc:
                            n_err += 1
                            grade, err = None, str(exc)
                            g = None
                        rec = {
                            "kind": "trial", "ts": _now(),
                            "specimen": unit["id"], "source_id": unit["source_id"],
                            "stratum": unit["stratum"], "variant": unit["variant"],
                            "probe": probe, "run": run_i, "seed": seed,
                            "reader_model": reader.model,
                            "reader_family": reader.family,
                            "grader_model": grader.model,
                            "grader_family": grader.family,
                            "reader_text": r.text,
                            "grader_text": g.text if g else None,
                            "score": grade["score"] if grade else None,
                            "supported_by": grade["supported_by"] if grade else None,
                            "unsupported_claims": (grade["unsupported_claims"]
                                                   if grade else None),
                            "justification": grade["justification"] if grade else None,
                            "error": err,
                            "artifact_chars": len(unit["artifact"]),
                            "dry_run": args.dry_run,
                        }
                        fh.write(json.dumps(rec) + "\n")
                        fh.flush()
                        n_done += 1
                        if n_done % 25 == 0:
                            print(f"  {n_done}/{total} trials ({n_err} errors)")

    written = write_scores_csv(raw_path, out_dir / "scores.csv")
    print(f"done: {n_done} trials, {n_err} errors, {written} rows -> "
          f"{out_dir / 'scores.csv'}")
    return 0


FIELDS = ["specimen", "source_id", "stratum", "variant", "probe", "run",
          "reader_model", "reader_family", "grader_model", "grader_family",
          "score", "artifact_chars", "dry_run"]


def write_scores_csv(raw_path: Path, csv_path: Path) -> int:
    rows = []
    for line in raw_path.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("kind") != "trial" or rec.get("score") is None:
            continue
        rows.append({k: rec.get(k) for k in FIELDS})
    with csv_path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--corpus", default=str(ROOT / "specimens"))
    p.add_argument("--out", default=str(ROOT / "results" / "main"))
    p.add_argument("--reader", default="anthropic:claude-sonnet-4-5-20250929")
    p.add_argument("--grader", action="append", default=None,
                   help="repeatable; provider:model")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--seed", type=int, default=1000)
    p.add_argument("--temperature", type=float, default=None,
                   help="omit for provider default, as the brief specifies")
    p.add_argument("--grader-temperature", type=float, default=0.0)
    p.add_argument("--probes", nargs="*", default=None, choices=PROBE_ORDER)
    p.add_argument("--no-ablations", action="store_true")
    p.add_argument("--allow-same-family", action="store_true")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true",
                   help="mock reader and grader; writes to results/dryrun")
    args = p.parse_args(argv)
    if args.grader is None:
        args.grader = ["openai:gpt-4o-2024-11-20"]
    if args.dry_run:
        args.reader = "mock:mock-reader"
        args.grader = ["mock:mock-grader"]
        args.allow_same_family = True
        if args.out == str(ROOT / "results" / "main"):
            args.out = str(ROOT / "results" / "dryrun")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
