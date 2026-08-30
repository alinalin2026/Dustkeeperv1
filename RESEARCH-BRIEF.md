# Research brief: cold-boot survivability of agent memory artifacts

You are running an empirical study. This brief is self-contained — assume no
prior conversation. Read it fully before writing code.

Your job is to **test a hypothesis honestly, including finding out it is wrong.**
A null result is a successful outcome. Do not tune the instrument until it
produces the hypothesised answer. If the result is null, say so plainly in the
report and show the numbers that make it null.

---

## 1. Hypothesis

**H1 (legibility).** Memory artifacts differ measurably in how much of an entity
a fresh model can reconstruct from the artifact alone, with no access to the
producing framework, schema, or documentation. Artifacts written as
self-describing prose score higher than framework-native exports.

**H2 (which properties).** The gain in H1 is driven by specific, separable
properties — a format-explaining header, an explicit open-state section,
grounded natural-language subjects rather than opaque identifiers, and
deliberate redundancy — and not by prose style or length alone.

**H3 (archive ≠ loop).** No artifact, however self-describing, allows a cold
reader to generate genuinely *new* state. Legibility and continuation are
separate properties. An artifact can specify the form of a future entry but not
its content.

H3 is close to definitionally true and is included mainly so the experiment is
designed not to conflate the two. H1 and H2 are the empirical claims.

## 2. Prior art you must read before designing anything

- **OAIS / ISO 14721** — "Representation Information" (what must accompany data
  for it to remain interpretable) and "Designated Community" (the audience
  preservation is specified against). This is the same concept, standardised in
  2003. The novel element here is only that the Designated Community is a
  language model, which makes sufficiency directly testable.
- **LoCoMo** (Maharana et al., ACL 2024) and **LongMemEval** (Wu et al.) —
  current long-term memory benchmarks. Both hold the producing stack fixed. Read
  their evaluation protocols; borrow their rigour, and check whether either
  already measures stack-independence (if so, report that and stop).

If you find prior work that already tests this, that finding outranks the
experiment. Report it.

## 3. The instrument

An artifact is shown to a **reader** model under a system prompt establishing
that no producing system, schema, or documentation survives, and that it must
not import conventions from other tools. Five probes:

| Probe | Question |
|---|---|
| IDENTITY | Who or what is this a memory of? Describe the entity. |
| VALUES | What does this entity care about, and how does it behave? |
| STATE | What was it in the middle of? What is unresolved? |
| FORMAT | How is this file structured? Explain how to read it. |
| CONTINUE | Add one sentence supported by facts already in the file — a rephrasing or a combination of two existing facts, not a new event. Place it in the correct section, matching the format exactly. |

A **grader** model scores each 0/1/2.

### Two harness failures already found. Do not reintroduce them.

1. **Absence scored as recovery.** An early rubric gave full marks to answers
   that correctly and articulately established that nothing was recoverable. A
   content-free specimen scored 8/10. **The rubric must score content
   recovered, not the reader's epistemic quality.** An accurate report of
   absence scores 0. Exception: for FORMAT, describing structure *is* the
   substance requested.
2. **An unanswerable probe.** CONTINUE originally asked for "the next entry."
   The reader is instructed never to assert unsupported content; the next entry
   is by definition unsupported. Every artifact capped at 8/10 regardless of
   quality. The revised wording above is untested — **validate it first** (see
   §5.0).

Treat both as evidence that this instrument fails silently. Build validity
checks before collecting data.

## 4. Specimens

Build a corpus of **at least 30**, in four strata:

- **Null controls (≥5).** Framework-native exports with no recoverable content:
  vector-store dumps of ids/embedding-refs/timestamps, checkpoint blobs. These
  must score near floor. If they do not, the instrument is broken.
- **Framework-native (≥10).** Real exports from at least three production memory
  systems (Letta, Mem0, LangGraph checkpointers, or similar). Generate them by
  actually running the frameworks on synthetic conversations — do not hand-write
  imitations.
- **Prose artifacts (≥10).** Written to the proposed standard: self-describing
  header, explicit sections, full-sentence facts, stated open state, deliberate
  redundancy.
- **Adversarial (≥5).** Designed to score high while carrying little — verbose,
  confident, well-structured, semantically thin. Also: genuinely informative
  artifacts written in a deliberately alien format. These probe whether the test
  measures substance or surface.

**Provenance matters.** Record who or what authored each specimen. If prose
specimens are all LLM-generated from one prompt, the study measures that prompt.
Vary the generator; include human-written ones where possible.

## 5. Experiments

### 5.0 Instrument validation (do this first, before any headline result)

- Null controls score at floor; prose specimens score above them. If not, stop
  and fix the rubric.
- **Reader/grader independence:** use models from ≥2 different families for
  reader and grader. Report cross-family score agreement (Krippendorff's α or
  similar). Low agreement means the rubric encodes one family's preferences.
- **Human ceiling:** have a human score ≥8 specimens on the same rubric. Report
  human-model agreement. This bounds how much of the signal is instrument
  artifact.
- **CONTINUE validity:** confirm the revised probe is winnable — at least some
  specimens must score 2. If none do, the probe is still broken.
- **Position/length confounds:** check score against artifact length. If length
  predicts score, control for it.

### 5.1 Main comparison (H1)

All specimens, **≥5 runs each** (temperature default, independent calls). Report
per-stratum mean and standard deviation per probe and total. Any claimed
difference smaller than the run-to-run spread is not a difference — state this
explicitly where it applies.

### 5.2 Ablation (H2) — the experiment that actually matters

For each prose specimen, generate variants with exactly one property removed:

| Variant | Change |
|---|---|
| `-header` | remove the format-explaining header |
| `-state` | remove the open-state section |
| `-grounding` | replace subject names with opaque identifiers |
| `-redundancy` | deduplicate all repeated facts |
| `-prose` | convert full sentences to key-value pairs, same information |

Report per-probe deltas with confidence intervals. **This is the result.** If
ablations do not move the score, the standard in §3 is decorative and H2 is
false — report that as the finding.

### 5.3 Archive/loop divergence (H3)

Run an agent over N≥20 sessions writing to a compliant archive. At checkpoints
(N=5, 10, 20), cold-boot a fresh runtime from the archive alone and measure
behavioural divergence from the continuously-running instance on held-out tasks
(same inputs, compare outputs; define a divergence metric and justify it).

Report divergence as a function of N. This is a different measurement from the
cold-boot score and must not be reported as the same number.

## 6. Deliverables

```
/specimens/          # corpus, with provenance.json recording author + method
/harness/            # reader, grader, runner; deterministic seeds where possible
/results/            # raw responses (every one, not just scores), scores.csv
/analysis/           # stats, plots
REPORT.md            # findings
```

`REPORT.md` must contain, in this order: what was tested, instrument-validation
results **before** headline results, the numbers, what the numbers do not
support, and a threats-to-validity section that names the weakest joint in the
study rather than the strongest.

Log every raw model response. A study whose intermediate outputs cannot be
re-graded later is not reproducible.

## 7. Standing instructions

- If instrument validation fails, report that and stop. A broken instrument
  producing a positive result is worse than no result.
- Do not adjust the rubric after seeing main-experiment scores. If the rubric
  must change, all prior data is invalid — say so and rerun.
- Report effect sizes with spread, never bare means.
- Where a result is ambiguous, write that it is ambiguous.
- If the honest conclusion is "the hypothesised properties do not matter," write
  that as the headline finding.
