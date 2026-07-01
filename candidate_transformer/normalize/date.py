"""Date normalization.

Two pure value transforms over the free-text dates found on raw experience /
education entries:

- :func:`normalize_date` → ``"YYYY-MM"`` (for experience ``start`` / ``end``).
- :func:`normalize_year` → ``int`` (for education ``end_year``).

Both return ``None`` on missing, open-ended, or unparseable input — never a
guessed value (BUILD_ROADMAP.md hard rule).

Decisions made here (not fully specified by the module brief — see PROGRESS.md):

- **Open-ended end dates** (``Present``, ``Current``, ``Ongoing``, ``Till date``,
  case-insensitive, trailing punctuation tolerated) → ``None``. They mean
  "still ongoing, no end date", which is exactly what a ``None`` end conveys.
- **Bare year with no month** (e.g. ``"2021"``) → ``normalize_date`` returns
  ``None`` (we refuse to invent a month), while ``normalize_year`` returns
  ``2021``. This keeps the YYYY-MM contract honest.
- **Apostrophe shorthand** (``Jan'21``) is expanded before parsing, with a pivot
  at ``70``: ``'00``–``'69`` → ``2000``–``2069``, ``'70``–``'99`` →
  ``1970``–``1999``.
"""

from __future__ import annotations

import re
from datetime import datetime

from dateutil import parser as date_parser

# Phrases that mean "no end date / still ongoing".
_OPEN_ENDED = {"present", "current", "ongoing", "till date", "to date", "now"}

# Two different defaults let us detect which fields the input actually supplied:
# a field that differs between the two parses came from the default, not the text.
_DEFAULT_A = datetime(2000, 1, 1)
_DEFAULT_B = datetime(2001, 2, 2)

_APOS_YEAR = re.compile(r"'(\d{2})\b")


def _is_open_ended(text: str) -> bool:
    token = re.sub(r"[.\s]+", " ", text).strip().lower()
    return token in _OPEN_ENDED


def _expand_apostrophe_year(text: str) -> str:
    """Expand ``'YY`` shorthand to a 4-digit year (pivot at 70)."""

    def repl(m: re.Match) -> str:
        yy = int(m.group(1))
        century = "20" if yy < 70 else "19"
        return f"{century}{m.group(1)}"

    return _APOS_YEAR.sub(repl, text)


def _parse_fields(raw: str | None) -> tuple[int | None, int | None]:
    """Parse ``raw`` and report (year, month), each ``None`` if not supplied.

    Returns ``(None, None)`` for empty, open-ended, or unparseable input.
    """
    if raw is None:
        return (None, None)
    text = raw.strip()
    if not text or _is_open_ended(text):
        return (None, None)

    text = _expand_apostrophe_year(text)
    try:
        a = date_parser.parse(text, default=_DEFAULT_A)
        b = date_parser.parse(text, default=_DEFAULT_B)
    except (ValueError, OverflowError, TypeError):
        return (None, None)

    # A field is "real" (from the text) only if it agrees across both defaults.
    year = a.year if a.year == b.year else None
    month = a.month if a.month == b.month else None
    return (year, month)


def normalize_date(raw: str | None) -> str | None:
    """Normalize a raw date to ``"YYYY-MM"``.

    Returns ``None`` if the input is empty, open-ended (e.g. "Present"), missing a
    month, or unparseable.
    """
    year, month = _parse_fields(raw)
    if year is None or month is None:
        return None
    return f"{year:04d}-{month:02d}"


def normalize_year(raw: str | None) -> int | None:
    """Extract a 4-digit year as an ``int`` (for education ``end_year``).

    Returns ``None`` if the input is empty, open-ended, or has no parseable year.
    """
    year, _ = _parse_fields(raw)
    return year


if __name__ == "__main__":
    # --- normalize_date ---
    # normal valid case
    assert normalize_date("2021-01-15") == "2021-01"
    # messy-but-parseable cases
    assert normalize_date("Jan 2021") == "2021-01"
    assert normalize_date("01/2021") == "2021-01"
    assert normalize_date("Jan'21") == "2021-01"
    # open-ended end dates -> None (still ongoing)
    assert normalize_date("Present") is None
    assert normalize_date("current") is None
    assert normalize_date("Till date") is None
    # bare year (no month) -> None (refuse to invent a month)
    assert normalize_date("2021") is None
    # invalid / empty -> None
    assert normalize_date("not a date") is None
    assert normalize_date("") is None
    assert normalize_date(None) is None

    # --- normalize_year ---
    # normal valid case
    assert normalize_year("2018") == 2018
    # messy-but-parseable case
    assert normalize_year("May 2019") == 2019
    assert normalize_year("Jun'17") == 2017
    # invalid / empty / open-ended -> None
    assert normalize_year("Present") is None
    assert normalize_year("graduated soon") is None
    assert normalize_year("") is None
    assert normalize_year(None) is None

    print("date.py self-test passed")
