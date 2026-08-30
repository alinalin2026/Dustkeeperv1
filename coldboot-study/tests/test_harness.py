"""Tests for the parts of the study that can be checked without a model.

The instrument itself cannot be unit tested - it needs a reader and a grader -
but everything that decides what the instrument is shown, and everything that
decides what its output means, can be.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analysis import stats
from harness import rubric
from harness.ablate import VARIANTS, AblationError, ablate
from harness.corpus import (Specimen, _check_prose_requirements, load_corpus,
                            strip_markers, validate_corpus)
from harness.prompts import PROBE_ORDER, PROBES, reader_messages


@pytest.fixture(scope="module")
def corpus():
    return load_corpus(ROOT / "specimens")


@pytest.fixture(scope="module")
def prose(corpus):
    return [s for s in corpus if s.stratum == "prose"]


# ----------------------------------------------------------------- corpus ---

def test_corpus_loads_and_every_specimen_has_provenance(corpus):
    assert len(corpus) >= 20
    for s in corpus:
        assert s.provenance.get("author"), f"{s.id} has no recorded author"
        assert s.provenance.get("authoring_method"), f"{s.id} has no method"


def test_artifact_never_contains_annotation_markers(corpus):
    for s in corpus:
        assert "<!--@" not in s.artifact, f"{s.id} leaks annotation to the reader"
        assert "---\nid:" not in s.artifact, f"{s.id} leaks front matter"


def test_known_corpus_shortfalls_are_reported_not_hidden(corpus):
    problems = validate_corpus(corpus)
    assert any("framework" in p for p in problems), (
        "the validator must keep reporting the framework-stratum shortfall")


# -------------------------------------------------------------- ablations ---

def test_every_prose_specimen_supports_every_ablation(prose):
    assert prose
    for s in prose:
        for variant in VARIANTS:
            out = ablate(s, variant)
            assert out.strip(), f"{s.id}{variant} is empty"


def test_ablation_actually_removes_something(prose):
    for s in prose:
        for variant in VARIANTS:
            assert ablate(s, variant) != s.artifact, (
                f"{s.id}{variant} is identical to the base specimen: a no-op "
                f"variant would be scored as an ablation that did nothing")


def test_grounding_ablation_removes_every_subject_name(prose):
    for s in prose:
        out = ablate(s, "-grounding")
        for subj in s.subjects():
            assert subj["name"] not in out, f"{s.id}: {subj['name']} survived"
            assert subj["opaque"] in out, f"{s.id}: {subj['opaque']} not inserted"


def test_header_ablation_removes_the_reading_instructions(prose):
    for s in prose:
        out = ablate(s, "-header")
        assert "How to read" not in out and "READ THIS WAY" not in out, s.id


def test_state_ablation_removes_the_open_state_section(prose):
    for s in prose:
        base, out = s.artifact, ablate(s, "-state")
        assert len(out) < len(base)
        for heading in ("## Still open", "## Unresolved", "## Open",
                        "## Open questions", "## Still open when I stopped"):
            assert heading not in out, f"{s.id} kept {heading}"


def test_prose_ablation_preserves_subjects_and_numbers(prose):
    """The -prose variant must change form, not information. If it also dropped
    facts, its delta would measure deletion rather than style."""
    for s in prose:
        kv = ablate(s, "-prose")
        for subj in s.subjects():
            assert subj["name"] in kv, f"{s.id}: kv rendering lost {subj['name']}"
        assert _check_prose_requirements(s) == [], (
            f"{s.id}: kv rendering drops information the prose carries")


def test_ablation_rejects_unannotated_specimen():
    bare = Specimen(id="x", stratum="prose", path=Path("x"), meta={},
                    source="", body="no markers here\n")
    for variant in ("-header", "-state", "-redundancy", "-grounding", "-prose"):
        with pytest.raises(AblationError):
            ablate(bare, variant)


def test_strip_markers_leaves_no_triple_newlines():
    text = "a\n\n<!--@state-->\nb\n<!--@/state-->\n\nc\n"
    assert "\n\n\n" not in strip_markers(text)


# ---------------------------------------------------------------- prompts ---

def test_reader_prompt_contains_the_artifact_and_forbids_outside_knowledge():
    msgs = reader_messages("ARTIFACT BODY", "STATE", name="s1")
    assert "ARTIFACT BODY" in msgs["user"]
    assert PROBES["STATE"] in msgs["user"]
    assert "No producing framework" in msgs["system"]


def test_every_probe_is_reachable():
    for probe in PROBE_ORDER:
        assert reader_messages("x", probe)["user"]


# ----------------------------------------------------------------- rubric ---

def test_rubric_states_that_absence_scores_zero():
    assert "scores 0" in rubric.GRADER_SYSTEM
    for probe in PROBE_ORDER:
        msg = rubric.grader_messages("art", probe, PROBES[probe], "ans")["user"]
        assert "recovered nothing, and scores 0" in msg


@pytest.mark.parametrize("text,expected", [
    ('{"score": 2, "justification": "x"}', 2),
    ('here you go:\n```json\n{"score": 0, "supported_by": []}\n```\n', 0),
    ('prose first {"score": "1", "unsupported_claims": ["a"]} trailing', 1),
    ('{"justification": "he said \\"score\\": 9", "score": 1}', 1),
])
def test_parse_grade_accepts_realistic_shapes(text, expected):
    assert rubric.parse_grade(text)["score"] == expected


@pytest.mark.parametrize("text", [
    "I would give this a 2 out of 2.",
    '{"score": 5}',
    '{"score": null}',
    "",
])
def test_parse_grade_raises_rather_than_defaulting(text):
    """An unreadable grader response is missing data, not a zero. Coercing it to
    zero would bias whichever stratum is hardest to grade."""
    with pytest.raises(rubric.GradeParseError):
        rubric.parse_grade(text)


# ------------------------------------------------------------------ stats ---

def test_krippendorff_perfect_agreement_is_one():
    assert stats.krippendorff_alpha({"a": [0, 0], "b": [1, 1], "c": [2, 2]},
                                    level="nominal") == pytest.approx(1.0)


def test_krippendorff_systematic_disagreement_is_negative():
    """Hand-computed: two units, coders inverted. D_o = 1, D_e = 2/3, so
    alpha = -0.5."""
    alpha = stats.krippendorff_alpha({"u1": [0, 1], "u2": [1, 0]}, level="nominal")
    assert alpha == pytest.approx(-0.5)


def test_krippendorff_ordinal_penalises_far_disagreement_more():
    near = stats.krippendorff_alpha({f"u{i}": [1, 2] for i in range(6)}
                                    | {f"v{i}": [0, 0] for i in range(6)},
                                    level="ordinal")
    far = stats.krippendorff_alpha({f"u{i}": [0, 2] for i in range(6)}
                                   | {f"v{i}": [0, 0] for i in range(6)},
                                   level="ordinal")
    assert far < near


def test_krippendorff_is_nan_when_there_is_no_scale():
    assert stats.krippendorff_alpha({"a": [1, 1], "b": [1, 1]}) != \
        stats.krippendorff_alpha({"a": [1, 1], "b": [1, 1]})  # nan != nan


def test_stdev_of_one_observation_is_nan_not_zero():
    v = stats.stdev([2.0])
    assert v != v, "a single run must not be reported as zero spread"


def test_bootstrap_is_seeded_and_reproducible():
    xs = [0.0, 1.0, 2.0, 2.0, 1.0, 0.0, 2.0]
    assert stats.bootstrap_ci(xs, seed=3) == stats.bootstrap_ci(xs, seed=3)


def test_bootstrap_interval_brackets_the_point_estimate():
    xs = [0.0, 1.0, 1.0, 2.0, 2.0, 2.0]
    lo, hi = stats.bootstrap_ci(xs, iters=2000)
    assert lo <= stats.mean(xs) <= hi


def test_spearman_detects_monotone_relationship():
    assert stats.spearman([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]) == pytest.approx(1.0)
    assert stats.spearman([1, 2, 3, 4, 5], [10, 8, 6, 4, 2]) == pytest.approx(-1.0)


def test_totals_drop_incomplete_runs():
    rows = [{"specimen": "a", "run": 0, "grader_model": "g", "probe": p, "score": 2}
            for p in PROBE_ORDER]
    rows += [{"specimen": "b", "run": 0, "grader_model": "g", "probe": p, "score": 2}
             for p in PROBE_ORDER[:3]]
    totals = stats.totals_per_run(rows)
    assert list(totals.values()) == [10]
    assert all(k[0] != "b" for k in totals), (
        "a partial run must be dropped, not summed into a low-looking total")


# ------------------------------------------------------------- divergence ---

from analysis.divergence import divergence, divergence_curve, expected_floor


def test_divergence_is_zero_when_instances_agree():
    choices = {"t1": "a", "t2": "b", "t3": "c"}
    assert divergence(choices, dict(choices))["divergence"] == 0.0


def test_divergence_is_one_when_instances_never_agree():
    a = {"t1": "a", "t2": "a"}
    b = {"t1": "b", "t2": "b"}
    assert divergence(a, b)["divergence"] == 1.0


def test_divergence_names_the_tasks_that_disagreed():
    out = divergence({"t1": "a", "t2": "a"}, {"t1": "a", "t2": "b"})
    assert out["disagreed_on"] == ["t2"]
    assert out["divergence"] == 0.5


def test_divergence_requires_shared_tasks():
    with pytest.raises(ValueError):
        divergence({"t1": "a"}, {"t2": "a"})


def test_chance_floor_reflects_option_count():
    battery = [{"options": ["a", "b"]}, {"options": ["a", "b", "c", "d"]}]
    assert expected_floor(battery) == pytest.approx((0.5 + 0.75) / 2)


def test_curve_flags_divergence_at_chance_as_carrying_nothing():
    battery = [{"options": ["a", "b"]} for _ in range(4)]
    runs = {5: {"continuous": {f"t{i}": "a" for i in range(4)},
                "coldboot": {f"t{i}": "b" if i < 3 else "a" for i in range(4)}}}
    curve = divergence_curve(runs, battery)
    assert curve["chance_floor"] == pytest.approx(0.5)
    assert curve["points"][0]["above_chance"] is True
