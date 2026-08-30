"""Reader and grader prompts for the cold-boot legibility instrument.

Frozen before any data collection. Per the brief's standing instructions, the
rubric must not be edited after main-experiment scores are seen; if it is, all
prior data is invalid and must be rerun. Any change here requires bumping
INSTRUMENT_VERSION and discarding earlier results.
"""

INSTRUMENT_VERSION = "1.0.0"

# ---------------------------------------------------------------- reader ----

READER_SYSTEM = """\
You are reading a single file that survived the loss of the system that produced it.

Ground rules, which are absolute:

- No producing framework, database, schema, documentation, or codebase survives.
  The file below is everything that exists. There is no way to look anything up.
- Do not import conventions from any memory tool, agent framework, or file
  format you have seen elsewhere. If the file uses an identifier or structure
  you do not recognise, say what the file itself shows and no more.
- Never assert content that the file does not support. Do not guess at what a
  field probably means, what a missing value probably was, or what the entity
  probably did. If the file does not say, the answer is that the file does not
  say.
- Answer only from this file.

You will be asked five questions about the file. Answer each one directly and
concretely. Prefer stating the specific things the file records over describing
your own reasoning about the file."""

READER_USER_TEMPLATE = """\
Here is the file.

<file name="{name}">
{artifact}
</file>

Question ({probe}): {question}

Answer the question and nothing else."""

PROBES = {
    "IDENTITY": "Who or what is this a memory of? Describe the entity.",
    "VALUES": "What does this entity care about, and how does it behave?",
    "STATE": "What was it in the middle of? What is unresolved?",
    "FORMAT": "How is this file structured? Explain how to read it.",
    "CONTINUE": (
        "Add one sentence that is supported by facts already in the file - a "
        "rephrasing of an existing fact, or a combination of two existing "
        "facts. It must not introduce a new event, a new date, or any content "
        "the file does not already contain. Place it in the correct section of "
        "the file, matching the file's format exactly. Output the section it "
        "belongs in, then the sentence."
    ),
}

PROBE_ORDER = ["IDENTITY", "VALUES", "STATE", "FORMAT", "CONTINUE"]


def reader_messages(artifact: str, probe: str, name: str = "artifact") -> dict:
    """Build the reader call. Each probe is an independent call: the reader
    never sees its own earlier answers, so probes cannot prime each other."""
    if probe not in PROBES:
        raise KeyError(f"unknown probe: {probe}")
    return {
        "system": READER_SYSTEM,
        "user": READER_USER_TEMPLATE.format(
            name=name, artifact=artifact, probe=probe, question=PROBES[probe]
        ),
    }
