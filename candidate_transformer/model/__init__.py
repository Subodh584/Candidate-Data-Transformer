"""Core data models.

- ``field_value``: ``FieldValue`` + ``ProvenanceEntry`` (provenance metadata)
- ``raw_candidate``: ``RawCandidate`` — one source's pre-merge view of a person
- ``canonical``: ``CanonicalProfile`` — the merged, normalized output record
"""

from candidate_transformer.model.field_value import FieldValue, ProvenanceEntry
from candidate_transformer.model.raw_candidate import (
    RawCandidate,
    RawLocation,
    RawLinks,
    RawExperienceEntry,
    RawEducationEntry,
)
from candidate_transformer.model.canonical import (
    CanonicalProfile,
    Location,
    Links,
    SkillEntry,
    ExperienceEntry,
    EducationEntry,
)

__all__ = [
    "FieldValue",
    "ProvenanceEntry",
    "RawCandidate",
    "RawLocation",
    "RawLinks",
    "RawExperienceEntry",
    "RawEducationEntry",
    "CanonicalProfile",
    "Location",
    "Links",
    "SkillEntry",
    "ExperienceEntry",
    "EducationEntry",
]
