"""Validate the corpus and print what the ablations actually do to it."""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness.ablate import VARIANTS, AblationError, ablate
from harness.corpus import load_corpus, validate_corpus

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    specimens = load_corpus(ROOT / "specimens")
    print(f"{len(specimens)} specimens loaded\n")
    print(f"{'id':<28} {'stratum':<12} {'chars':>7} {'words':>6}")
    for s in specimens:
        print(f"{s.id:<28} {s.stratum:<12} {s.length_chars:>7} {s.length_words:>6}")

    print("\nablation check (prose stratum):")
    print(f"{'specimen':<14} " + " ".join(f"{v:>12}" for v in VARIANTS))
    for s in specimens:
        if s.stratum != "prose":
            continue
        cells = []
        for v in VARIANTS:
            try:
                out = ablate(s, v)
                delta = len(out) - s.length_chars
                cells.append(f"{delta:>+12}")
            except AblationError as exc:
                cells.append(f"{'ERR':>12}")
                print(f"  !! {s.id} {v}: {exc}")
        print(f"{s.id:<14} " + " ".join(cells))

    problems = validate_corpus(specimens)
    print(f"\n{len(problems)} corpus problems:")
    for p in problems:
        print(f"  - {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
