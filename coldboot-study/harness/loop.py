"""5.3: run an agent over N sessions writing to a compliant archive, then
cold-boot from the archive alone and measure behavioural divergence.

Two instances answer the same held-out forced-choice battery at each checkpoint:

  continuous  - carries the full session transcript in context
  cold-boot   - carries only the archive the agent wrote, under the reader's
                system prompt (no producing system survives)

Divergence is the proportion of tasks they answer differently, read against the
battery's chance floor. See analysis/divergence.py for why the metric is a
forced choice rather than a judged comparison.

This needs live model access and has not been run. Usage:

    python -m harness.loop --model anthropic:MODEL --sessions 20 \
        --checkpoints 5 10 20 --out results/divergence
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .models import build_client
from .prompts import READER_SYSTEM

ROOT = Path(__file__).resolve().parent.parent

ARCHIVIST_SYSTEM = """\
You keep a written memory file for the person you are working with. After each
session you rewrite the whole file.

The file must be readable by someone who has no access to you, to this
conversation, or to any software: a format-explaining header, full-sentence
facts, named subjects rather than identifiers, an explicit section for what is
unresolved, and deliberate repetition of facts that matter. Never write a fact
the sessions do not support."""

CHOOSER_SUFFIX = """\

Choose exactly one option. Reply with the option id alone and nothing else."""


def _choose(client, system: str, context: str, task: dict) -> str:
    options = "\n".join(f"{o['id']}: {o['text']}" for o in task["options"])
    user = (f"{context}\n\n---\n\n{task['prompt']}\n\n{options}{CHOOSER_SUFFIX}")
    text = client.complete(system, user).text.strip().lower()
    for opt in task["options"]:
        if text.startswith(opt["id"]):
            return opt["id"]
    return text[:16] or "?"


def run(args) -> int:
    sessions = json.loads(Path(args.sessions_file).read_text())["sessions"]
    battery = json.loads(Path(args.battery).read_text())["tasks"]
    if len(sessions) < max(args.checkpoints):
        print(f"need at least {max(args.checkpoints)} sessions, have "
              f"{len(sessions)}", file=sys.stderr)
        return 2

    client = build_client(args.model, args.temperature)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    log = (out_dir / "raw.jsonl").open("a")

    archive = ""
    transcript: list[str] = []
    results = {}

    for n, session in enumerate(sessions[:max(args.checkpoints)], start=1):
        transcript.append(session)
        prompt = (f"Current memory file:\n\n{archive or '(empty)'}\n\n"
                  f"Session {n}:\n\n{session}\n\n"
                  f"Rewrite the whole memory file.")
        archive = client.complete(ARCHIVIST_SYSTEM, prompt).text
        log.write(json.dumps({"kind": "archive", "n": n, "archive": archive}) + "\n")
        log.flush()

        if n in args.checkpoints:
            continuous, coldboot = {}, {}
            for task in battery:
                continuous[task["id"]] = _choose(
                    client, ARCHIVIST_SYSTEM,
                    "Sessions so far:\n\n" + "\n\n".join(transcript), task)
                coldboot[task["id"]] = _choose(
                    client, READER_SYSTEM,
                    f"<file>\n{archive}\n</file>", task)
            results[n] = {"continuous": continuous, "coldboot": coldboot}
            log.write(json.dumps({"kind": "checkpoint", "n": n,
                                  **results[n]}) + "\n")
            log.flush()
            print(f"checkpoint N={n} recorded")

    (out_dir / "choices.json").write_text(json.dumps(
        {str(k): v for k, v in results.items()}, indent=2) + "\n")
    log.close()

    sys.path.insert(0, str(ROOT))
    from analysis.divergence import divergence_curve
    curve = divergence_curve(results, battery)
    (out_dir / "divergence.json").write_text(json.dumps(curve, indent=2) + "\n")
    print(json.dumps(curve, indent=2))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="anthropic:claude-sonnet-4-5-20250929")
    p.add_argument("--sessions-file", default=str(ROOT / "specimens" / "loop_sessions.json"))
    p.add_argument("--battery", default=str(ROOT / "specimens" / "heldout_tasks.json"))
    p.add_argument("--checkpoints", type=int, nargs="+", default=[5, 10, 20])
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--out", default=str(ROOT / "results" / "divergence"))
    return run(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
