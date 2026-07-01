"""Provenance primitives shared across the pipeline.

Two closely related models live here:

- :class:`FieldValue` wraps a single value *together with* where it came from
  and how confident we are in it. Useful inside source adapters and the merge
  resolver, where a value is meaningless without its origin.

- :class:`ProvenanceEntry` is the value-less record that lands in
  ``CanonicalProfile.provenance``. It names *which* field a piece of evidence
  supports, but does not duplicate the value (the value already lives on the
  canonical record). Per our design (BUILD_ROADMAP.md), confidence lives here
  per-field rather than only as a single profile-level aggregate.

The two are intentionally distinct: ``FieldValue`` is an intermediate carrier;
``ProvenanceEntry`` is part of the final output schema.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class FieldValue(BaseModel):
    """A single field value annotated with its origin and confidence.

    Produced by source adapters / normalization and consumed by the merge
    resolver. ``value`` is intentionally untyped (``Any``) because a field
    value may be a string, number, list, or nested object depending on the
    field.
    """

    model_config = ConfigDict(extra="forbid")

    value: Any = Field(..., description="The extracted/normalized value.")
    source: str = Field(
        ..., description="Originating source, e.g. 'csv', 'resume', 'github'."
    )
    method: str = Field(
        ...,
        description=(
            "How the value was obtained, e.g. 'structured', 'regex', "
            "'api', 'llm'. Drives the confidence ladder."
        ),
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence in this value, in [0.0, 1.0].",
    )


class ProvenanceEntry(BaseModel):
    """One provenance record attached to a :class:`CanonicalProfile`.

    Answers: *for the canonical field ``field``, which source produced it, by
    what method, and how confident are we?* The value itself is not repeated
    here — it lives on the canonical profile.
    """

    model_config = ConfigDict(extra="forbid")

    field: str = Field(
        ...,
        description="Dotted canonical field name, e.g. 'email' or 'location.country'.",
    )
    source: str = Field(
        ..., description="Originating source, e.g. 'csv', 'resume', 'github'."
    )
    method: str = Field(
        ...,
        description="How the value was obtained, e.g. 'structured', 'regex', 'api', 'llm'.",
    )
    confidence: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Confidence in this field's value, in [0.0, 1.0]. Left ``None`` by "
            "the merge step (M6) — it is the 'unscored' slot that the confidence "
            "step (M7) fills in before output."
        ),
    )

    @classmethod
    def from_field_value(cls, field: str, fv: FieldValue) -> "ProvenanceEntry":
        """Build a provenance entry for ``field`` from a :class:`FieldValue`."""
        return cls(
            field=field,
            source=fv.source,
            method=fv.method,
            confidence=fv.confidence,
        )
