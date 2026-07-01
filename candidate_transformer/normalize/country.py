"""Country normalization to ISO-3166 alpha-2.

Pure value transform: maps a raw country string (full name, common informal
name, or an existing 2-letter code) to its ISO-3166 alpha-2 code. Case
-insensitive. Returns ``None`` when no confident match exists — never a guess
(BUILD_ROADMAP.md hard rule).
"""

from __future__ import annotations

import pycountry

# Informal / colloquial names that pycountry's lookup does not resolve on its
# own (or resolves to something we'd rather pin explicitly). Keys are lowercased.
_INFORMAL: dict[str, str] = {
    "uk": "GB",
    "u.k.": "GB",
    "britain": "GB",
    "great britain": "GB",
    "england": "GB",
    "scotland": "GB",
    "wales": "GB",
    "northern ireland": "GB",
    "usa": "US",
    "u.s.a.": "US",
    "u.s.": "US",
    "us of a": "US",
    "america": "US",
    "united states of america": "US",
    "south korea": "KR",
    "north korea": "KP",
    "russia": "RU",
    "uae": "AE",
    "u.a.e.": "AE",
    "ivory coast": "CI",
    "czech republic": "CZ",
    "czechia": "CZ",
}


def normalize_country(raw: str | None) -> str | None:
    """Normalize a raw country value to an ISO-3166 alpha-2 code (e.g. ``"IN"``).

    Resolution order: existing 2-letter code → informal-name table →
    ``pycountry`` lookup (official/common names and alpha-3 codes).

    Returns:
        The alpha-2 code, or ``None`` if ``raw`` is empty or unrecognized.
    """
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None

    # 1. Existing 2-letter alpha-2 code (e.g. "in", "US").
    if len(text) == 2 and text.isalpha():
        match = pycountry.countries.get(alpha_2=text.upper())
        if match is not None:
            return match.alpha_2

    # 2. Informal / colloquial names.
    informal = _INFORMAL.get(text.lower())
    if informal is not None:
        return informal

    # 3. pycountry's own lookup (official_name, common_name, name, alpha_3, ...).
    try:
        return pycountry.countries.lookup(text).alpha_2
    except LookupError:
        return None


if __name__ == "__main__":
    # normal valid case (full official name)
    assert normalize_country("India") == "IN"
    assert normalize_country("United States") == "US"
    # already a 2-letter code (case-insensitive)
    assert normalize_country("in") == "IN"
    assert normalize_country("gb") == "GB"
    # messy-but-resolvable informal names
    assert normalize_country("USA") == "US"
    assert normalize_country("UK") == "GB"
    assert normalize_country("South Korea") == "KR"
    # alpha-3 code via pycountry lookup
    assert normalize_country("DEU") == "DE"
    # invalid / empty -> None (never guessed)
    assert normalize_country("Atlantis") is None
    assert normalize_country("") is None
    assert normalize_country("   ") is None
    assert normalize_country(None) is None
    print("country.py self-test passed")
