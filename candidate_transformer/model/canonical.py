"""``CanonicalProfile`` — the merged, normalized output record.

This is the single canonical representation of a person, produced after
extract → normalize → match/merge → confidence. Its field set follows the
assignment's *default output schema* (Assignment.pdf), with three design choices
locked in BUILD_ROADMAP.md and confirmed with the project owner:

1. **Provenance carries confidence.** Each top-level provenance record is a
   :class:`~candidate_transformer.model.field_value.ProvenanceEntry` of
   ``{field, source, method, confidence}`` — confidence lives per-field, not as
   a separate parallel map. (The PDF showed ``{field, source, method}``; we fold
   confidence in.)

2. **Multi-item fields carry embedded per-item provenance.** ``skills``,
   ``experience`` and ``education`` are lists whose items can each originate from
   a *different* source (or be confirmed by several), so a single top-level
   provenance entry can't describe them. Each item therefore carries its own
   ``confidence`` + ``sources[]``, and these three fields are **excluded from the
   top-level ``provenance[]`` array** (no duplication). ``skills`` keeps the
   PDF's ``{name, confidence, sources[]}`` shape; ``experience``/``education``
   extend the PDF item shapes with the same ``{confidence, sources[]}`` pair.

3. **A profile-level ``overall_confidence``** summarizes coverage + correctness
   (sum of populated field confidences / total schema fields — see roadmap).

Values here are already normalized: ``phones`` are E.164, ``location.country`` is
ISO-3166 alpha-2, experience dates are ``YYYY-MM``, education ``end_year`` is an
int. Missing or unparseable values are ``None`` / empty — never guessed (roadmap
+ assignment rule: "unknown values become null, never invented").

The canonical record is never mutated by the projection/config layer; that layer
reshapes a *copy* into whatever the runtime config requests.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from candidate_transformer.model.field_value import ProvenanceEntry


class Location(BaseModel):
    """Normalized location. ``country`` is ISO-3166 alpha-2."""

    model_config = ConfigDict(extra="forbid")

    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None  # ISO-3166 alpha-2, e.g. "US"


class Links(BaseModel):
    """Normalized profile links."""

    model_config = ConfigDict(extra="forbid")

    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio: Optional[str] = None
    other: list[str] = Field(default_factory=list)


class SkillEntry(BaseModel):
    """One canonical skill with its embedded per-item provenance.

    Matches the PDF's ``{name, confidence, sources[]}`` shape. ``sources`` is a
    list because the same skill is often independently asserted by several
    sources; ``confidence`` is the merged confidence for this skill.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., description="Canonical skill name.")
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    sources: list[str] = Field(
        default_factory=list,
        description="Sources that asserted this skill, e.g. ['resume', 'github'].",
    )


class ExperienceEntry(BaseModel):
    """One normalized work-experience entry with embedded per-item provenance.

    PDF fields ``{company, title, start, end, summary}`` (dates ``YYYY-MM``),
    extended with ``{confidence, sources[]}`` per the multi-item-provenance
    design (mirrors :class:`SkillEntry`).
    """

    model_config = ConfigDict(extra="forbid")

    company: Optional[str] = None
    title: Optional[str] = None
    start: Optional[str] = None  # YYYY-MM
    end: Optional[str] = None    # YYYY-MM, or None for "present"
    summary: Optional[str] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    """One normalized education entry with embedded per-item provenance.

    PDF fields ``{institution, degree, field, end_year}``, extended with
    ``{confidence, sources[]}`` per the multi-item-provenance design.
    """

    model_config = ConfigDict(extra="forbid")

    institution: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    end_year: Optional[int] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)


class CanonicalProfile(BaseModel):
    """The merged, normalized profile for one person.

    Field set follows the assignment's default output schema. ``skills``,
    ``experience`` and ``education`` carry their own per-item provenance and are
    intentionally *not* represented in ``provenance`` (which covers the scalar /
    whole fields: ``candidate_id, full_name, emails, phones, location.*,
    links.*, headline, years_experience``).
    """

    model_config = ConfigDict(extra="forbid")

    candidate_id: Optional[str] = None
    full_name: Optional[str] = None
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)  # E.164
    location: Optional[Location] = None
    links: Links = Field(default_factory=Links)
    headline: Optional[str] = None
    years_experience: Optional[float] = None
    skills: list[SkillEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)

    # --- provenance & confidence (per design) ---
    # NB: provenance covers scalar/whole fields only. skills/experience/education
    # carry their provenance embedded per-item and are excluded here.
    provenance: list[ProvenanceEntry] = Field(
        default_factory=list,
        description=(
            "Per-field evidence {field, source, method, confidence} for scalar "
            "fields. Excludes skills/experience/education (embedded per-item)."
        ),
    )
    overall_confidence: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Profile-level confidence: sum(populated field confidences) / "
            "total schema fields. Reflects coverage, not just correctness."
        ),
    )
