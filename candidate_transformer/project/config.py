"""Runtime projection config — parse + represent the "configurable output" twist.

This lives in ``project/`` (NOT ``model/``): it describes *how to reshape* a
canonical profile for output, and is deliberately a separate type hierarchy from
the canonical/raw data models. The config can (per Assignment.pdf):

- select a subset of fields to include,
- rename / remap a field from a canonical path (the ``from`` key),
- set per-field output normalization (``E164``, ``canonical``, ``YYYY-MM``),
- toggle confidence and provenance on/off,
- choose what to do on a missing value (``null`` | ``omit`` | ``error``).

A malformed config is a **startup/setup failure**: ``load_config`` raises
:class:`ConfigError` loudly rather than degrading silently (a bad config should
never silently produce a wrong-shaped output).
"""

from __future__ import annotations

import json
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ConfigError(Exception):
    """Raised when a projection config file is missing-shaped or invalid JSON."""


class FieldSpec(BaseModel):
    """One output field in a projection config.

    ``path`` is the output key. ``from_`` (JSON key ``"from"``) is the canonical
    source path it reads from (defaults to ``path`` when omitted). ``type`` is the
    declared output type used by the validator. ``normalize`` is an *output-shape*
    hint applied after extraction (never re-derivation — see projector docs).
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    path: str = Field(..., description="Output key name (required).")
    from_: Optional[str] = Field(
        default=None,
        alias="from",
        description="Canonical source path; defaults to `path` if omitted.",
    )
    type: Optional[str] = Field(
        default=None,
        description="Declared output type for validation: string | number | "
        "boolean | string[] | number[] | object | object[].",
    )
    required: bool = Field(default=False)
    normalize: Optional[str] = Field(
        default=None, description="Output-shape hint: E164 | canonical | YYYY-MM."
    )


class ProjectionConfig(BaseModel):
    """A full runtime projection config."""

    model_config = ConfigDict(extra="forbid")

    fields: list[FieldSpec]
    include_confidence: bool = False
    include_provenance: bool = False
    on_missing: Literal["null", "omit", "error"] = "null"


def load_config(path: str) -> ProjectionConfig:
    """Read + validate a JSON projection config file.

    Raises :class:`ConfigError` on malformed JSON or schema violation (a clear,
    loud, fail-at-startup error). A missing file raises ``FileNotFoundError``
    (also a loud setup failure, per the established error contract).
    """
    with open(path, encoding="utf-8") as fh:
        raw_text = fh.read()
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config {path!r} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config {path!r} must be a JSON object, got {type(data).__name__}")
    try:
        return ProjectionConfig(**data)
    except ValidationError as exc:
        raise ConfigError(f"config {path!r} does not match the projection schema:\n{exc}") from exc


# --- default (full) config -------------------------------------------------
#
# MAINTENANCE NOTE: this list is hardcoded and must be kept in sync with
# CanonicalProfile in model/canonical.py. It lists the canonical *data* fields
# only. The two meta fields — `provenance` (the array) and `overall_confidence`
# — are intentionally NOT field entries: in the projected output they are
# surfaced via the include_provenance (inline per-field) and include_confidence
# (top-level overall_confidence) toggles respectively, not as projected data
# fields. If a field is added to CanonicalProfile, add it here too.
CANONICAL_DEFAULT_FIELDS: list[tuple[str, str]] = [
    ("candidate_id", "string"),
    ("full_name", "string"),
    ("emails", "string[]"),
    ("phones", "string[]"),
    ("location", "object"),
    ("links", "object"),
    ("headline", "string"),
    ("years_experience", "number"),
    ("skills", "object[]"),
    ("experience", "object[]"),
    ("education", "object[]"),
]


def default_config() -> ProjectionConfig:
    """The config used when no ``--config`` is given: the full default schema with
    confidence + provenance on and ``on_missing="null"`` (honest-empty)."""
    return ProjectionConfig(
        fields=[FieldSpec(path=name, type=typ) for name, typ in CANONICAL_DEFAULT_FIELDS],
        include_confidence=True,
        include_provenance=True,
        on_missing="null",
    )


if __name__ == "__main__":
    import tempfile
    from pathlib import Path

    # default config: all 11 data fields, both toggles on
    dc = default_config()
    assert [f.path for f in dc.fields] == [n for n, _ in CANONICAL_DEFAULT_FIELDS]
    assert dc.include_confidence and dc.include_provenance and dc.on_missing == "null"
    assert "provenance" not in [f.path for f in dc.fields]  # meta, not a data field
    print("default_config OK")

    # the PDF example config round-trips, incl. the "from" alias
    example = {
        "fields": [
            {"path": "full_name", "type": "string", "required": True},
            {"path": "primary_email", "from": "emails[0]", "type": "string", "required": True},
            {"path": "phone", "from": "phones[0]", "type": "string", "normalize": "E164"},
            {"path": "skills", "from": "skills[].name", "type": "string[]", "normalize": "canonical"},
        ],
        "include_confidence": True,
        "on_missing": "null",
    }
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "cfg.json"
        p.write_text(json.dumps(example), encoding="utf-8")
        cfg = load_config(str(p))
    assert cfg.fields[1].path == "primary_email" and cfg.fields[1].from_ == "emails[0]"
    assert cfg.fields[2].normalize == "E164"
    assert cfg.include_confidence is True and cfg.include_provenance is False
    assert cfg.on_missing == "null"
    # by-alias dump re-emits "from"
    assert cfg.fields[1].model_dump(by_alias=True)["from"] == "emails[0]"
    print("load_config OK")

    # malformed JSON -> ConfigError
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad.json"
        p.write_text("{not json", encoding="utf-8")
        try:
            load_config(str(p))
            assert False, "expected ConfigError"
        except ConfigError as e:
            assert "valid JSON" in str(e)

    # schema violation (missing required 'path') -> ConfigError
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad2.json"
        p.write_text(json.dumps({"fields": [{"type": "string"}]}), encoding="utf-8")
        try:
            load_config(str(p))
            assert False, "expected ConfigError"
        except ConfigError as e:
            assert "projection schema" in str(e)

    # unknown top-level key -> ConfigError (extra='forbid')
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad3.json"
        p.write_text(json.dumps({"fields": [], "bogus": 1}), encoding="utf-8")
        try:
            load_config(str(p))
            assert False, "expected ConfigError"
        except ConfigError:
            pass
    print("config error paths OK")

    print("\nconfig.py self-test passed")
