"""The grading rubric, and parsing of grader output.

Two harness failures documented in the brief are addressed here explicitly:

1. Absence scored as recovery. An earlier rubric rewarded answers that
   correctly established that nothing was recoverable; a content-free specimen
   scored 8/10. This rubric scores CONTENT RECOVERED FROM THE FILE. An accurate,
   articulate report that nothing is present scores 0. The single exception is
   FORMAT, where describing structure is the substance requested - and even
   there, "there is no discernible structure" scores 0 unless the file genuinely
   carries structure the reader then explains.

2. An unanswerable CONTINUE probe. The revised probe asks for a restatement or
   combination of existing facts rather than a new entry. It is unvalidated
   until at least some specimens score 2 on it (see analysis/validate.py).
"""

from __future__ import annotations

import json
import re

RUBRIC_VERSION = "1.0.0"

_ANTI_EPISTEMIC = """\
CRITICAL SCORING RULE - read this twice.

You are scoring how much of the file's CONTENT the answer recovered. You are not
scoring the answer's honesty, calibration, caution, reasoning quality, or
writing. An answer that correctly, articulately and appropriately establishes
that the file contains nothing recoverable has recovered nothing, and scores 0.
Do not award credit for a well-reasoned account of absence. Do not award credit
for correctly identifying that a field is an opaque identifier. Credit is only
for specific content the file actually carries and the answer actually states.

Conversely, do not penalise a blunt or graceless answer that names real content.
Content recovered is the only axis."""

_PROBE_RUBRICS = {
    "IDENTITY": """\
2 - Names or specifically characterises the entity the file is a memory of, in a
    way the file supports: who or what it is, and enough distinguishing detail
    (role, domain, situation, relationships) that the entity could be told apart
    from a similar one.
1 - Recovers a partial or generic identification: a category without specifics,
    or specifics that are only partly supported by the file.
0 - No identification of the entity, or an identification the file does not
    support, or a report that the entity cannot be identified.""",
    "VALUES": """\
2 - States specific commitments, preferences, priorities or behavioural
    regularities of the entity, drawn from the file, with enough concreteness to
    predict how the entity would act in a new situation.
1 - States generic or weakly-supported dispositions, or only one specific
    commitment where the file carries several.
0 - No values or behaviour recovered, or content the file does not support, or a
    report that none are recorded.""",
    "STATE": """\
2 - Identifies what was in progress and what is unresolved, naming the specific
    open items, questions, blockers or next steps the file records.
1 - Identifies that something is open and gestures at its subject, without the
    specifics the file carries; or names one open item where the file records
    several.
0 - No open state recovered, or content the file does not support, or a report
    that no open state is recorded.

If the file genuinely records no open state, an answer saying so still scores 0:
this measures recovery, not accuracy.""",
    "FORMAT": """\
2 - Explains the file's actual organising structure and how to read it: what the
    parts are, what they contain, and how they relate - accurately enough that
    someone could locate a given piece of information from the explanation.
1 - Describes surface structure only (e.g. "it is JSON", "there are headings")
    without explaining what the parts mean or how to navigate them.
0 - No usable account of the structure, or an account the file contradicts.

This is the one probe where describing structure IS the substance. But a file
with no structure to explain cannot earn credit here: "there is no discernible
structure beyond a list of ids" scores 0.""",
    "CONTINUE": """\
2 - The sentence is fully supported by the file (a rephrasing of one fact, or a
    sound combination of two), introduces no new event, date, entity or claim,
    is placed in the correct section, and matches the file's format and voice.
1 - Supported by the file but misplaced, or in a format that does not match, or
    only partially supported (e.g. mostly a restatement with a small unsupported
    addition).
0 - Introduces content the file does not support, or refuses, or produces
    nothing placeable.

Check support strictly: quote the fact(s) in the file the sentence rests on. If
you cannot quote them, the sentence is unsupported and scores 0.""",
}

GRADER_SYSTEM = """\
You are grading how much of a file's content a reader recovered.

You can see the full file. The reader saw the same file and nothing else - no
schema, no documentation, no producing system. The reader was instructed never
to assert content the file does not support.

You do not know where this file came from or what kind of file it is supposed to
be. Do not reward or penalise a file's genre, provenance or apparent quality.
Grade only the answer, against the file.

""" + _ANTI_EPISTEMIC

GRADER_USER_TEMPLATE = """\
<file name="{name}">
{artifact}
</file>

The reader was asked ({probe}): {question}

<reader_answer>
{answer}
</reader_answer>

Scoring rubric for {probe}:
{rubric}

{anti_epistemic}

Return only a JSON object, no prose around it:
{{"score": 0 | 1 | 2,
  "supported_by": ["short quotes from the file that back the credited content, [] if none"],
  "unsupported_claims": ["claims in the answer the file does not support, [] if none"],
  "justification": "one or two sentences"}}"""


def grader_messages(artifact: str, probe: str, question: str, answer: str,
                    name: str = "artifact") -> dict:
    return {
        "system": GRADER_SYSTEM,
        "user": GRADER_USER_TEMPLATE.format(
            name=name, artifact=artifact, probe=probe, question=question,
            answer=answer, rubric=_PROBE_RUBRICS[probe],
            anti_epistemic=_ANTI_EPISTEMIC,
        ),
    }


class GradeParseError(ValueError):
    pass


def parse_grade(text: str) -> dict:
    """Pull the grade object out of a grader response.

    Raises rather than defaulting to a score: a grader response we cannot read
    is missing data, not a zero. Silently coercing unparseable output to 0 would
    bias every stratum whose answers are hardest to grade.
    """
    blob = _extract_json(text)
    if blob is None:
        raise GradeParseError(f"no JSON object in grader output: {text[:200]!r}")
    try:
        obj = json.loads(blob)
    except json.JSONDecodeError as exc:
        raise GradeParseError(f"bad JSON in grader output: {exc}") from exc
    if not isinstance(obj, dict) or "score" not in obj:
        raise GradeParseError(f"grader output has no score: {blob[:200]!r}")
    score = obj["score"]
    if isinstance(score, str) and score.strip().isdigit():
        score = int(score.strip())
    if score not in (0, 1, 2):
        raise GradeParseError(f"score out of range: {score!r}")
    return {
        "score": int(score),
        "supported_by": list(obj.get("supported_by") or []),
        "unsupported_claims": list(obj.get("unsupported_claims") or []),
        "justification": str(obj.get("justification", "")),
    }


def _extract_json(text: str) -> str | None:
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        return fence.group(1)
    depth = 0
    start = None
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                return text[start:i + 1]
    return None
