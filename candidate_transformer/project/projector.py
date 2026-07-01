"""Projection — turn a (read-only) ``CanonicalProfile`` into the config's shape.

🚫 **The canonical record is read-only here.** Every function reads from a
``CanonicalProfile`` or works on the plain-dict copy from ``profile.model_dump()``
— nothing ever writes back to the profile object. There is no ``.field = ...``,
no ``.append()`` on a profile field, and the dict we mutate is a fresh
``model_dump()`` copy that does not alias the model.

Layering of "normalize": ingest-time normalization (M1, baked into the canonical
values) already produced E.164 phones, canonical skill names, ``YYYY-MM`` dates,
ISO country codes. The config's per-field ``normalize`` is a **purely cosmetic
output-shape** step applied *after* extraction — it reformats an
already-normalized value, never re-derives it. See :data:`NORMALIZE_OVERRIDES`.

Output model: each projected field is either the plain value (when both
confidence and provenance are off) or a ``{"value", "confidence", "provenance"}``
wrapper carrying only the requested extras. Multi-item fields
(skills/experience/education) carry their provenance embedded per item, so they
are handled specially (see :func:`_build_multi`).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from candidate_transformer.model.canonical import CanonicalProfile

logger = logging.getLogger(__name__)

# Canonical multi-item fields: their provenance lives embedded per-item
# (``sources[]`` + per-item ``confidence``), not in the top-level provenance[].
MULTI_ITEM_FIELDS = {"skills", "experience", "education"}

# Sentinel returned by project_field to mean "drop this output key entirely".
# We use a sentinel rather than None because None is a *legitimate* projected
# value under on_missing="null" (the spec's "return None to omit" would collide
# with a real null value — this disambiguates).  [documented deviation]
_OMIT = object()


class MissingRequiredFieldError(Exception):
    """Raised by the projector when a required field is missing and
    ``on_missing == "error"``."""

    def __init__(self, path: str):
        self.path = path
        super().__init__(f"required field {path!r} is missing and on_missing='error'")


# --------------------------------------------------------------- path resolution
def _parse_path(path: str) -> list[dict]:
    """Tokenize a path into segments. Each token: plain / index / map.

    e.g. ``"skills[].name"`` -> [map skills, plain name];
    ``"emails[0]"`` -> [index emails 0]; ``"location.country"`` -> [plain, plain].
    """
    tokens: list[dict] = []
    for seg in path.split("."):
        if seg.endswith("[]"):
            tokens.append({"key": seg[:-2], "kind": "map"})
            continue
        m = re.match(r"^(.+)\[(\d+)\]$", seg)
        if m:
            tokens.append({"key": m.group(1), "kind": "index", "index": int(m.group(2))})
        else:
            tokens.append({"key": seg, "kind": "plain"})
    return tokens


def _apply(value: Any, tokens: list[dict]) -> Any:
    if not tokens:
        return value
    tok, rest = tokens[0], tokens[1:]
    if value is None:
        # nothing to descend into; a pending map yields [] (empty list result)
        return [] if tok["kind"] == "map" else None
    if not isinstance(value, dict):
        return None
    sub = value.get(tok["key"])
    if tok["kind"] == "plain":
        return _apply(sub, rest)
    if tok["kind"] == "index":
        if isinstance(sub, list) and 0 <= tok["index"] < len(sub):
            return _apply(sub[tok["index"]], rest)
        return None  # out of range / not a list == missing value, not an error
    # map
    if not isinstance(sub, list):
        return []
    return [_apply(item, rest) for item in sub]


def resolve_path(profile_dict: dict, path: str) -> Any:
    """Resolve a config source path against a profile dict (from ``model_dump()``).

    Plain / dotted / ``[i]`` index / ``[]`` list-map access; any missing step ->
    ``None`` (or ``[]`` for a list-map over a missing/empty list). Never raises,
    never guesses.
    """
    return _apply(profile_dict, _parse_path(path))


def _path_root(path: str) -> str:
    """The first key in a path: ``"skills[].name"`` -> ``"skills"``."""
    return path.split(".")[0].split("[")[0]


def _provenance_field(source_path: str) -> str:
    """The canonical field name a (scalar/list) source path maps to, for
    provenance lookup: ``"emails[0]"`` -> ``"emails"``;
    ``"location.country"`` -> ``"location.country"``."""
    return re.sub(r"\[\d*\]", "", source_path)


# ------------------------------------------------------- output normalization
def _norm_e164(value: Any) -> Any:
    # Canonical phones are already E.164 (ingest-time, locked policy). Pass-through;
    # implemented for config-completeness and to document the layering.
    return value


def _norm_canonical(value: Any) -> Any:
    # Canonical skill names are already canonical at ingest. If a path returned
    # full SkillEntry dicts instead of names, flatten to names (defensive).
    if isinstance(value, list):
        return [v["name"] if isinstance(v, dict) and "name" in v else v for v in value]
    if isinstance(value, dict) and "name" in value:
        return value["name"]
    return value


def _norm_yyyymm(value: Any) -> Any:
    # Dates are already YYYY-MM at ingest. Pass-through.
    return value


NORMALIZE_OVERRIDES = {
    "E164": _norm_e164,
    "canonical": _norm_canonical,
    "YYYY-MM": _norm_yyyymm,
}


def apply_normalize(value: Any, key: str | None) -> Any:
    """Apply a named output-shape transform. Unknown key -> warn + pass through."""
    if not key:
        return value
    fn = NORMALIZE_OVERRIDES.get(key)
    if fn is None:
        logger.warning("unknown normalize hint %r — passing value through unchanged", key)
        return value
    return fn(value)


# ------------------------------------------------- confidence / provenance lookup
def get_confidence_for(profile: CanonicalProfile, path: str) -> float | None:
    """Max provenance confidence for the canonical field a (scalar/list) path
    maps to. Composite object fields (location/links) aggregate over their
    sub-fields. Multi-item fields (skills/...) -> ``None`` (handled per item)."""
    if _path_root(path) in MULTI_ITEM_FIELDS:
        return None
    field = _provenance_field(path)
    confs = [p.confidence for p in profile.provenance if p.field == field and p.confidence is not None]
    if not confs:  # composite object: aggregate sub-field entries (e.g. "location.*")
        confs = [
            p.confidence
            for p in profile.provenance
            if p.field.startswith(field + ".") and p.confidence is not None
        ]
    return max(confs) if confs else None


def get_provenance_for(profile: CanonicalProfile, path: str) -> list[dict] | None:
    """ProvenanceEntry dicts for the canonical field a (scalar/list) path maps to
    (composite objects aggregate sub-fields). Multi-item fields -> ``None``."""
    if _path_root(path) in MULTI_ITEM_FIELDS:
        return None
    field = _provenance_field(path)
    entries = [p for p in profile.provenance if p.field == field]
    if not entries:
        entries = [p for p in profile.provenance if p.field.startswith(field + ".")]
    return [p.model_dump() for p in entries] if entries else None


# -------------------------------------------------------------- field projection
def _build_simple(
    profile: CanonicalProfile, source_path: str, value: Any,
    include_confidence: bool, include_provenance: bool,
) -> Any:
    if not include_confidence and not include_provenance:
        return value
    entry: dict = {"value": value}
    if include_confidence:
        entry["confidence"] = get_confidence_for(profile, source_path)
    if include_provenance:
        entry["provenance"] = get_provenance_for(profile, source_path)
    return entry


def _build_multi(
    profile_dict: dict, source_path: str, value: Any,
    include_confidence: bool, include_provenance: bool,
) -> Any:
    """Project a multi-item field. Items already carry embedded ``confidence`` +
    ``sources``, so when extras are off we return the resolved value untouched.

    - resolved elements are **full item dicts** (path was e.g. ``"skills"``):
      return them, dropping ``confidence`` / ``sources`` keys not requested.
    - resolved elements are **scalars** (path was e.g. ``"skills[].name"``): wrap
      each as ``{"value", "confidence", "provenance"}`` using the aligned
      canonical item's embedded confidence + sources.
    """
    if not include_confidence and not include_provenance:
        return value
    if not isinstance(value, list) or not value:
        return value if isinstance(value, list) else value

    if all(isinstance(e, dict) for e in value):
        out = []
        for e in value:
            item = dict(e)  # copy — never alias back into the dump
            if not include_confidence:
                item.pop("confidence", None)
            if not include_provenance:
                item.pop("sources", None)
            out.append(item)
        return out

    # scalar elements: align by index with the canonical items for their extras
    items = profile_dict.get(_path_root(source_path)) or []
    out = []
    for idx, elem in enumerate(value):
        item = items[idx] if idx < len(items) and isinstance(items[idx], dict) else {}
        entry: dict = {"value": elem}
        if include_confidence:
            entry["confidence"] = item.get("confidence")
        if include_provenance:
            entry["provenance"] = item.get("sources")
        out.append(entry)
    return out


def project_field(
    profile: CanonicalProfile,
    profile_dict: dict,
    field_cfg: dict,
    include_confidence: bool,
    include_provenance: bool,
    on_missing: str,
) -> Any:
    """Project one configured field. Returns the value to assign to the output
    key, or the :data:`_OMIT` sentinel to drop the key entirely."""
    out_path = field_cfg["path"]
    source_path = field_cfg.get("from") or out_path

    value = resolve_path(profile_dict, source_path)
    value = apply_normalize(value, field_cfg.get("normalize"))

    is_missing = value is None or (isinstance(value, list) and len(value) == 0)
    if is_missing:
        if on_missing == "error" and field_cfg.get("required"):
            raise MissingRequiredFieldError(out_path)
        if on_missing == "omit":
            return _OMIT
        # on_missing == "null": fall through, keep value (None or [])

    if _path_root(source_path) in MULTI_ITEM_FIELDS:
        return _build_multi(profile_dict, source_path, value, include_confidence, include_provenance)
    return _build_simple(profile, source_path, value, include_confidence, include_provenance)


def project(profile: CanonicalProfile, config) -> dict:
    """Project a fully-scored ``CanonicalProfile`` into the config's output shape.

    Reads only — works from ``profile.model_dump()`` and the live profile's
    provenance (read). Returns a fresh dict; the profile is never mutated.

    When ``include_confidence`` is on, the profile-level ``overall_confidence`` is
    surfaced as a top-level key (the canonical schema's profile-level metric;
    per-field confidence is inlined separately). This is how the meta fields
    `provenance`/`overall_confidence` reach the output without being data fields.
    """
    profile_dict = profile.model_dump()
    output: dict = {}
    for spec in config.fields:
        field_cfg = spec.model_dump(by_alias=True)  # exposes the "from" key
        result = project_field(
            profile, profile_dict, field_cfg,
            config.include_confidence, config.include_provenance, config.on_missing,
        )
        if result is _OMIT:
            continue
        output[field_cfg["path"]] = result
    if config.include_confidence:
        output["overall_confidence"] = profile.overall_confidence
    return output


if __name__ == "__main__":
    from candidate_transformer.model.canonical import (
        EducationEntry,
        ExperienceEntry,
        Links,
        Location,
        SkillEntry,
    )
    from candidate_transformer.model.field_value import ProvenanceEntry
    from candidate_transformer.project.config import default_config, ProjectionConfig, FieldSpec

    prof = CanonicalProfile(
        candidate_id="cid-1",
        full_name="Ada Lovelace",
        emails=["ada@x.com", "ada.l@work.com"],
        phones=["+919876543210"],
        location=Location(city="London", region=None, country="GB"),
        links=Links(github="https://github.com/ada"),
        headline="Lead Engineer",
        years_experience=7.0,
        skills=[
            SkillEntry(name="Python", confidence=0.7, sources=["resume", "github"]),
            SkillEntry(name="Haskell", confidence=0.4, sources=["resume"]),
        ],
        experience=[ExperienceEntry(company="Analytical Engines", title="Lead",
                                    start="2020-01", summary="Built engines",
                                    confidence=0.8, sources=["linkedin"])],
        education=[EducationEntry(institution="Univ", degree="BSc", field="Math",
                                  end_year=1842, confidence=0.8, sources=["linkedin"])],
        provenance=[
            ProvenanceEntry(field="full_name", source="csv", method="structured", confidence=1.0),
            ProvenanceEntry(field="full_name", source="linkedin", method="structured", confidence=1.0),
            ProvenanceEntry(field="emails", source="csv", method="structured", confidence=0.9),
            ProvenanceEntry(field="phones", source="csv", method="structured", confidence=0.9),
            ProvenanceEntry(field="location.city", source="linkedin", method="structured", confidence=0.9),
            ProvenanceEntry(field="location.country", source="linkedin", method="structured", confidence=0.9),
            ProvenanceEntry(field="links.github", source="github", method="api", confidence=0.6),
            ProvenanceEntry(field="headline", source="linkedin", method="structured", confidence=0.9),
            ProvenanceEntry(field="years_experience", source="resume", method="llm", confidence=0.4),
        ],
        overall_confidence=0.82,
    )
    dump_before = prof.model_dump()  # snapshot to prove no mutation

    # ---- resolve_path coverage ----
    pd = prof.model_dump()
    assert resolve_path(pd, "full_name") == "Ada Lovelace"
    assert resolve_path(pd, "location.country") == "GB"
    assert resolve_path(pd, "emails[0]") == "ada@x.com"
    assert resolve_path(pd, "emails[9]") is None          # out of range -> None
    assert resolve_path(pd, "skills[].name") == ["Python", "Haskell"]
    assert resolve_path(pd, "experience[].company") == ["Analytical Engines"]
    assert resolve_path(pd, "links.portfolio") is None    # missing nested -> None
    assert resolve_path(pd, "nope[].x") == []             # map over missing -> []
    assert resolve_path(pd, "education[].field") == ["Math"]
    print("resolve_path OK")

    # ---- example PDF config (subset + remap + normalize + include_confidence) ----
    example = ProjectionConfig(
        fields=[
            FieldSpec(path="full_name", type="string", required=True),
            FieldSpec(path="primary_email", **{"from": "emails[0]"}, type="string", required=True),
            FieldSpec(path="phone", **{"from": "phones[0]"}, type="string", normalize="E164"),
            FieldSpec(path="skills", **{"from": "skills[].name"}, type="string[]", normalize="canonical"),
        ],
        include_confidence=True,
        on_missing="null",
    )
    out = project(prof, example)
    assert set(out) == {"full_name", "primary_email", "phone", "skills", "overall_confidence"}
    # include_confidence on, provenance off -> {value, confidence}
    assert out["full_name"] == {"value": "Ada Lovelace", "confidence": 1.0}
    assert out["primary_email"]["value"] == "ada@x.com"
    assert out["primary_email"]["confidence"] == 0.9     # provenance looked up by "emails"
    assert out["phone"]["value"] == "+919876543210"
    # skills[].name -> scalar elements wrapped per item with their embedded confidence
    assert out["skills"] == [
        {"value": "Python", "confidence": 0.7},
        {"value": "Haskell", "confidence": 0.4},
    ]
    assert out["overall_confidence"] == 0.82
    print("example config projection OK")

    # ---- on_missing modes ----
    omit_cfg = ProjectionConfig(
        fields=[FieldSpec(path="portfolio", **{"from": "links.portfolio"})],
        on_missing="omit",
    )
    assert project(prof, omit_cfg) == {}  # missing -> key dropped entirely

    null_cfg = ProjectionConfig(
        fields=[FieldSpec(path="portfolio", **{"from": "links.portfolio"})],
        on_missing="null",
    )
    assert project(prof, null_cfg) == {"portfolio": None}  # missing -> explicit null

    err_cfg = ProjectionConfig(
        fields=[FieldSpec(path="portfolio", **{"from": "links.portfolio"}, required=True)],
        on_missing="error",
    )
    try:
        project(prof, err_cfg)
        assert False, "expected MissingRequiredFieldError"
    except MissingRequiredFieldError as e:
        assert e.path == "portfolio"
    print("on_missing modes OK")

    # ---- default config: full schema, both toggles on, composite aggregation ----
    full = project(prof, default_config())
    assert full["candidate_id"] == {"value": "cid-1", "confidence": None, "provenance": None}
    # location is a composite object -> confidence/provenance aggregated from sub-fields
    assert full["location"]["value"]["country"] == "GB"
    assert full["location"]["confidence"] == 0.9
    assert {p["field"] for p in full["location"]["provenance"]} == {"location.city", "location.country"}
    # multi-item skills returned as full dicts (already carry name/confidence/sources)
    assert full["skills"][0]["name"] == "Python" and full["skills"][0]["confidence"] == 0.7
    assert full["skills"][0]["sources"] == ["resume", "github"]
    assert full["overall_confidence"] == 0.82
    print("default config projection OK")

    # ---- unknown normalize hint -> pass through (warn) ----
    weird = ProjectionConfig(fields=[FieldSpec(path="full_name", normalize="SHOUT")])
    assert project(prof, weird) == {"full_name": "Ada Lovelace"}

    # ---- READ-ONLY contract: the profile was never mutated ----
    assert prof.model_dump() == dump_before, "projection mutated the canonical profile!"
    print("read-only contract OK")

    print("\nprojector.py self-test passed")
