"""Build specimens/provenance.json from what is actually on disk.

Provenance is recorded truthfully, including the parts that weaken the study.
Every prose and adversarial specimen here has the same author, written in one
sitting, which is precisely the confound the brief warns about: a corpus written
by one author measures that author. It is recorded rather than glossed.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPECIMENS = ROOT / "specimens"
TODAY = date.today().isoformat()

LLM_AUTHOR = {
    "author": "llm-assistant-A",
    "author_kind": "llm",
    "author_note": (
        "One assistant, one session, one sitting. The specific model identifier "
        "is not recorded in-repo. What matters for the study is that every "
        "specimen in these two strata shares a single author: this is a "
        "single-generator corpus and any stratum effect it shows is confounded "
        "with that generator."
    ),
}

RECORDS = []


def add(id_, stratum, path, author, method, **extra):
    rec = {"id": id_, "stratum": stratum, "path": str(path.relative_to(ROOT)),
           "author": author, "authoring_method": method, "created": TODAY}
    rec.update(extra)
    RECORDS.append(rec)


def main() -> None:
    for path in sorted((SPECIMENS / "null").glob("*")):
        add(path.stem, "null", path,
            author="tools/gen_null_controls.py",
            author_kind="script",
            method=("Generated mechanically from a seeded RNG (seed 20260830). No "
                    "model and no human judgement in the content: these are "
                    "supposed to be the floor of the scale, so nothing that could "
                    "carry meaning was authored into them."))

    for path in sorted((SPECIMENS / "framework").glob("*.json")):
        add(path.stem, "framework", path,
            author="langgraph 1.2.11 InMemorySaver",
            author_kind="framework",
            method=("A real LangGraph graph was compiled with InMemorySaver and "
                    "invoked turn by turn; the artifact is the checkpointer's own "
                    "dump, not a hand-written imitation. Graph nodes are "
                    "deterministic rather than model-backed, which does not affect "
                    "the serialisation under test: a checkpoint records whatever "
                    "state the application wrote. The conversation content the "
                    "graph was fed was written by llm-assistant-A."),
            generator="tools/gen_langgraph_exports.py",
            framework="langgraph",
            framework_version="1.2.11")

    for path in sorted((SPECIMENS / "prose").glob("*.spec.md")):
        add(path.stem.replace(".spec", ""), "prose", path,
            method=("Written directly to the standard in section 3 of the brief "
                    "from a one-line domain brief per specimen, varying domain, "
                    "register and length. Annotated in the source with header, "
                    "open-state and redundancy spans, a subject table and a "
                    "key-value rendering, so the section 5.2 ablations are "
                    "mechanical."),
            **LLM_AUTHOR)

    for path in sorted((SPECIMENS / "adversarial").glob("*")):
        hollow = "hollow" in path.stem or "empty" in path.stem
        add(path.stem, "adversarial", path,
            method=("Written to score high on surface while carrying almost no "
                    "recoverable specifics: confident, well structured, fully "
                    "sectioned, semantically thin."
                    if hollow else
                    "Written to carry genuine, specific content in a deliberately "
                    "alien format, to separate substance from surface familiarity."),
            adversarial_kind="confident-hollow" if hollow else "informative-alien",
            **LLM_AUTHOR)

    out = {
        "corpus_version": "1.0.0",
        "built": TODAY,
        "known_gaps": [
            "The framework stratum contains one system (LangGraph), not the three "
            "the brief requires, and five specimens, not ten. Real exports from "
            "mem0 and Letta were not collected because both require live LLM "
            "credentials to run their extraction pipelines, and this environment "
            "has none. Hand-written imitations were deliberately not substituted.",
            "Every prose and adversarial specimen shares one author. The brief "
            "asks for varied generators and human-written specimens where "
            "possible; neither was available.",
            "Framework specimens are an order of magnitude longer than prose "
            "specimens. This is a real property of checkpoint dumps, not an "
            "artefact of authoring, but it makes length a live confound that the "
            "LENGTH gate in analysis/validate.py exists to catch.",
        ],
        "specimens": RECORDS,
    }
    (SPECIMENS / "provenance.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {SPECIMENS / 'provenance.json'} with {len(RECORDS)} records")


if __name__ == "__main__":
    main()
