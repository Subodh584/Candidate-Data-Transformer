"""ATS JSON blob adapter.

Parses a semi-structured ATS export whose field names do **not** match ours into
pre-merge :class:`RawCandidate` records, normalizing each field at ingest.

The ATS field names are not specified by the assignment, so we pick realistic
ones and pin them in :data:`ATS_FIELD_MAP` (the sample fixture must match these
exact keys). Anything not in the map is ignored.

Robustness: a non-list top-level JSON or undecodable file is a catastrophic
file-level failure handled by logging + returning ``[]`` (rather than letting it
propagate); per-record garbage (non-dict elements, records with no usable
identity) is skipped with a logged warning.
"""

from __future__ import annotations

import json
import logging

from candidate_transformer.model.raw_candidate import RawCandidate, RawLocation
from candidate_transformer.normalize.country import normalize_country
from candidate_transformer.normalize.phone import normalize_phone
from candidate_transformer.normalize.skills import normalize_skill, split_skills
from candidate_transformer.normalize.text import normalize_email, normalize_name
from candidate_transformer.sources.base import SourceAdapter

logger = logging.getLogger(__name__)

SOURCE_NAME = "ats_json"

# ATS field name -> our internal concept. These ATS keys are our chosen,
# documented convention (assignment doesn't specify them); the sample_ats.json
# fixture uses exactly these keys.
ATS_FIELD_MAP: dict[str, str] = {
    "applicant_full_name": "name",
    "contact_email": "email",
    "mobile_no": "phone",
    "employer": "current_company",
    "role_title": "title",
    "city_name": "city",
    "nation": "country",
    "skill_tags": "skills",
}

# Where the ATS stashes its own record id (used for source_record_id).
ATS_ID_KEY = "applicant_id"


class ATSJsonSource(SourceAdapter):
    """Adapter for the ATS JSON blob."""

    def parse(self, input_path: str) -> list[RawCandidate]:
        """Parse the ATS JSON at ``input_path`` into ``RawCandidate`` records.

        Opening the file may raise (e.g. ``FileNotFoundError``) — left for the
        orchestrator. A JSON decode error or a non-list top level is caught here
        and yields ``[]`` (whole-file malformed → degrade gracefully).
        """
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

        candidates: list[RawCandidate] = []
        for idx, obj in enumerate(data):
            if not isinstance(obj, dict):
                logger.warning("%s: skipping element %d (not an object)", SOURCE_NAME, idx)
                continue

            mapped = self._map_fields(obj)

            name = normalize_name(mapped.get("name"))
            email = normalize_email(mapped.get("email"))
            if name is None and email is None:
                logger.warning(
                    "%s: skipping element %d (no usable name or email)", SOURCE_NAME, idx
                )
                continue

            phone = normalize_phone(mapped.get("phone"))
            record_id = obj.get(ATS_ID_KEY) or str(idx)

            candidates.append(
                RawCandidate(
                    source=SOURCE_NAME,
                    source_record_id=str(record_id),
                    name=name,
                    emails=[email] if email else [],
                    phones=[phone] if phone else [],
                    location=self._build_location(mapped.get("city"), mapped.get("country")),
                    skills=self._normalize_skills(mapped.get("skills")),
                    experience=self.experience_from_company_title(
                        mapped.get("current_company"), mapped.get("title")
                    ),
                )
            )

        return candidates

    @staticmethod
    def _map_fields(obj: dict) -> dict:
        """Translate ATS keys to our concepts; unknown keys are ignored."""
        return {
            concept: obj.get(ats_key)
            for ats_key, concept in ATS_FIELD_MAP.items()
        }

    @staticmethod
    def _build_location(city: str | None, country: str | None) -> RawLocation | None:
        """Build a RawLocation (country normalized to alpha-2). ``None`` if empty."""
        city = (city or "").strip() or None
        country_code = normalize_country(country)
        if city is None and country_code is None:
            return None
        return RawLocation(city=city, country=country_code)

    @staticmethod
    def _normalize_skills(raw) -> list[str]:
        """Normalize an ATS skills value (JSON array or delimited string).

        Returns a list of canonical skill names with blanks dropped.
        """
        if raw is None:
            return []
        tokens = raw if isinstance(raw, list) else split_skills(str(raw))
        normalized = [normalize_skill(str(tok)) for tok in tokens]
        return [s for s in normalized if s]


if __name__ == "__main__":
    from pathlib import Path

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    fixture = Path(__file__).resolve().parent.parent / "sample_data" / "sample_ats.json"
    results = ATSJsonSource().parse(str(fixture))

    print(f"\nATSJsonSource parsed {len(results)} candidate(s) from {fixture.name}:\n")
    for rc in results:
        print(json.dumps(rc.model_dump(exclude_none=True), indent=2, ensure_ascii=False))
        print("-" * 60)

    # Self-verification: 6 elements, 1 null + 1 identity-less record skipped → 4.
    assert len(results) == 4, f"expected 4, got {len(results)}"
    # Record 1: country name → alpha-2, skills aliased/title-cased.
    ada = results[0]
    assert ada.location.country == "GB" and ada.location.city == "London"
    assert ada.skills == ["Python", "Algorithms", "Mathematics"]
    # Record 2: delimited-string skills + national IN phone.
    bhaskar = results[1]
    assert bhaskar.skills == ["Python", "Django", "REST APIs"]
    assert bhaskar.phones == ["+919988776655"]
    # Record 3: invalid email dropped; USA → US; +1 number valid.
    chen = results[2]
    assert chen.emails == [] and chen.location.country == "US"
    assert chen.skills == ["Kubernetes", "Docker", "Go"]
    # Record 4: sparse record — name only, everything else empty/None.
    diana = results[3]
    assert diana.name == "Diana Prince" and diana.phones == [] and diana.location is None
    assert diana.skills == [] and diana.experience == []
    print("ats_json_source.py self-test passed")
