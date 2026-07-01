"""LinkedIn mock-fixture adapter.

Reads a **local** LinkedIn-shaped JSON fixture and maps it into
:class:`RawCandidate` records. By locked project decision this adapter does
**no** network access and **no** scraping — ever (LinkedIn ToS); it is gated
behind an explicit ``--enable-linkedin`` toggle at the CLI level (M9) and only
consumes hand-authored / mock fixtures.

This is the adapter that properly populates ``experience`` and ``education``
lists (CSV gives only a current role; the resume adapter left these empty in
M3).

Fixture schema (chosen here; the bundled ``sample_linkedin.json`` matches it).
Top level is a JSON list of profile objects:

    {
      "profile_id": "li-ada-lovelace",                 # optional; → source_record_id
      "name": "Ada Lovelace",
      "headline": "Senior Software Engineer | ...",     # prose, no normalizer
      "location": {"city": "London", "country": "United Kingdom"},
      "experience": [
        {"company", "title", "start_date", "end_date", "description"}
      ],
      "education": [
        {"institution", "degree", "field_of_study", "end_date"}
      ]
    }

Robustness (mirrors ats_json_source.py): malformed JSON or a non-list top level
→ ``[]`` with a warning (record-level, non-catastrophic). Missing file →
propagates (file-level, catastrophic) per the established contract.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from candidate_transformer.model.raw_candidate import (
    RawCandidate,
    RawEducationEntry,
    RawExperienceEntry,
    RawLinks,
    RawLocation,
)
from candidate_transformer.normalize.country import normalize_country
from candidate_transformer.normalize.date import normalize_date, normalize_year
from candidate_transformer.normalize.text import normalize_name
from candidate_transformer.sources.base import SourceAdapter

logger = logging.getLogger(__name__)

SOURCE_NAME = "linkedin"


class LinkedInMockSource(SourceAdapter):
    """Adapter for mock LinkedIn JSON fixtures (no network, by design)."""

    def parse(self, input_path: str) -> list[RawCandidate]:
        with open(input_path, encoding="utf-8") as fh:
            try:
                data = json.load(fh)
            except json.JSONDecodeError as exc:
                logger.warning("%s: malformed JSON in %s (%s)", SOURCE_NAME, input_path, exc)
                return []

        if not isinstance(data, list):
            logger.warning(
                "%s: expected a top-level JSON list, got %s — treating as empty",
                SOURCE_NAME,
                type(data).__name__,
            )
            return []

        stem = Path(input_path).stem
        candidates: list[RawCandidate] = []
        for idx, obj in enumerate(data):
            if not isinstance(obj, dict):
                logger.warning("%s: skipping element %d (not an object)", SOURCE_NAME, idx)
                continue

            record_id = obj.get("profile_id") or f"{stem}-{idx}"
            candidates.append(
                RawCandidate(
                    source=SOURCE_NAME,
                    source_record_id=str(record_id),
                    name=normalize_name(obj.get("name")),
                    headline=(obj.get("headline") or "").strip() or None,
                    location=self._build_location(obj.get("location")),
                    links=self._build_links(obj),
                    experience=self._build_experience(obj.get("experience")),
                    education=self._build_education(obj.get("education")),
                )
            )

        return candidates

    # ----------------------------------------------------------------- mapping
    @staticmethod
    def _build_links(obj: dict) -> RawLinks:
        """LinkedIn profile URL → ``links.linkedin`` (a hard identifier the matcher
        can link on). Accepts ``url`` or ``profile_url``; scheme prepended if absent."""
        url = (obj.get("url") or obj.get("profile_url") or "").strip()
        if not url:
            return RawLinks()
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        return RawLinks(linkedin=url)

    @staticmethod
    def _build_location(loc) -> RawLocation | None:
        if not isinstance(loc, dict):
            return None
        city = (loc.get("city") or "").strip() or None
        country = normalize_country(loc.get("country"))
        if city is None and country is None:
            return None
        return RawLocation(city=city, country=country)

    @staticmethod
    def _build_experience(entries) -> list[RawExperienceEntry]:
        if not isinstance(entries, list):
            return []
        result: list[RawExperienceEntry] = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            result.append(
                RawExperienceEntry(
                    company=(e.get("company") or "").strip() or None,
                    title=(e.get("title") or "").strip() or None,
                    start=normalize_date(e.get("start_date")),  # YYYY-MM or None
                    end=normalize_date(e.get("end_date")),      # None for "Present"
                    description=(e.get("description") or "").strip() or None,
                )
            )
        return result

    @staticmethod
    def _build_education(entries) -> list[RawEducationEntry]:
        if not isinstance(entries, list):
            return []
        result: list[RawEducationEntry] = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            # Education end is a YEAR (canonical EducationEntry.end_year: int).
            # RawEducationEntry.end is a str field and rejects an int, and
            # normalize_date would drop a bare year — so we normalize via
            # normalize_year and stash the int as an `end_year` extra field
            # (RawEducationEntry has extra="allow"). M6 maps this straight to
            # canonical end_year.
            end_year = normalize_year(e.get("end_date"))
            result.append(
                RawEducationEntry(
                    institution=(e.get("institution") or "").strip() or None,
                    degree=(e.get("degree") or "").strip() or None,
                    field_of_study=(e.get("field_of_study") or "").strip() or None,
                    end_year=end_year,
                )
            )
        return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sd = Path(__file__).resolve().parent.parent / "sample_data"

    results = LinkedInMockSource().parse(str(sd / "sample_linkedin.json"))
    print(f"\nLinkedInMockSource parsed {len(results)} candidate(s):\n")
    for rc in results:
        print(json.dumps(rc.model_dump(exclude_none=True), indent=2, ensure_ascii=False))
        print("-" * 60)

    assert len(results) == 3, f"expected 3, got {len(results)}"
    ada = results[0]
    assert ada.source == "linkedin" and ada.source_record_id == "li-ada-lovelace"
    assert ada.name == "Ada Lovelace"
    # Multi-entry experience with normalized dates ("Present" → None end).
    assert len(ada.experience) == 2
    assert ada.experience[0].start == "2020-01" and ada.experience[0].end is None
    assert ada.experience[1].start == "2017-06" and ada.experience[1].end == "2019-12"
    # Multi-entry education with year normalization stashed as end_year (int).
    assert len(ada.education) == 2
    assert ada.education[0].model_dump()["end_year"] == 1842
    assert ada.education[0].field_of_study == "Mathematics"
    # Profile 2: name title-cased, "May 2018" → 2018, country IN.
    bhaskar = results[1]
    assert bhaskar.name == "Bhaskar Rao" and bhaskar.location.country == "IN"
    assert bhaskar.education[0].model_dump()["end_year"] == 2018
    # Profile 3: no id → stem-index; unknown country "Atlantis" → None (city kept).
    sparse = results[2]
    assert sparse.source_record_id == "sample_linkedin-2"
    assert sparse.location.country is None and sparse.location.city == "Remote"
    assert sparse.experience == [] and sparse.education == []
    print("linkedin_mock_source.py self-test passed")
