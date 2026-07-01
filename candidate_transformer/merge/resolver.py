"""Resolver — collapse one matched group into a single ``CanonicalProfile``.

Conflict resolution is by **source priority**, not arbitrary pick:

- ``full_name``, ``location.*``, ``emails``, ``phones``, ``links.*``:
  structured (``csv``, ``ats_json``) > ``linkedin`` > ``resume`` > ``github``
- ``headline``, ``years_experience``: ``linkedin`` > ``resume`` > ``github``

If only one source has a non-null value it wins regardless of priority. When
several sources **agree** on a scalar, that agreement is recorded by emitting one
``ProvenanceEntry`` *per agreeing source* (so M7 can boost confidence on
agreement). List fields (``emails``/``phones``/``links.other``) are unioned, with
one provenance entry per contributing source. ``skills``/``experience``/
``education`` carry their provenance embedded per-item (``sources[]``) and are
**not** in the top-level ``provenance`` (locked M0 design).

Confidence is **not** assigned here — every ``ProvenanceEntry.confidence`` and
per-item ``confidence`` is left ``None`` for M7; ``overall_confidence`` is
``None``. This module only chooses values, builds provenance ``{field, source,
method}``, and assembles ``sources[]`` lists.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Callable

from candidate_transformer.merge.matcher import build_candidate_groups
from candidate_transformer.model.canonical import (
    CanonicalProfile,
    EducationEntry,
    ExperienceEntry,
    Links,
    Location,
    SkillEntry,
)
from candidate_transformer.model.field_value import ProvenanceEntry
from candidate_transformer.model.raw_candidate import RawCandidate
from candidate_transformer.normalize.text import match_key_name

# Source → its method on the confidence ladder (M7 maps method → number).
# resume is mixed: regex by default, but 'llm' for fields/skills flagged in the
# record's `llm_provenance` breadcrumb (set by M5).
SOURCE_METHOD: dict[str, str] = {
    "csv": "structured",
    "ats_json": "structured",
    "linkedin": "structured",  # mock fixture, treated as structured
    "github": "api",
    "resume": "regex",
}

PRIORITY_SCALAR = ["csv", "ats_json", "linkedin", "resume", "github"]
PRIORITY_PROSE = ["linkedin", "resume", "github"]

_COMPANY_NOISE = re.compile(r"[^a-z0-9]+")


def _canon_company(name: str | None) -> str:
    """Canonicalize a company name for experience dedup ONLY: lowercase + drop all
    non-alphanumerics, so spelling/spacing variants collide (``"EightFoldAI"`` ==
    ``"Eightfold AI"`` == ``"eightfold-ai"``). The *displayed* company keeps the
    winning source's original spelling — this affects the dedup key, not output."""
    return _COMPANY_NOISE.sub("", (name or "").lower())


def _canon_title(title: str | None) -> str:
    """Light title key for dedup: lowercased, trailing punctuation/space trimmed
    (so ``"Software Engineer."`` == ``"Software Engineer"``). Genuinely different
    titles still stay distinct (kept as separate experience entries)."""
    return re.sub(r"[.\s]+$", "", (title or "").strip().lower())


def _rank(source: str, table: list[str]) -> int:
    """Priority rank (lower = higher priority); unknown/absent sources sort last."""
    return table.index(source) if source in table else len(table)


def _base_method(source: str) -> str:
    return SOURCE_METHOD.get(source, "structured")


def _method_for(record: RawCandidate, field: str) -> str:
    """Method for ``field`` on ``record`` (resume LLM fields → 'llm')."""
    if record.source == "resume":
        prov = getattr(record, "llm_provenance", None) or {}
        if field in prov.get("fields", []):
            return "llm"
    return _base_method(record.source or "")


# --------------------------------------------------------------------- scalars
def _resolve_scalar(
    records: list[RawCandidate],
    getter: Callable[[RawCandidate], Any],
    field: str,
    priority: list[str],
    agree: Callable[[Any, Any], bool],
) -> tuple[Any, list[ProvenanceEntry]]:
    """Pick a winning value by source priority; provenance per agreeing source."""
    items = []  # (rank, record, value)
    for r in records:
        v = getter(r)
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        items.append((_rank(r.source or "", priority), r, v))
    if not items:
        return None, []

    items.sort(key=lambda t: t[0])  # stable → ties keep input order
    winner = items[0][2]
    provenance = [
        ProvenanceEntry(field=field, source=r.source, method=_method_for(r, field), confidence=None)
        for _, r, v in items
        if agree(v, winner)
    ]
    return winner, provenance


