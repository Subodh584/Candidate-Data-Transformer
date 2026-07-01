"""Phone normalization to E.164.

Pure value transform: takes a raw phone string (as found on
``RawCandidate.phones``) and returns a validated E.164 string, or ``None`` if the
input is missing, empty, or not a valid phone number. Never guesses or returns a
partially-formatted value (BUILD_ROADMAP.md hard rule).
"""

from __future__ import annotations

import phonenumbers


def normalize_phone(raw: str | None, default_region: str = "IN") -> str | None:
    """Normalize a raw phone string to E.164 (e.g. ``+919876543210``).

    Args:
        raw: Raw phone text. May include spaces, dashes, parens, or a leading
            ``+`` country code.
        default_region: ISO-3166 alpha-2 region used to interpret numbers that
            have no explicit ``+`` country code. Defaults to ``"IN"``.

    Returns:
        The number in E.164 format, or ``None`` if ``raw`` is empty or does not
        parse/validate as a real phone number.
    """
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None

    try:
        parsed = phonenumbers.parse(text, default_region)
    except phonenumbers.NumberParseException:
        return None

    # is_valid_number checks length + region rules, not just plausibility.
    if not phonenumbers.is_valid_number(parsed):
        return None

    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


if __name__ == "__main__":
    # normal valid case (explicit +country code)
    assert normalize_phone("+91 98765 43210") == "+919876543210"
    # valid US number with explicit country code, regardless of default region
    assert normalize_phone("+1 (415) 555-2671") == "+14155552671"
    # messy-but-parseable: national-format Indian mobile, default region IN
    assert normalize_phone("098765 43210", default_region="IN") == "+919876543210"
    # genuinely invalid -> None (too short, not a real number)
    assert normalize_phone("12345") is None
    # empty / missing -> None
    assert normalize_phone("") is None
    assert normalize_phone("   ") is None
    assert normalize_phone(None) is None
    # garbage text -> None (never a partial/guessed value)
    assert normalize_phone("call me maybe") is None
    print("phone.py self-test passed")
