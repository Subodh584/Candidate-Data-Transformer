"""Email and name normalization.

Pure value transforms:

- :func:`normalize_email` → lowercased, trimmed, shape-validated email, or
  ``None`` if invalid/empty.
- :func:`normalize_name` → display name (trimmed, internal whitespace collapsed,
  Title Cased), or ``None`` if empty.
- :func:`match_key_name` → a *separate* lowercased, whitespace-collapsed form of
  the name used **only** for fuzzy matching in M6. It is deliberately distinct
  from :func:`normalize_name`'s display output and must not be used for display.

Missing/empty/invalid input → ``None`` (BUILD_ROADMAP.md hard rule).

Name-casing note (see PROGRESS.md): :func:`normalize_name` uses straightforward
Title Casing. It does not special-case generational suffixes ("III" → "Iii") or
name particles ("de la cruz" → "De La Cruz"). These are known, accepted
limitations; matching is unaffected because :func:`match_key_name` lowercases.
"""

from __future__ import annotations

import re

# Pragmatic email shape check: one '@', non-empty local part, and a dotted
# domain. Not a full RFC 5322 validator (intentionally — see brief).
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_WHITESPACE = re.compile(r"\s+")


def normalize_email(raw: str | None) -> str | None:
    """Normalize an email to lowercase/trimmed form, or ``None`` if invalid."""
    if raw is None:
        return None
    text = raw.strip().lower()
    if not text or not _EMAIL_RE.match(text):
        return None
    return text


def normalize_name(raw: str | None) -> str | None:
    """Normalize a name for **display**: trim, collapse whitespace, Title Case.

    Returns ``None`` for empty / whitespace-only input.
    """
    if raw is None:
        return None
    collapsed = _WHITESPACE.sub(" ", raw).strip()
    if not collapsed:
        return None
    return collapsed.title()


def match_key_name(raw: str | None) -> str | None:
    """Build a **match-only** key from a name: lowercased, whitespace-collapsed.

    Distinct from :func:`normalize_name` — used solely for fuzzy matching in M6,
    never for display. Returns ``None`` for empty / whitespace-only input.
    """
    if raw is None:
        return None
    collapsed = _WHITESPACE.sub(" ", raw).strip().lower()
    return collapsed or None


if __name__ == "__main__":
    # --- normalize_email ---
    # normal valid case
    assert normalize_email("ada@example.com") == "ada@example.com"
    # messy-but-parseable (casing + surrounding whitespace)
    assert normalize_email("  Ada.Lovelace@Example.COM ") == "ada.lovelace@example.com"
    # invalid / empty -> None
    assert normalize_email("not-an-email") is None
    assert normalize_email("missing@dot") is None
    assert normalize_email("") is None
    assert normalize_email(None) is None

    # --- normalize_name ---
    # normal valid case
    assert normalize_name("Ada Lovelace") == "Ada Lovelace"
    # messy-but-parseable (lowercase + collapsed internal whitespace)
    assert normalize_name("  ada    lovelace ") == "Ada Lovelace"
    # empty / missing -> None
    assert normalize_name("   ") is None
    assert normalize_name(None) is None

    # --- match_key_name (distinct from display) ---
    # normal + messy cases collapse to a lowercased key
    assert match_key_name("Ada Lovelace") == "ada lovelace"
    assert match_key_name("  ada    LOVELACE ") == "ada lovelace"
    # it is NOT the same as the display form
    assert match_key_name("Ada Lovelace") != normalize_name("Ada Lovelace")
    # empty / missing -> None
    assert match_key_name("   ") is None
    assert match_key_name(None) is None

    print("text.py self-test passed")
