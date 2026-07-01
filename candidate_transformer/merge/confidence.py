"""Confidence scoring — fill in every confidence number M6 left as ``None``.

M6 (matcher + resolver) chose *values* and built *provenance* but deliberately
left all confidence fields ``None``. This module fills them:

- every ``ProvenanceEntry.confidence`` (scalar / whole-field evidence),
- every per-item ``SkillEntry`` / ``ExperienceEntry`` / ``EducationEntry``
  ``.confidence``,
- the profile-level ``overall_confidence``.

Pipeline order: ``extract → normalize → match/merge → confidence → project``.

The confidence ladder (BUILD_ROADMAP.md — locked):

    structured 0.8–1.0  >  regex 0.6–0.8  >  api 0.5–0.7  >  llm 0.3–0.5
    fuzzy-merge cap: ≤0.5 regardless of field score

Scoring model (chosen + documented here, since the roadmap fixes only the bands):

1. **Base score = band midpoint.** Within a band we use its midpoint — simple
   and defensible. We do *not* invent finer-grained sub-scoring the project never
   specified.
2. **Agreement boost.** If ≥2 sources independently corroborate a field's value
   (``agreement_count >= 2``), we lift the score to the band's **max** instead of
   the midpoint. This is exactly the roadmap's "2+ sources agree → top of band"
   scenario (e.g. structured: 0.9 alone → 1.0 corroborated). One agreeing source
   → plain midpoint.
3. **Fuzzy-merge cap.** If the group was matched via the lower-trust name+phone
   *fallback* path (``match_method == "fallback"``), every confidence on the
   profile is clamped to ``min(value, 0.5)`` — applied **last**, so even an
   otherwise-1.0 corroborated field caps at 0.5, and ``overall_confidence`` is
   computed from the already-capped values.

``match_method`` is a **side-channel** parameter (it is never stored on the
``CanonicalProfile`` — the model stays ``extra="forbid"``); :func:`score_all`
receives it paired with each profile straight from ``resolver.merge_all``.

Per-skill method note (accepted simplification — see PROGRESS.md M6 gap (a)): a
``SkillEntry`` only knows its *source names*, not whether a resume skill came
from Tier-2 regex or Tier-3 llm. We therefore score every ``resume`` skill at the
**regex** band uniformly (``SOURCE_METHOD["resume"] == "regex"``). This slightly
over-credits llm-recovered skills, which we accept rather than thread a per-skill
method through an ``extra="forbid"`` model.
"""

from __future__ import annotations

from candidate_transformer.merge.resolver import SOURCE_METHOD
from candidate_transformer.model.canonical import CanonicalProfile

# The locked ladder, as a quotable constant: method → (band_min, band_max).
METHOD_CONFIDENCE_BANDS: dict[str, tuple[float, float]] = {
    "structured": (0.8, 1.0),
    "regex": (0.6, 0.8),
    "api": (0.5, 0.7),
    "llm": (0.3, 0.5),
}

# Unknown / missing methods fall to the lowest (llm) band — conservative by design.
_DEFAULT_BAND = METHOD_CONFIDENCE_BANDS["llm"]

# Cap applied to every confidence when a group was fuzzy- (name+phone) merged.
FUZZY_MERGE_CAP = 0.5

# Fields that count toward overall_confidence (the fixed denominator set).
# candidate_id is EXCLUDED on purpose: it is a generated surrogate key carrying
# no extraction-trust signal, so it must not dilute a data-confidence metric.
# Each of these contributes its populated-confidence to the numerator (0 if
# unpopulated) and always counts 1 toward the denominator → coverage penalty.
OVERALL_FIELDS: tuple[str, ...] = (
    "full_name",
    "emails",
    "phones",
    "location.city",
    "location.country",
    "links",
    "headline",
    "years_experience",
    "skills",
    "experience",
    "education",
)


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def score_field_confidence(method: str, agreement_count: int) -> float:
    """Confidence for one field given its extraction ``method`` and how many
    independent sources agree on the value.

    Base = band midpoint; ``agreement_count >= 2`` lifts to the band max.
    """
    lo, hi = METHOD_CONFIDENCE_BANDS.get(method, _DEFAULT_BAND)
    midpoint = (lo + hi) / 2.0
    score = hi if agreement_count >= 2 else midpoint
    return _clamp(score)


