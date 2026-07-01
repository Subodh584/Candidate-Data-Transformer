"""Recruiter CSV export adapter.

Parses the structured recruiter CSV (columns ``name, email, phone,
current_company, title``) into pre-merge :class:`RawCandidate` records,
normalizing each field at ingest (locked policy — see PROGRESS.md).

Messiness handled: BOM from Excel exports (``utf-8-sig``), missing columns,
blank cells, blank rows, extra unexpected columns (ignored), and rows with no
usable identity (skipped with a logged warning, never crashing the file).
"""

from __future__ import annotations

import csv
import logging

from candidate_transformer.model.raw_candidate import RawCandidate
from candidate_transformer.normalize.phone import normalize_phone
from candidate_transformer.normalize.text import normalize_email, normalize_name
from candidate_transformer.sources.base import SourceAdapter

logger = logging.getLogger(__name__)

SOURCE_NAME = "csv"


class CSVSource(SourceAdapter):
    """Adapter for the recruiter CSV export."""

    def parse(self, input_path: str) -> list[RawCandidate]:
        """Parse the recruiter CSV at ``input_path`` into ``RawCandidate`` records.

        Opening the file may raise (e.g. ``FileNotFoundError``); per the
        :class:`SourceAdapter` contract that is left for the M9 orchestrator to
        catch. Individual bad rows are skipped here, not raised.
        """
        candidates: list[RawCandidate] = []

        # utf-8-sig transparently strips a leading BOM from Excel exports.
        with open(input_path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)

            # idx is the 0-based data-row index (header excluded). It is kept
            # stable across skipped rows so each record's id reflects its true
            # position in the file.
            for idx, row in enumerate(reader):
                name = normalize_name(row.get("name"))
                email = normalize_email(row.get("email"))

                # No usable identity → malformed row; skip but keep going.
                if name is None and email is None:
                    logger.warning(
                        "%s: skipping row %d (no usable name or email)",
                        SOURCE_NAME,
                        idx,
                    )
                    continue

                phone = normalize_phone(row.get("phone"))

                candidates.append(
                    RawCandidate(
                        source=SOURCE_NAME,
                        source_record_id=str(idx),
                        name=name,
                        emails=[email] if email else [],
                        phones=[phone] if phone else [],
                        experience=self.experience_from_company_title(
                            row.get("current_company"), row.get("title")
                        ),
                    )
                )

        return candidates


if __name__ == "__main__":
    import json
    from pathlib import Path

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    fixture = Path(__file__).resolve().parent.parent / "sample_data" / "sample_recruiter.csv"
    results = CSVSource().parse(str(fixture))

    print(f"\nCSVSource parsed {len(results)} candidate(s) from {fixture.name}:\n")
    for rc in results:
        print(json.dumps(rc.model_dump(exclude_none=True), indent=2, ensure_ascii=False))
        print("-" * 60)

    # Self-verification: 5 data rows, 1 blank row skipped → 4 candidates.
    assert len(results) == 4, f"expected 4, got {len(results)}"
    # Messy row #2: whitespace/casing cleaned, UK number → E.164.
    alan = results[1]
    assert alan.name == "Alan Turing"
    assert alan.emails == ["alan.turing@bletchley.co.uk"]
    assert alan.phones == ["+442079460958"]
    assert alan.experience[0].company == "Bletchley Park"
    # Row #3: missing email kept (has name); national IN phone → E.164.
    assert results[2].emails == [] and results[2].phones == ["+919123456780"]
    # Row #5: invalid phone → dropped (None never stored), row still kept.
    assert results[3].name == "Katherine Johnson" and results[3].phones == []
    print("csv_source.py self-test passed")
