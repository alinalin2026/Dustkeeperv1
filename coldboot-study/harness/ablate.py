"""The 5.2 ablations: remove exactly one property, hold everything else fixed.

Every transform here is mechanical. Nothing regenerates or rewrites a specimen
with a model, because a regenerated variant would differ in a hundred
uncontrolled ways and the measured delta would not belong to the named property.

    -header       drop the format-explaining header span
    -state        drop the open-state span
    -grounding    replace subject names (and aliases) with opaque identifiers
    -redundancy   drop spans marked as restatements of a fact stated elsewhere
    -prose        render the specimen's key-value version, same information

A transform raises AblationError rather than returning the artifact unchanged
when the specimen lacks the annotation it needs. A no-op variant silently
scored as an ablation would report a zero delta for a property that was never
removed.
"""

from __future__ import annotations

import re

from .corpus import Specimen, strip_markers

VARIANTS = ("-header", "-state", "-grounding", "-redundancy", "-prose")


class AblationError(ValueError):
    pass


def _drop_span(body: str, span: str) -> str:
    pattern = re.compile(rf"<!--@{span}-->.*?<!--@/{span}-->", re.S)
    out, n = pattern.subn("", body)
    if n == 0:
        raise AblationError(f"no {span} span to remove")
    return out


def _opaque(body: str, subjects: list[dict]) -> str:
    if not subjects:
        raise AblationError("no subjects table")
    out = body
    replaced = 0
    # Longest first, so "Marisol Rivera" is replaced before the alias "Marisol"
    # and we do not leave a half-substituted "E-4471 Rivera" behind.
    pairs = []
    for subj in subjects:
        for name in [subj["name"], *(subj.get("aliases") or [])]:
            pairs.append((name, subj["opaque"]))
    for name, opaque in sorted(pairs, key=lambda p: -len(p[0])):
        out, n = re.subn(rf"\b{re.escape(name)}\b", opaque, out)
        replaced += n
    if replaced == 0:
        raise AblationError("subjects table matched nothing in the body")
    return out


def ablate(specimen: Specimen, variant: str) -> str:
    """Return the artifact text for one ablated variant of a specimen."""
    if variant not in VARIANTS:
        raise AblationError(f"unknown variant {variant!r}")
    if variant == "-prose":
        if specimen.kv_body is None:
            raise AblationError("specimen has no key-value rendering")
        return strip_markers(specimen.kv_body)
    if variant == "-header":
        return strip_markers(_drop_span(specimen.body, "header"))
    if variant == "-state":
        return strip_markers(_drop_span(specimen.body, "state"))
    if variant == "-redundancy":
        return strip_markers(_drop_span(specimen.body, "redundant"))
    return strip_markers(_opaque(specimen.body, specimen.subjects()))


def variant_id(specimen_id: str, variant: str) -> str:
    return f"{specimen_id}{variant}"