def _best_method(sources: list[str]) -> str:
    """The highest-band method among ``sources`` (per the ladder).

    e.g. sources=['csv','resume'] → 'structured' (csv) outranks 'regex' (resume).
    Empty / all-unknown → 'llm' (the conservative default band).
    """
    if not sources:
        return "llm"
    best_method = "llm"
    best_hi = -1.0
    for src in sources:
        method = SOURCE_METHOD.get(src, "llm")
        hi = METHOD_CONFIDENCE_BANDS.get(method, _DEFAULT_BAND)[1]
        if hi > best_hi:
            best_hi, best_method = hi, method
    return best_method


def _score_items(items) -> None:
    """Set ``.confidence`` on each multi-item entry (skill/experience/education)
    from its ``sources`` list: method = best band among sources, agreement =
    number of sources."""
    for item in items:
        sources = item.sources or []
        method = _best_method(sources)
        item.confidence = score_field_confidence(method, len(sources))


def _max_prov(profile: CanonicalProfile, field: str) -> float | None:
    """Max provenance confidence for an exact field name, or None if no entry."""
    vals = [p.confidence for p in profile.provenance if p.field == field and p.confidence is not None]
    return max(vals) if vals else None


def _max_prov_prefix(profile: CanonicalProfile, prefix: str) -> float | None:
    """Max provenance confidence across all fields starting with ``prefix`` (used
    to collapse links.linkedin/github/portfolio/other into one 'links' field)."""
    vals = [
        p.confidence
        for p in profile.provenance
        if p.field.startswith(prefix) and p.confidence is not None
    ]
    return max(vals) if vals else None


def _mean_item_conf(items) -> float | None:
    confs = [i.confidence for i in items if i.confidence is not None]
    return sum(confs) / len(confs) if confs else None


def _overall_confidence(profile: CanonicalProfile) -> float:
    """sum(populated field confidences) / total schema fields (coverage-aware).

    Denominator = len(OVERALL_FIELDS) always (unpopulated fields contribute 0 to
    the numerator but still count in the denominator → thin profiles score low).
    """
    numerator = 0.0
    for field in OVERALL_FIELDS:
        if field == "full_name":
            c = _max_prov(profile, "full_name") if profile.full_name else None
        elif field == "emails":
            c = _max_prov(profile, "emails") if profile.emails else None
        elif field == "phones":
            c = _max_prov(profile, "phones") if profile.phones else None
        elif field == "location.city":
            populated = profile.location is not None and bool(profile.location.city)
            c = _max_prov(profile, "location.city") if populated else None
        elif field == "location.country":
            populated = profile.location is not None and bool(profile.location.country)
            c = _max_prov(profile, "location.country") if populated else None
        elif field == "links":
            lk = profile.links
            populated = bool(lk and (lk.linkedin or lk.github or lk.portfolio or lk.other))
            c = _max_prov_prefix(profile, "links.") if populated else None
        elif field == "headline":
            c = _max_prov(profile, "headline") if profile.headline else None
        elif field == "years_experience":
            c = _max_prov(profile, "years_experience") if profile.years_experience is not None else None
        elif field == "skills":
            c = _mean_item_conf(profile.skills) if profile.skills else None
        elif field == "experience":
            c = _mean_item_conf(profile.experience) if profile.experience else None
        elif field == "education":
            c = _mean_item_conf(profile.education) if profile.education else None
        else:  # pragma: no cover - OVERALL_FIELDS is fixed
            c = None
        numerator += c if c is not None else 0.0
    return _clamp(numerator / len(OVERALL_FIELDS))