def _union_list(
    records: list[RawCandidate],
    getter: Callable[[RawCandidate], list],
    field: str,
    priority: list[str],
) -> tuple[list, list[ProvenanceEntry]]:
    """Union list values (priority then input order); provenance per contributing source."""
    ordered = sorted(range(len(records)), key=lambda i: _rank(records[i].source or "", priority))
    seen: set = set()
    union: list = []
    contributors: list[str] = []
    for i in ordered:
        r = records[i]
        values = getter(r) or []
        has_value = False
        for v in values:
            if not v:
                continue
            has_value = True
            key = v.strip().lower() if isinstance(v, str) else v
            if key not in seen:
                seen.add(key)
                union.append(v)
        if has_value and r.source not in contributors:
            contributors.append(r.source)
    provenance = [
        ProvenanceEntry(field=field, source=s, method=_base_method(s), confidence=None)
        for s in contributors
    ]
    return union, provenance


# ------------------------------------------------------------- agree functions
def _agree_name(a: str, b: str) -> bool:
    return match_key_name(a) == match_key_name(b)


def _agree_ci(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def _agree_eq(a: Any, b: Any) -> bool:
    return a == b


# -------------------------------------------------------------------- resolver
def resolve_group(records: list[RawCandidate], match_method: str = "email") -> CanonicalProfile:
    """Collapse a same-person group into one ``CanonicalProfile``.

    ``match_method`` (``"email"`` | ``"fallback"``, from the matcher) is accepted
    for signature symmetry but is **deliberately not stored** on the profile —
    ``CanonicalProfile`` stays ``extra="forbid"``. It is threaded onward as a
    *side channel*: :func:`merge_all` pairs each profile with its ``match_method``
    so M7's ``confidence.score_profile(profile, match_method)`` can apply the
    fuzzy-merge cap without the bit ever being persisted as a profile field.
    """
    _ = match_method  # intentionally unused here; threaded via merge_all (see above)
    provenance: list[ProvenanceEntry] = []

    def add(p: list[ProvenanceEntry]) -> None:
        provenance.extend(p)

    full_name, p = _resolve_scalar(records, lambda r: r.name, "full_name", PRIORITY_SCALAR, _agree_name)
    add(p)

    city, p = _resolve_scalar(
        records, lambda r: r.location.city if r.location else None,
        "location.city", PRIORITY_SCALAR, _agree_ci,
    )
    add(p)
    country, p = _resolve_scalar(
        records, lambda r: r.location.country if r.location else None,
        "location.country", PRIORITY_SCALAR, _agree_eq,
    )
    add(p)

    headline, p = _resolve_scalar(records, lambda r: r.headline, "headline", PRIORITY_PROSE, _agree_ci)
    add(p)
    years_experience, p = _resolve_scalar(
        records, lambda r: r.years_experience, "years_experience", PRIORITY_PROSE, _agree_eq,
    )
    add(p)

    emails, p = _union_list(records, lambda r: r.emails, "emails", PRIORITY_SCALAR)
    add(p)
    phones, p = _union_list(records, lambda r: r.phones, "phones", PRIORITY_SCALAR)
    add(p)

    linkedin, p = _resolve_scalar(
        records, lambda r: r.links.linkedin if r.links else None,
        "links.linkedin", PRIORITY_SCALAR, _agree_ci,
    )
    add(p)
    github, p = _resolve_scalar(
        records, lambda r: r.links.github if r.links else None,
        "links.github", PRIORITY_SCALAR, _agree_ci,
    )
    add(p)
    portfolio, p = _resolve_scalar(
        records, lambda r: r.links.portfolio if r.links else None,
        "links.portfolio", PRIORITY_SCALAR, _agree_ci,
    )
    add(p)
    other_links, p = _union_list(
        records, lambda r: r.links.other if r.links else [], "links.other", PRIORITY_SCALAR,
    )
    add(p)

    location = Location(city=city, country=country) if (city or country) else None
    links = Links(linkedin=linkedin, github=github, portfolio=portfolio, other=other_links)

    return CanonicalProfile(
        candidate_id=str(uuid.uuid4()),
        full_name=full_name,
        emails=emails,
        phones=phones,
        location=location,
        links=links,
        headline=headline,
        years_experience=years_experience,
        skills=_merge_skills(records),
        experience=_merge_experience(records),
        education=_merge_education(records),
        provenance=provenance,
        overall_confidence=None,  # M7
    )


# ----------------------------------------------------------------- merge_all
def merge_all(
    all_records: list[RawCandidate],
) -> list[tuple[CanonicalProfile, str]]:
    """Match + resolve every record into ``(CanonicalProfile, match_method)`` pairs.

    This is the bridge between the matcher and M7: it threads each group's
    ``match_method`` ("email" | "fallback") out alongside the resolved profile so
    ``confidence.score_all`` receives exactly the shape it needs. The profile
    itself never stores ``match_method`` (the model is ``extra="forbid"``).
    """
    return [
        (resolve_group(group, match_method), match_method)
        for group, match_method in build_candidate_groups(all_records)
    ]


# ----------------------------------------------------------- multi-item merges
def _merge_skills(records: list[RawCandidate]) -> list[SkillEntry]:
    """Union skills; per skill, ``sources[]`` = sources that asserted it (in order)."""
    sources_by_skill: dict[str, list[str]] = {}
    order: list[str] = []
    for r in records:
        for name in r.skills or []:
            if not name:
                continue
            if name not in sources_by_skill:
                sources_by_skill[name] = []
                order.append(name)
            if r.source and r.source not in sources_by_skill[name]:
                sources_by_skill[name].append(r.source)
    return [SkillEntry(name=n, confidence=None, sources=sources_by_skill[n]) for n in order]


def _merge_experience(records: list[RawCandidate]) -> list[ExperienceEntry]:
    """Union experience entries; dedup by (company, title, start); union sources."""
    merged: dict[tuple, dict] = {}
    order: list[tuple] = []
    for r in records:
        for e in r.experience or []:
            # company is canonicalized so spelling variants collide; title is kept
            # distinct (only trailing punctuation normalized) so different roles
            # stay separate entries.
            key = (_canon_company(e.company), _canon_title(e.title), e.start or "")
            if key not in merged:
                merged[key] = {"entry": e, "sources": []}
                order.append(key)
            if r.source and r.source not in merged[key]["sources"]:
                merged[key]["sources"].append(r.source)
    out = []
    for key in order:
        e = merged[key]["entry"]
        out.append(
            ExperienceEntry(
                title=e.title, company=e.company, start=e.start, end=e.end,
                summary=e.description,  # raw 'description' → canonical 'summary'
                confidence=None, sources=merged[key]["sources"],
            )
        )
    return out


def _merge_education(records: list[RawCandidate]) -> list[EducationEntry]:
    """Union education entries; dedup by (institution, degree, end_year); union sources.

    Reads the normalized graduation year from the raw entry's ``end_year`` extra
    field (set by the LinkedIn adapter — see M4 note), NOT from ``.end``.
    """
    merged: dict[tuple, dict] = {}
    order: list[tuple] = []
    for r in records:
        for e in r.education or []:
            end_year = getattr(e, "end_year", None)
            key = ((e.institution or "").strip().lower(), (e.degree or "").strip().lower(), end_year)
            if key not in merged:
                merged[key] = {"entry": e, "end_year": end_year, "sources": []}
                order.append(key)
            if r.source and r.source not in merged[key]["sources"]:
                merged[key]["sources"].append(r.source)
    out = []
    for key in order:
        e = merged[key]["entry"]
        out.append(
            EducationEntry(
                institution=e.institution, degree=e.degree,
                field=e.field_of_study,  # raw 'field_of_study' → canonical 'field'
                end_year=merged[key]["end_year"],
                confidence=None, sources=merged[key]["sources"],
            )
        )
    return out


if __name__ == "__main__":
    import json

    from candidate_transformer.model.raw_candidate import (
        RawEducationEntry,
        RawExperienceEntry,
        RawLinks,
        RawLocation,
    )

    exp = RawExperienceEntry(company="Analytical Engines", title="Lead Engineer",
                             start="2020-01", end=None, description="Built engines")
    group = [
        RawCandidate(source="csv", source_record_id="0", name="Ada Lovelace",
                     emails=["ada@x.com"], phones=["+919876543210"]),
        RawCandidate(source="linkedin", source_record_id="li", name="Ada Lovelace",
                     headline="Senior Software Engineer",
                     location=RawLocation(city="London", country="GB"),
                     experience=[exp],
                     education=[RawEducationEntry(institution="University of London",
                                                  degree="B.Sc.", field_of_study="Mathematics",
                                                  end_year=1842)]),
        RawCandidate(source="resume", source_record_id="r", name="Ada Lovelace",
                     emails=["ada.l@work.com"], skills=["Python", "Haskell"],
                     headline="Lead Engineer", years_experience=7.0,
                     llm_provenance={"fields": ["headline", "years_experience"], "skills": ["Haskell"]}),
        RawCandidate(source="github", source_record_id="gh", name="Ada Lovelace",
                     skills=["Python", "C++"], links=RawLinks(github="https://github.com/ada"),
                     location=RawLocation(city="London")),
        RawCandidate(source="ats_json", source_record_id="ats", name="Ada Lovelace",
                     emails=["ada@x.com"], experience=[exp]),
    ]
    profile = resolve_group(group, "email")
    print(json.dumps(profile.model_dump(exclude_none=False), indent=2, ensure_ascii=False))

    def prov(field):
        return [p for p in profile.provenance if p.field == field]

    # candidate_id is a uuid4 string
    assert isinstance(profile.candidate_id, str) and len(profile.candidate_id) == 36

    # full_name: all 5 agree → one provenance entry per agreeing source
    assert profile.full_name == "Ada Lovelace"
    assert {p.source for p in prov("full_name")} == {"csv", "ats_json", "linkedin", "resume", "github"}

    # scalar priority: headline = linkedin (prose priority) over resume's llm headline
    assert profile.headline == "Senior Software Engineer"
    assert {p.source for p in prov("headline")} == {"linkedin"}

    # years_experience only from resume → method tagged 'llm'
    assert profile.years_experience == 7.0
    assert prov("years_experience")[0].method == "llm"

    # location: linkedin + github agree on city; country only linkedin
    assert profile.location.city == "London" and profile.location.country == "GB"
    assert {p.source for p in prov("location.city")} == {"linkedin", "github"}

    # emails unioned; provenance per contributing source (incl. ats_json duplicate-holder)
    assert profile.emails == ["ada@x.com", "ada.l@work.com"]
    assert {p.source for p in prov("emails")} == {"csv", "ats_json", "resume"}

    # links.github from github source (method 'api')
    assert profile.links.github == "https://github.com/ada"
    assert prov("links.github")[0].method == "api"

    # skills union with per-skill sources
    assert [s.name for s in profile.skills] == ["Python", "Haskell", "C++"]
    py = next(s for s in profile.skills if s.name == "Python")
    assert py.sources == ["resume", "github"]

    # experience deduped across linkedin+ats_json (same company/title/start); summary mapped
    assert len(profile.experience) == 1
    e0 = profile.experience[0]
    assert e0.company == "Analytical Engines" and e0.summary == "Built engines"
    assert e0.sources == ["linkedin", "ats_json"]

    # education: field_of_study→field, end_year from extra
    assert len(profile.education) == 1
    ed = profile.education[0]
    assert ed.field == "Mathematics" and ed.end_year == 1842 and ed.sources == ["linkedin"]

    # CONFIDENCE is M7's job: everything left None here
    assert profile.overall_confidence is None
    assert all(p.confidence is None for p in profile.provenance)
    assert all(s.confidence is None for s in profile.skills)
    assert all(x.confidence is None for x in profile.experience)
    assert all(x.confidence is None for x in profile.education)
    # skills/experience/education are NOT in top-level provenance
    assert not any(p.field in ("skills", "experience", "education") for p in profile.provenance)

    # ---- merge_all threads match_method out alongside each profile ----
    # (merge_all re-runs the matcher, so feed it inputs that actually cluster.)
    em = merge_all([
        RawCandidate(source="csv", source_record_id="c1", name="Grace Hopper",
                     emails=["grace@navy.mil"]),
        RawCandidate(source="ats_json", source_record_id="a1", name="Grace Hopper",
                     emails=["grace@navy.mil"]),
    ])
    assert len(em) == 1, em
    prof2, method = em[0]
    assert isinstance(prof2, CanonicalProfile) and method == "email", method
    # a no-email, name+phone-only pair surfaces as a "fallback" group
    fb = merge_all([
        RawCandidate(source="resume", source_record_id="r1", name="Grace Hopper",
                     phones=["+919000012345"]),
        RawCandidate(source="github", source_record_id="g1", name="Grace Hopper",
                     phones=["+919000012345"]),
    ])
    assert len(fb) == 1 and fb[0][1] == "fallback", fb

    print("\nresolver.py self-test passed")
