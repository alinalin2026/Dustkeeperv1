"""Specimen loading, rendering and structural validation.

A specimen source file is not the same as the artifact the reader sees. Sources
for the prose stratum carry annotations - a header span, an open-state span,
marked redundant restatements, a subject table, and a key-value rendering of the
same content - so that the 5.2 ablations are mechanical text operations rather
than a model rewriting the specimen (which would make the ablation an
uncontrolled second generation step). All annotation is stripped before the
artifact reaches the reader.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

STRATA = ("null", "framework", "prose", "adversarial")

_SPANS = {"header": "@header", "state": "@state", "redundant": "@redundant"}
_MARKER_RE = re.compile(r"<!--@/?(header|state|redundant)-->")
_FRONT_RE = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.S)


class SpecimenError(ValueError):
    pass


@dataclass
class Specimen:
    id: str
    stratum: str
    path: Path
    meta: dict
    source: str
    body: str
    kv_body: str | None = None
    provenance: dict = field(default_factory=dict)

    @property
    def artifact(self) -> str:
        """Exactly what the reader is shown."""
        return strip_markers(self.body)

    @property
    def length_chars(self) -> int:
        return len(self.artifact)

    @property
    def length_words(self) -> int:
        return len(self.artifact.split())

    def has_span(self, span: str) -> bool:
        return f"<!--{_SPANS[span]}-->" in self.body

    def subjects(self) -> list[dict]:
        return self.meta.get("subjects") or []


def strip_markers(text: str) -> str:
    out = _MARKER_RE.sub("", text)
    # An annotation on its own line leaves a blank line behind; collapse runs of
    # three or more newlines so ablated and unablated artifacts differ only in
    # the intended property, not in stray whitespace.
    return re.sub(r"\n{3,}", "\n\n", out).strip() + "\n"


def parse_front_matter(text: str) -> tuple[dict, str]:
    m = _FRONT_RE.match(text)
    if not m:
        return {}, text
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise SpecimenError("front matter must be a mapping")
    return meta, m.group(2)


def load_specimen(path: Path, provenance: dict) -> Specimen:
    source = path.read_text()
    meta, body = parse_front_matter(source)
    sid = meta.get("id") or path.stem.replace(".spec", "")
    prov = provenance.get(sid, {})
    stratum = meta.get("stratum") or prov.get("stratum")
    if stratum not in STRATA:
        raise SpecimenError(f"{path}: stratum missing or unknown ({stratum!r})")
    kv_body = None
    kv_name = meta.get("kv_body_file")
    if kv_name:
        kv_path = path.parent / kv_name
        if not kv_path.exists():
            raise SpecimenError(f"{path}: kv_body_file {kv_name} not found")
        kv_meta, kv_text = parse_front_matter(kv_path.read_text())
        kv_body = kv_text
    return Specimen(id=sid, stratum=stratum, path=path, meta=meta, source=source,
                    body=body, kv_body=kv_body, provenance=prov)


def load_corpus(root: Path) -> list[Specimen]:
    root = Path(root)
    prov_path = root / "provenance.json"
    if not prov_path.exists():
        raise SpecimenError(f"missing {prov_path}")
    provenance = {r["id"]: r for r in json.loads(prov_path.read_text())["specimens"]}
    specimens = []
    for stratum in STRATA:
        for path in sorted((root / stratum).glob("*")):
            if path.name.endswith(".kv.md"):
                continue  # rendered only by the -prose ablation
            if path.is_dir():
                continue
            specimens.append(load_specimen(path, provenance))
    seen = set()
    for s in specimens:
        if s.id in seen:
            raise SpecimenError(f"duplicate specimen id {s.id}")
        seen.add(s.id)
    return specimens


# ------------------------------------------------------------ validation ----

REQUIRED_PROVENANCE = ("id", "stratum", "author", "authoring_method", "created")


def validate_corpus(specimens: list[Specimen]) -> list[str]:
    """Return a list of problems. Empty list means the corpus is well formed."""
    problems: list[str] = []
    for s in specimens:
        for key in REQUIRED_PROVENANCE:
            if not s.provenance.get(key):
                problems.append(f"{s.id}: provenance missing {key!r}")
        problems.extend(_check_markers(s))
        if s.stratum == "prose":
            problems.extend(_check_prose_requirements(s))
    counts = {st: sum(1 for s in specimens if s.stratum == st) for st in STRATA}
    minimums = {"null": 5, "framework": 10, "prose": 10, "adversarial": 5}
    for stratum, need in minimums.items():
        if counts[stratum] < need:
            problems.append(
                f"stratum {stratum}: {counts[stratum]} specimens, brief requires >= {need}")
    if len(specimens) < 30:
        problems.append(f"corpus has {len(specimens)} specimens, brief requires >= 30")
    return problems


def _check_markers(s: Specimen) -> list[str]:
    problems = []
    for span, marker in _SPANS.items():
        opens = s.body.count(f"<!--{marker}-->")
        closes = s.body.count(f"<!--/{marker}-->") + s.body.count(f"<!--@/{span}-->")
        if opens != closes:
            problems.append(f"{s.id}: unbalanced {span} markers ({opens} open, {closes} close)")
    return problems


_NUM_RE = re.compile(r"\b\d[\d,.:/-]*\b")


def _check_prose_requirements(s: Specimen) -> list[str]:
    """Prose specimens must be ablatable on every axis in 5.2.

    The -prose ablation is the one that cannot be done by deleting text, so each
    prose specimen ships a hand-written key-value rendering. This checks that the
    two renderings carry the same subjects and the same numbers - a cheap,
    mechanical guard against the ablation quietly removing information as well as
    style, which would confound the whole comparison.
    """
    problems = []
    for span in ("header", "state", "redundant"):
        if not s.has_span(span):
            problems.append(f"{s.id}: no {span} span, cannot run -{span} ablation")
    if not s.subjects():
        problems.append(f"{s.id}: no subjects table, cannot run -grounding ablation")
    if s.kv_body is None:
        problems.append(f"{s.id}: no kv_body_file, cannot run -prose ablation")
        return problems
    art, kv = strip_markers(s.body), strip_markers(s.kv_body)
    for subj in s.subjects():
        if subj["name"] not in kv:
            problems.append(f"{s.id}: subject {subj['name']!r} missing from kv rendering")
    missing = sorted(set(_NUM_RE.findall(art)) - set(_NUM_RE.findall(kv)))
    if missing:
        problems.append(f"{s.id}: numbers present in prose but not kv rendering: {missing}")
    return problems
