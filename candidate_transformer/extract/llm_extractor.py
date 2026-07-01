"""Tier 3 — LLM extraction via Mistral for resume prose fields.

`extract_resume_fields` reads the prose-heavy parts of a resume and asks a small
Mistral model for ``headline``, ``years_experience`` and ``skills`` — strictly
the fields that regex/structured tiers can't get deterministically (roadmap
rule). It is the *lowest* rung of the confidence ladder; M5 only produces values
and tags them ``method="llm"`` — it assigns **no confidence numbers** (that's
M7).

Determinism / offline mode
--------------------------
Like ``GitHubSource``'s fixture mode, this supports a ``cached_responses_dir``:
when given, the pre-saved model response is read from disk (keyed by a hash of
the exact text we would have sent) instead of calling the live API. Live LLM
calls aren't reproducible on a reviewer's machine (needs their own
``MISTRAL_API_KEY``, costs money, and output drifts), so the self-test and demo
use cached mode and stay fully offline + deterministic. The same parse/normalize
path handles both live and cached responses.

Graceful degradation (never crashes the caller)
------------------------------------------------
- No ``MISTRAL_API_KEY`` and no usable cache → warn once, return ``{}``.
- Live API error (network/auth/rate-limit) → warn, return ``{}``.
- Malformed JSON from the model → strip ``` fences once, retry, else warn + ``{}``.

Return shape & method tagging (read by the resume adapter, then M7)
-------------------------------------------------------------------
On success returns a dict whose values are **each wrapped with their method**::

    {
      "headline":         {"value": str | None,   "method": "llm"},
      "years_experience": {"value": float | None, "method": "llm"},
      "skills":           {"value": list[str],    "method": "llm"},
    }

On any failure/skip returns ``{}``. The wrapper makes ``method="llm"`` explicit
per field so the caller can record which RawCandidate fields are LLM-sourced and
M7 can place them on the LLM rung of the confidence ladder.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from candidate_transformer.normalize.skills import normalize_skill

logger = logging.getLogger(__name__)

LLM_METHOD = "llm"
API_KEY_ENV = "MISTRAL_API_KEY"
DEFAULT_MODEL = "mistral-small-latest"  # small/cheap tier; temperature=0 for determinism

# Sections worth sending (in priority order). Skills section is included so the
# LLM can also recover skills the Tier-2 section parser missed.
_PREFERRED_SECTIONS = ["summary", "experience", "skills"]
_RAW_FALLBACK_CHARS = 2000

# Tracks whether we've already warned about a missing key (warn once, not per-call).
_warned_no_key = False

SYSTEM_INSTRUCTIONS = (
    "You are a precise resume information extractor. From the resume text the "
    "user provides, extract ONLY these fields and output STRICTLY valid JSON "
    "matching this schema, and nothing else:\n"
    '{"headline": string|null, "years_experience": number|null, "skills": [string]}\n\n'
    "Rules:\n"
    "- headline: a short professional title/tagline ONLY if explicitly present "
    '(e.g. "Senior Backend Engineer"). If not clearly stated, null.\n'
    "- years_experience: total years of professional experience as a number, "
    "ONLY if explicitly stated or unambiguously computable from explicit dates. "
    "Otherwise null.\n"
    "- skills: technical skills explicitly listed or clearly stated; [] if none.\n"
    "- If a field cannot be determined directly from the text, return null (or "
    "[] for skills). Do NOT guess, infer, or invent anything not directly "
    "stated. A null is strongly preferred over a wrong-but-confident value.\n"
    "- Output ONLY the JSON object: no markdown, no code fences, no commentary."
)


def select_input_text(sections: dict, raw_text: str) -> str:
    """Pick the text to send: preferred sections if any, else a raw_text slice.

    Deterministic and shared by the live path, the cache key, and the fixture
    generator — so a cached response always keys to the same text at runtime.
    """
    parts = [sections[k] for k in _PREFERRED_SECTIONS if sections.get(k)]
    if parts:
        return "\n\n".join(parts)
    return (raw_text or "").strip()[:_RAW_FALLBACK_CHARS]


def cache_key(text: str) -> str:
    """Stable cache key for a piece of input text (first 16 hex of sha256)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def extract_resume_fields(
    sections: dict,
    raw_text: str,
    cached_responses_dir: str | None = None,
    model: str = DEFAULT_MODEL,
) -> dict:
    """Extract headline/years_experience/skills from resume prose via Mistral.

    Returns the method-tagged dict described in the module docstring, or ``{}``
    on any skip/failure. Never raises.
    """
    input_text = select_input_text(sections, raw_text)
    if not input_text.strip():
        return {}

    # Offline/deterministic path: use a cached response if a dir is configured.
    if cached_responses_dir is not None:
        parsed = _load_cached(cached_responses_dir, input_text)
        return _build_result(parsed) if parsed is not None else {}

    # Live path requires an API key; degrade gracefully if absent.
    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        global _warned_no_key
        if not _warned_no_key:
            logger.warning(
                "%s not set — skipping LLM extraction (returning no LLM fields)",
                API_KEY_ENV,
            )
            _warned_no_key = True
        return {}

    raw_response = _call_mistral(api_key, model, input_text)
    if raw_response is None:
        return {}
    parsed = _parse_json(raw_response)
    if parsed is None:
        logger.warning("LLM returned unparseable JSON — ignoring LLM fields")
        return {}
    return _build_result(parsed)


