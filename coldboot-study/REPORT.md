# Cold-boot survivability of agent memory artifacts

**Status: no empirical result. The study stopped where the brief says to stop.**

Instrument validation (section 5.0 of the brief) is a precondition for any
headline number, and none of its five gates can be run in this environment.
Nothing in this report measures H1, H2 or H3. What exists is a frozen
instrument, a partial corpus, the analysis that will consume them, and one
prior-art finding that changes what the experiment should claim.

---

## 1. What was tested

Three hypotheses from the brief:

- **H1 (legibility).** Memory artifacts differ measurably in how much of an
  entity a fresh model can reconstruct from the artifact alone, with no access
  to the producing framework, schema or documentation; self-describing prose
  scores higher than framework-native exports.
- **H2 (which properties).** The gain is driven by separable properties — a
  format-explaining header, an explicit open-state section, grounded
  natural-language subjects, deliberate redundancy — not by prose style or
  length alone.
- **H3 (archive is not a loop).** Legibility and continuation are separate
  properties; no artifact lets a cold reader generate genuinely new state.

None of the three was measured. The reason is stated in section 3 and is not a
partial failure that later sections work around: no reader model and no grader
model were reachable, so no specimen was ever scored.

## 2. Prior art, which outranks the experiment where it applies

The brief instructs that prior work testing this claim outranks running it. One
paper comes close enough to change the framing, and does not displace the
experiment.

**A caveat that applies to this whole section.** `arxiv.org` is blocked by this
environment's network egress policy, as are the paper mirrors tried. Everything
below rests on search-engine summaries and quoted excerpts, not on full texts.
No claim here should survive contact with the actual papers unchecked. **Reading
these three in full is the first task for whoever runs this study.**

**OAIS / ISO 14721 (2003).** *Representation Information* is what must accompany
data for it to remain interpretable; the *Designated Community* is the audience
preservation is specified against, whose knowledge base combines with the
Representation Information to make a data object interpretable. This is the same
idea as H1, standardised twenty-three years ago. The framing in the brief is
right: the novel element is only that the Designated Community is a language
model, which makes sufficiency directly testable rather than a matter of
archival judgement. Any write-up that presents artifact legibility as a new
concept is overclaiming.

**LoCoMo (Maharana et al., ACL 2024) and LongMemEval (Wu et al.).** Both
evaluate long-term memory as a property of a whole stack: sessions are ingested,
a memory system retrieves, a model answers, an LLM judge scores. LoCoMo is 1,540
questions over multi-session dialogues (single-hop, multi-hop, open-domain,
temporal); LongMemEval is 500 questions in six categories. On the evidence
available, neither varies the producing stack independently of the artifact, and
neither strips the schema — so neither measures stack-independence, and the gap
the brief identifies appears real. This is the claim most in need of
confirmation against the full papers.

**Portable Agent Memory (arXiv 2605.11032) — the closest prior work, and it
does not pre-empt H1.** It defines a protocol for memory transfer across
heterogeneous LLM agents: content-addressable entries in a Merkle-DAG provenance
graph, capability-based access control, a rehydration protocol, JSON-first
serialisation. Its metric, the Transfer Continuity Score, is task success with
memory divided by task success without it; a pilot across Claude, GPT-4 and
Gemini reports 0.83–0.92 against a no-memory baseline of 0.28–0.45.

Why this is a different measurement:

| | Portable Agent Memory | This study |
|---|---|---|
| What the receiver has | the artifact **and the protocol** | the artifact alone |
| What is measured | downstream task success ratio | content reconstructed from the file |
| Format varied? | no — one protocol throughout | prose vs framework-native vs adversarial |
| Property ablations? | none reported | the whole of section 5.2 |

The receiving agent implements the protocol, so the schema survives by
construction. That is precisely the condition H1 excludes. Its result — that
structured portable memory preserves capability across model boundaries when the
decoder travels with it — is compatible with H1 being false.

What it does establish is that the *practical* problem has a published solution
in the case where you control both ends. That narrows this study's contribution
to the case where you do not: the artifact outlives its protocol. It also means
H1 alone is not worth a paper. **H2 is.**

**Adjacent industry work.** Cross-LLM portability results are being reported for
memory built under one model and consumed by another (e.g. *User as Code*), and
products are converging on human-readable, portable memory files (ReMe treats
memory as readable, editable, portable files rather than opaque database
records). The design in section 3 of the brief is being adopted in practice
without, as far as this search reached, any published ablation of which of its
properties do the work. That is the gap.

## 3. Instrument validation — before any headline result

