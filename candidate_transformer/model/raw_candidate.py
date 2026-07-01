"""``RawCandidate`` — one source's pre-merge view of one person.

A ``RawCandidate`` is what a *single* source adapter (CSV row, ATS JSON object,
resume, GitHub profile, LinkedIn mock) yields for *one* person, **before** any
cross-source matching or merging happens. It is deliberately permissive:

- Every field is optional and defaults to ``None`` (scalars) or an empty list
  (collections). Any single source will rarely populate everything.
- Values are *raw*: phone numbers are not yet E.164, dates are free-text,
  country names are not yet ISO-3166. Normalization (Module 1) cleans these up;
  the canonical model (:mod:`candidate_transformer.model.canonical`) holds the
  cleaned result. Keeping the two types distinct prevents accidentally treating
  un-normalized data as canonical.

Nested entries (experience, education) allow extra keys so adapters can stash
source-specific raw fields without losing information before merge.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class RawLocation(BaseModel):
    """Raw, un-normalized location parts as a source reported them."""

    model_config = ConfigDict(extra="allow")

    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None  # raw name/code; normalized to ISO-3166 later


class RawLinks(BaseModel):
    """Raw profile links as a source reported them."""

    model_config = ConfigDict(extra="allow")

    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio: Optional[str] = None
    other: list[str] = Field(default_factory=list)


class RawExperienceEntry(BaseModel):
    """One raw work-experience entry. Dates are free-text at this stage."""

    model_config = ConfigDict(extra="allow")

    title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    start: Optional[str] = None  # raw, e.g. "Jan 2020", "2020"
    end: Optional[str] = None    # raw, e.g. "Present", "March 2023"
    description: Optional[str] = None


class RawEducationEntry(BaseModel):
    """One raw education entry. Dates are free-text at this stage."""

    model_config = ConfigDict(extra="allow")

    institution: Optional[str] = None
    degree: Optional[str] = None
    field_of_study: Optional[str] = None
    start: Optional[str] = None  # raw
    end: Optional[str] = None    # raw


class RawCandidate(BaseModel):
    """A single source's view of one person, prior to merge.

    The ``source`` and ``source_record_id`` fields are bookkeeping so downstream
    matching/merge can trace each raw record back to its origin.
    """

    model_config = ConfigDict(extra="allow")

    # --- provenance bookkeeping (which source this raw record came from) ---
    source: Optional[str] = Field(
        default=None,
        description="Originating source, e.g. 'csv', 'resume', 'github'.",
    )
    source_record_id: Optional[str] = Field(
        default=None,
        description="Source-local identifier for this record, if any.",
    )

    # --- candidate fields (all optional / empty by default) ---
    name: Optional[str] = None
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)  # raw, not yet E.164
    location: Optional[RawLocation] = None
    links: Optional[RawLinks] = None
    headline: Optional[str] = None
    years_experience: Optional[float] = None
    skills: list[str] = Field(default_factory=list)  # raw skill strings
    experience: list[RawExperienceEntry] = Field(default_factory=list)
    education: list[RawEducationEntry] = Field(default_factory=list)