def score_profile(profile: CanonicalProfile, match_method: str) -> CanonicalProfile:
    """Populate every confidence on ``profile`` in place and return it.

    ``match_method`` ("email" | "fallback") is the side-channel bit from the
    matcher (never stored on the profile). Mutates and returns the same instance.
    """
    # --- scalar / whole-field provenance: group by field, agreement = count ---
    by_field: dict[str, int] = {}
    for p in profile.provenance:
        by_field[p.field] = by_field.get(p.field, 0) + 1
    for p in profile.provenance:
        p.confidence = score_field_confidence(p.method, by_field[p.field])

    # --- per-item multi-value fields ---
    _score_items(profile.skills)
    _score_items(profile.experience)
    _score_items(profile.education)

    # --- fuzzy-merge cap LAST, before computing overall ---
    if match_method == "fallback":
        for p in profile.provenance:
            if p.confidence is not None:
                p.confidence = min(p.confidence, FUZZY_MERGE_CAP)
        for item in (*profile.skills, *profile.experience, *profile.education):
            if item.confidence is not None:
                item.confidence = min(item.confidence, FUZZY_MERGE_CAP)

    # --- overall_confidence from the (possibly capped) field confidences ---
    profile.overall_confidence = _overall_confidence(profile)
    return profile


def score_all(
    profiles_with_match_method: list[tuple[CanonicalProfile, str]],
) -> list[CanonicalProfile]:
    """Score every ``(profile, match_method)`` pair (M9 feeds this from
    ``resolver.merge_all``)."""
    return [score_profile(profile, method) for profile, method in profiles_with_match_method]