All five gates are NOT RUN. Per the brief, NOT RUN is as blocking as FAIL.

| Gate | Status | Why |
|---|---|---|
| FLOOR — nulls at floor, prose above | NOT RUN | no specimen was scored |
| AGREEMENT — reader/grader from ≥2 families, cross-family α | NOT RUN | no model of any family was reachable; the cross-family requirement is unsatisfiable with one provider even if a key appeared |
| HUMAN — a human scores ≥8 specimens | NOT RUN | no human participated; this is not a technical blocker and cannot be worked around in software |
| CONTINUE — the revised probe is winnable | NOT RUN | untested, exactly as the brief warns |
| LENGTH — score not predicted by length | NOT RUN | no scores; the confound is visible in the corpus and is discussed below |

The environment has no API credentials for any model provider. `mem0` and Letta
refuse to initialise without an LLM key, so the framework stratum could not be
completed either. Reproduce this state with:

```
python -m analysis.validate --scores results/main/scores.csv   # -> exit 3, no data
```

`analysis/report.py` refuses to print the section 5.1 and 5.2 tables while
validation has not passed. That refusal is deliberate: the failure mode the
brief names is a broken instrument producing a positive result, and the cheapest
guard is making the positive result hard to obtain.

### The two known harness failures

Both are addressed in the frozen rubric, and neither is verified, because
verification requires the gates above.

1. **Absence scored as recovery.** `harness/rubric.py` scores content recovered,
   not the reader's epistemic quality. The instruction that "an answer that
   correctly, articulately and appropriately establishes that the file contains
   nothing recoverable has recovered nothing, and scores 0" appears in the
   grader's system prompt and again in every per-probe message. FORMAT carries
   the stated exception, bounded so that "there is no discernible structure"
   still scores 0. The null-control stratum exists to detect this failure
   recurring: `tests/` cannot catch it, only the FLOOR gate can.
2. **An unanswerable CONTINUE probe.** The revised wording asks for a rephrasing
   or combination of existing facts, forbids new events and dates, and requires
   correct placement. It is unvalidated. The CONTINUE gate exists to establish
   that at least three specimens can reach 2 before any total that includes
   CONTINUE is reported.

Rubric and prompts are versioned (`INSTRUMENT_VERSION`, `RUBRIC_VERSION`). Per
the standing instructions, changing either after data collection invalidates all
prior data.

## 4. The numbers

The only numbers this study produced describe the corpus. **They are not
scores.** No artifact has been read by any reader model.

**Corpus: 26 specimens, against the 30 the brief requires.**

| Stratum | Have | Required | Median length (chars) |
|---|---|---|---|
| null control | 5 | ≥5 | 1,825 |
| framework-native | 5 | ≥10, from ≥3 systems | 43,286 |
| prose | 10 | ≥10 | 2,846 |
| adversarial | 6 | ≥5 | 2,428 |

The framework stratum holds one system (LangGraph 1.2.11), not three. Its five
specimens are genuine: a real graph compiled with `InMemorySaver`, invoked turn
by turn, and the checkpointer's own dump taken as the artifact. `mem0` and Letta
exports were not collected, and hand-written imitations were **not** substituted
— the brief forbids them, and an imitation is exactly the thing that would make
a framework-vs-prose result meaningless. `tools/gen_mem0_exports.py` closes the
gap the moment a key exists.

**Ablation transforms, verified mechanically.** Every prose specimen supports
every variant, and every variant differs from its base (a silent no-op variant
would be scored as an ablation that did nothing):

| Variant | Median characters removed | Range |
|---|---|---|
| `-header` | −420 | −324 to −792 |
| `-state` | −676 | −562 to −782 |
| `-grounding` | −30 | −2 to −92 |
| `-redundancy` | −105 | −83 to −132 |
| `-prose` | −370 | −292 to −1,106 |

`-grounding` barely changes length, which is what makes it the cleanest of the
five: it swaps named subjects for opaque identifiers and removes almost nothing
else. `-state` and `-header` remove whole sections, so their deltas will be
partly a length effect and must be read against the LENGTH gate. `-prose`
renders a hand-written key-value version of the same content; a checker asserts
that every subject and every numeral in the prose body survives into it, so the
variant changes form rather than information.

Reproduce with `python tools/check_corpus.py`.

**Pipeline.** A mock-client dry run executed 456 trials over 76 units (26
specimens plus 50 ablation variants) × 3 probes × 2 runs, logging every response.
That is evidence the plumbing works. It is not evidence about anything else, and
the analysis code discards `dry_run` rows before it computes anything.

