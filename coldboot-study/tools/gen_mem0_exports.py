"""Generate framework-native specimens from mem0, which requires live LLM
credentials.

This exists unrun. mem0's artifact CONTENT is produced by an LLM extraction pass
over a conversation, so unlike a LangGraph checkpoint it cannot be produced
offline without the result being a hand-written imitation wearing mem0's schema -
which the brief explicitly rules out. Stubbing the extraction with a local
fake-OpenAI server was considered and rejected for the same reason.

Run it, with a real key, to close the framework-stratum gap:

    pip install mem0ai
    OPENAI_API_KEY=... python tools/gen_mem0_exports.py

The synthetic conversations are the same scenarios the LangGraph generator uses,
so the two systems can be compared on matched content rather than on whatever
each generator happened to be fed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.gen_langgraph_exports import SCENARIOS

OUT = ROOT / "specimens" / "framework"


def main() -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set. mem0 runs its extraction through an "
              "LLM, so there is no offline path to a genuine mem0 export.\n"
              "The framework stratum stays short until this runs.",
              file=sys.stderr)
        return 2
    try:
        from mem0 import Memory
    except ImportError:
        print("pip install mem0ai", file=sys.stderr)
        return 2

    OUT.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        memory = Memory()
        user_id = scenario["thread"]
        for role, content in scenario["turns"]:
            memory.add(messages=[{"role": role, "content": content}],
                       user_id=user_id)
        export = memory.get_all(user_id=user_id)
        path = OUT / f"fw-mem0-{scenario['id'].split('-')[-1]}.json"
        path.write_text(json.dumps(export, indent=2, default=str) + "\n")
        print(f"wrote {path}")

    print("\nnow rerun: python tools/make_provenance.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