# --------------------------------------------------------------------- internals
def _load_cached(cached_responses_dir: str, input_text: str) -> dict | None:
    """Load a cached model response keyed by the input text hash. ``None`` if absent."""
    path = Path(cached_responses_dir) / f"{cache_key(input_text)}.json"
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        logger.warning("no cached LLM response at %s — skipping LLM extraction", path)
        return None
    except json.JSONDecodeError as exc:
        logger.warning("malformed cached LLM response %s (%s) — skipping", path, exc)
        return None


def _call_mistral(api_key: str, model: str, input_text: str) -> str | None:
    """Call Mistral and return the raw message content, or ``None`` on failure."""
    try:
        from mistralai import Mistral  # lazy: keeps offline/cached paths import-free

        client = Mistral(api_key=api_key)
        resp = client.chat.complete(
            model=model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_INSTRUCTIONS},
                {"role": "user", "content": input_text},
            ],
        )
        return resp.choices[0].message.content
    except Exception as exc:  # network/auth/rate-limit/SDK — never crash the pipeline
        logger.warning("Mistral call failed (%s) — ignoring LLM fields", exc)
        return None


def _parse_json(content: str) -> dict | None:
    """Parse model output as JSON, stripping ``` / ```json fences once if needed."""
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        pass
    stripped = content.strip()
    if stripped.startswith("```"):
        # drop the first fence line and a trailing fence
        stripped = stripped.split("\n", 1)[-1]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return None
    return None


def _build_result(parsed: dict) -> dict:
    """Normalize the parsed fields and wrap each with method='llm'."""
    if not isinstance(parsed, dict):
        return {}

    headline = parsed.get("headline")
    headline = headline.strip() if isinstance(headline, str) and headline.strip() else None

    yoe = parsed.get("years_experience")
    try:
        years_experience = float(yoe) if yoe is not None else None
    except (TypeError, ValueError):
        years_experience = None

    raw_skills = parsed.get("skills") or []
    skills: list[str] = []
    if isinstance(raw_skills, list):
        for s in raw_skills:
            canonical = normalize_skill(str(s))
            if canonical and canonical not in skills:
                skills.append(canonical)

    return {
        "headline": {"value": headline, "method": LLM_METHOD},
        "years_experience": {"value": years_experience, "method": LLM_METHOD},
        "skills": {"value": skills, "method": LLM_METHOD},
    }