## 5. What these numbers do not support

- **Nothing about H1.** No claim that prose artifacts are more legible than
  framework-native exports. The strata differ in length by a factor of fifteen
  and in authorship entirely; even with scores in hand, that comparison would
  need the LENGTH gate to pass first.
- **Nothing about H2.** The ablation transforms are verified to remove what they
  claim to remove. Whether removing any of it changes what a reader recovers is
  unmeasured. This is the experiment that matters and it has not been run.
- **Nothing about H3.** The section 5.3 apparatus — 20 sessions, checkpoints at
  N=5/10/20, a 12-task forced-choice battery, a divergence metric with a computed
  chance floor of 0.625 — exists and is unit-tested on synthetic choices. It has
  never been run against a model.
- **Nothing about the rubric's validity.** That an anti-absence rule is written
  into the prompt does not establish that a grader follows it. A content-free
  specimen scoring 8/10 is what that failure looked like last time; only the
  FLOOR gate can show whether it recurs.

## 6. Threats to validity

**The weakest joint: the corpus author and the reader are the same kind of
system.** Every prose and adversarial specimen was written by one LLM assistant
in one sitting, and the reader and grader would be LLMs of the same generation.
A prose stratum that scores well may show only that a model reconstructs the
kind of prose a model writes. The brief anticipates this — "if prose specimens
are all LLM-generated from one prompt, the study measures that prompt" — and
asks for varied generators and human-written specimens. Neither was available
here. Domain, register and length were varied; the author was not. Until at
least some specimens are human-written and at least one grader is human, an H1
result is not separable from author-reader kinship. This joint is weaker than
the missing credentials, because credentials are purchasable and this is not.

**H1 is close to definitional under this rubric, and that is not a flaw to hide
but a reason to weight the strata differently.** The rubric scores content
recovered. Null controls contain no content; framework exports bury content in
serialisation; prose states it in sentences. A confirmation of H1 would be
weak evidence for anything interesting. The informative comparisons are the
adversarial ones: prose against *confident-hollow* specimens (does the
instrument detect surface without substance?), and prose against
*informative-alien* specimens (does it detect substance without familiar
surface?). If hollow specimens score near prose, the instrument measures
register. If alien-format specimens score near null, it measures familiarity.
The adversarial stratum, not the main comparison, is where this study's
evidential weight sits — and it carries six specimens.

**Framework identity is confounded with length and with system.** One framework,
five specimens, fifteen times the length of the prose stratum. Length works
against the hypothesis here (the checkpoints contain the full conversation, so
more content is present, not less), which makes a prose win somewhat harder to
dismiss — but "framework-native" in this corpus means "LangGraph", and no result
generalises past that.

**The held-out battery is held out from the agent, not from its author.** The
same assistant wrote the sessions, the battery and the prose standard the
archiving agent is told to follow. A divergence result would be measured on
tasks whose author knew what the archive would contain.

**Deterministic graph nodes in the framework generator.** A LangGraph checkpoint
serialises whatever state the application wrote, so the serialisation under test
is authentic. But if real deployments write materially different state — richer,
messier, model-generated — these specimens understate what a real export
carries.

**Grader parse failures are dropped, not zeroed.** Correct (an unreadable grader
response is missing data), but it biases toward whichever stratum is easiest to
grade. Parse-failure rates must be reported per stratum when data exists.

**Prior art read at second hand.** Section 2 rests on search summaries, not
papers. If Portable Agent Memory contains a schema-free arm, this study reduces
to H2 alone.

## 7. What it would take to get a result

1. Read the three papers in section 2 in full. If the gap has closed, report that
   and stop.
2. API keys for **two different model families** — the cross-family requirement
   is structural, not a convenience.
3. Run `tools/gen_mem0_exports.py` and add a Letta export path to bring the
   framework stratum to ten specimens across three systems.
4. Add human-written specimens from at least two people, and have one human score
   ≥8 specimens on the frozen rubric.
5. `python -m harness.runner --reader <family A> --grader <family B> --runs 5`,
   then `python -m analysis.validate`. **If any gate fails, stop and fix the
   instrument, and discard everything collected under the old rubric.**
6. Only then `python -m analysis.report`.

The corpus, the instrument and the analysis are ready. The result is not, and
this report does not pretend otherwise.

---

*Deviation from the brief's layout: the study lives under `coldboot-study/`
rather than at the repository root, because this repository is an unrelated
blockchain-archaeology project and a bare `/harness`, `/results`, `/analysis` at
its root would collide with it. The internal structure is as specified.*