if __name__ == "__main__":
    from pathlib import Path

    from candidate_transformer.model.canonical import (
        EducationEntry,
        ExperienceEntry,
        Links,
        Location,
        SkillEntry,
    )
    from candidate_transformer.model.field_value import ProvenanceEntry

    # --- score_field_confidence ladder behavior ---
    assert score_field_confidence("structured", 1) == 0.9, "structured midpoint"
    assert score_field_confidence("structured", 2) == 1.0, "structured corroborated → band max"
    llm1 = score_field_confidence("llm", 1)
    assert 0.3 < llm1 < 0.5, llm1  # llm single source sits strictly inside its band (0.4)
    assert score_field_confidence("regex", 1) == 0.7 and score_field_confidence("regex", 3) == 0.8
    assert score_field_confidence("api", 1) == 0.6 and score_field_confidence("api", 2) == 0.7
    print("ladder OK")

    # --- fuzzy-merge cap: structured fields that would score high are clamped ≤0.5 ---
    capped = CanonicalProfile(
        candidate_id="x",
        full_name="Capped Person",
        emails=["a@b.com"],
        skills=[SkillEntry(name="Python", sources=["csv", "ats_json"])],
        provenance=[
            ProvenanceEntry(field="full_name", source="csv", method="structured"),
            ProvenanceEntry(field="full_name", source="ats_json", method="structured"),
            ProvenanceEntry(field="emails", source="csv", method="structured"),
        ],
    )
    score_profile(capped, "fallback")
    assert all(p.confidence is not None and p.confidence <= 0.5 for p in capped.provenance), \
        [p.confidence for p in capped.provenance]
    assert all(s.confidence is not None and s.confidence <= 0.5 for s in capped.skills)
    assert capped.overall_confidence <= 0.5, capped.overall_confidence
    # sanity: the SAME corroborated field via "email" would have scored 1.0
    not_capped = CanonicalProfile(
        candidate_id="y", full_name="Capped Person", emails=["a@b.com"],
        provenance=[
            ProvenanceEntry(field="full_name", source="csv", method="structured"),
            ProvenanceEntry(field="full_name", source="ats_json", method="structured"),
        ],
    )
    score_profile(not_capped, "email")
    assert next(p.confidence for p in not_capped.provenance) == 1.0
    print("fuzzy-merge cap OK")

    # --- coverage penalty: sparse (few fields) < rich (many fields), even when
    #     the sparse profile's few populated fields are individually high. ---
    sparse = CanonicalProfile(
        candidate_id="s",
        full_name="Sparse One",       # structured, single source → 0.9
        emails=["s@x.com"],           # structured, single source → 0.9
        provenance=[
            ProvenanceEntry(field="full_name", source="csv", method="structured"),
            ProvenanceEntry(field="emails", source="csv", method="structured"),
        ],
    )
    rich = CanonicalProfile(
        candidate_id="r",
        full_name="Rich One",
        emails=["r@x.com"],
        phones=["+919876543210"],
        location=Location(city="London", country="GB"),
        links=Links(github="https://github.com/r"),
        headline="Engineer",
        years_experience=8.0,
        skills=[SkillEntry(name="Python", sources=["csv", "github"])],
        experience=[ExperienceEntry(company="ACME", title="Dev", sources=["linkedin"])],
        education=[EducationEntry(institution="MIT", end_year=2015, sources=["linkedin"])],
        provenance=[
            ProvenanceEntry(field="full_name", source="csv", method="structured"),
            ProvenanceEntry(field="emails", source="csv", method="structured"),
            ProvenanceEntry(field="phones", source="csv", method="structured"),
            ProvenanceEntry(field="location.city", source="csv", method="structured"),
            ProvenanceEntry(field="location.country", source="csv", method="structured"),
            ProvenanceEntry(field="links.github", source="github", method="api"),
            ProvenanceEntry(field="headline", source="linkedin", method="structured"),
            ProvenanceEntry(field="years_experience", source="linkedin", method="structured"),
        ],
    )
    score_profile(sparse, "email")
    score_profile(rich, "email")
    # sparse's two fields are individually high (0.9) ...
    assert all(p.confidence == 0.9 for p in sparse.provenance)
    # ... yet its overall is much lower than rich's, purely from coverage.
    assert sparse.overall_confidence < rich.overall_confidence, \
        (sparse.overall_confidence, rich.overall_confidence)
    print(f"coverage penalty OK (sparse={sparse.overall_confidence:.3f} "
          f"< rich={rich.overall_confidence:.3f})")

    # --- full pipeline smoke on the real M2–M6 fixtures: NO None confidence anywhere ---
    from candidate_transformer.merge.resolver import merge_all
    from candidate_transformer.sources.ats_json_source import ATSJsonSource
    from candidate_transformer.sources.csv_source import CSVSource
    from candidate_transformer.sources.github_source import GitHubSource
    from candidate_transformer.sources.linkedin_mock_source import LinkedInMockSource
    from candidate_transformer.sources.resume_source import ResumeSource

    data = Path(__file__).resolve().parents[1] / "sample_data"
    raw: list = []
    raw += CSVSource().parse(str(data / "sample_recruiter.csv"))
    raw += ATSJsonSource().parse(str(data / "sample_ats.json"))
    raw += ResumeSource(use_llm=True, llm_cached_responses_dir=str(data / "llm_fixtures")).parse(
        str(data / "sample_resume_clean.pdf"))
    raw += ResumeSource(use_llm=True, llm_cached_responses_dir=str(data / "llm_fixtures")).parse(
        str(data / "sample_resume_messy.docx"))
    raw += GitHubSource(use_fixture=True, fixture_dir=str(data / "github_fixtures")).parse(
        str(data / "sample_github_usernames.txt"))
    raw += LinkedInMockSource().parse(str(data / "sample_linkedin.json"))

    profiles = score_all(merge_all(raw))
    assert profiles, "expected at least one profile"
    for prof in profiles:
        assert prof.overall_confidence is not None
        assert all(p.confidence is not None for p in prof.provenance)
        assert all(s.confidence is not None for s in prof.skills)
        assert all(e.confidence is not None for e in prof.experience)
        assert all(e.confidence is not None for e in prof.education)
    print(f"pipeline smoke OK ({len(raw)} raw → {len(profiles)} scored profiles, "
          "zero None confidences)")

    print("\nconfidence.py self-test passed")
