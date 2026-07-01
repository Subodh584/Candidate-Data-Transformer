"""Validate a projected output dict against the requested (config) schema.

The assignment requires the projection result to be *validated against the
requested schema* before it is returned. This is the last gate of the
``... → project → validate`` pipeline. It checks two things per configured field:

1. **Required presence** — a ``required`` field must be present and non-null
   (and non-empty for list types). Under ``on_missing="omit"`` a required field
   that got dropped is a violation; under ``"null"`` a required field that is
   null is a violation. (Projector only *raises* eagerly for the
   ``error``+``required`` combo; everything else is caught here.)
2. **Declared type** — if a field declares a ``type``, the projected value must
   match it. The check unwraps confidence/provenance wrappers first, so the
   declared type describes the *underlying value*, not the wrapper.

Like a schema check, this is **read-only**: it inspects the output dict and the
config, never the canonical profile, and mutates nothing.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_ABSENT = object()  # sentinel: key not present in output at all

_WRAPPER_KEYS = {"value", "confidence", "provenance"}


class SchemaValidationError(Exception):
    """Raised by :func:`validate_or_raise` when the output violates the schema.

    Carries the full list of human-readable error messages on ``.errors``.
    """

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("output failed schema validation:\n- " + "\n- ".join(errors))


def _is_wrapper(v: Any) -> bool:
    return isinstance(v, dict) and "value" in v and set(v.keys()) <= _WRAPPER_KEYS


def _unwrap(value: Any) -> Any:
    """Strip confidence/provenance wrappers to expose the underlying value.

    ``{"value": x, "confidence": ...}`` -> ``x``; a list of such wrappers ->
    list of their values. Anything else is returned unchanged.
    """
    if _is_wrapper(value):
        return value["value"]
    if isinstance(value, list) and value and all(_is_wrapper(e) for e in value):
        return [e["value"] for e in value]
    return value


def _check_type(value: Any, declared: str) -> bool:
    """Does ``value`` (already unwrapped) match the declared type? ``None`` is
    always allowed (null is a legal value; presence/required is checked
    separately). Unknown declared types -> warn + accept."""
    if value is None:
        return True
    if declared == "string":
        return isinstance(value, str)
    if declared == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if declared == "boolean":
        return isinstance(value, bool)
    if declared == "string[]":
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if declared == "number[]":
        return isinstance(value, list) and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in value
        )
    if declared == "object":
        return isinstance(value, dict)
    if declared == "object[]":
        return isinstance(value, list) and all(isinstance(x, dict) for x in value)
    logger.warning("unknown declared type %r — skipping type check", declared)
    return True


def validate(output: dict, config) -> list[str]:
    """Return a list of schema-violation messages (empty == valid).

    Validates each configured field's required-ness and declared type. Extra
    keys in ``output`` (e.g. the injected ``overall_confidence``) are ignored.
    """
    errors: list[str] = []
    for spec in config.fields:
        key = spec.path
        raw = output.get(key, _ABSENT)

        if spec.required:
            if raw is _ABSENT:
                errors.append(f"required field {key!r} is missing from the output")
                continue
            unwrapped = _unwrap(raw)
            if unwrapped is None or unwrapped == []:
                errors.append(f"required field {key!r} is null/empty")

        if raw is not _ABSENT and spec.type:
            unwrapped = _unwrap(raw)
            if not _check_type(unwrapped, spec.type):
                got = type(unwrapped).__name__
                errors.append(
                    f"field {key!r} expected type {spec.type!r}, got {got} ({unwrapped!r})"
                )
    return errors


def validate_or_raise(output: dict, config) -> dict:
    """Validate and return ``output`` unchanged, or raise
    :class:`SchemaValidationError` listing every problem."""
    errors = validate(output, config)
    if errors:
        raise SchemaValidationError(errors)
    return output


if __name__ == "__main__":
    from candidate_transformer.project.config import FieldSpec, ProjectionConfig

    # ---- valid: plain values matching declared types ----
    cfg = ProjectionConfig(
        fields=[
            FieldSpec(path="full_name", type="string", required=True),
            FieldSpec(path="emails", type="string[]"),
            FieldSpec(path="years_experience", type="number"),
        ],
        on_missing="null",
    )
    ok = {"full_name": "Ada", "emails": ["a@b.com"], "years_experience": 7.0}
    assert validate(ok, cfg) == []
    assert validate_or_raise(ok, cfg) is ok
    print("valid output OK")

    # ---- unwrapping: wrapped values are validated by their underlying value ----
    wrapped = {
        "full_name": {"value": "Ada", "confidence": 1.0},
        "emails": {"value": ["a@b.com"], "confidence": 0.9, "provenance": []},
        "years_experience": {"value": 7.0, "confidence": 0.4},
    }
    assert validate(wrapped, cfg) == [], validate(wrapped, cfg)
    # list-of-wrappers (skills[].name with include_confidence) unwraps to string[]
    scfg = ProjectionConfig(fields=[FieldSpec(path="skills", type="string[]")])
    skills_out = {"skills": [{"value": "Python", "confidence": 0.7}, {"value": "Go", "confidence": 0.6}]}
    assert validate(skills_out, scfg) == []
    print("unwrapping OK")

    # ---- required violations ----
    missing = {"emails": ["a@b.com"]}  # full_name (required) absent
    errs = validate(missing, cfg)
    assert any("missing" in e and "full_name" in e for e in errs), errs

    nulled = {"full_name": None, "emails": []}
    errs = validate(nulled, cfg)
    assert any("null/empty" in e and "full_name" in e for e in errs), errs
    print("required violations OK")

    # ---- type violations ----
    badtype = {"full_name": 123, "years_experience": "seven"}
    errs = validate(badtype, cfg)
    assert any("full_name" in e and "string" in e for e in errs), errs
    assert any("years_experience" in e and "number" in e for e in errs), errs
    # number must reject bool
    assert _check_type(True, "number") is False
    print("type violations OK")

    # ---- validate_or_raise raises with the full list ----
    try:
        validate_or_raise(badtype, cfg)
        assert False, "expected SchemaValidationError"
    except SchemaValidationError as e:
        assert len(e.errors) >= 2
    print("validate_or_raise OK")

    # ---- end-to-end: project a real profile, then validate the projection ----
    from candidate_transformer.model.canonical import CanonicalProfile, SkillEntry
    from candidate_transformer.model.field_value import ProvenanceEntry
    from candidate_transformer.project.config import default_config
    from candidate_transformer.project.projector import project

    prof = CanonicalProfile(
        candidate_id="c1", full_name="Grace Hopper", emails=["grace@navy.mil"],
        skills=[SkillEntry(name="COBOL", confidence=0.9, sources=["resume"])],
        provenance=[
            ProvenanceEntry(field="full_name", source="csv", method="structured", confidence=0.9),
            ProvenanceEntry(field="emails", source="csv", method="structured", confidence=0.9),
        ],
        overall_confidence=0.5,
    )
    assert validate(project(prof, default_config()), default_config()) == []
    print("end-to-end project+validate OK")

    print("\nvalidator.py self-test passed")
