"""``SourceAdapter`` — the interface every source adapter implements.

An adapter turns one source file (CSV, ATS JSON, resume, …) into a list of
:class:`~candidate_transformer.model.raw_candidate.RawCandidate` records — one
per person-per-source, **pre-merge**. Adapters normalize at ingest (see the
locked policy below) but never attach confidence/provenance and never build
canonical profiles; that is M6/M7's job.

Error-handling contract (important for M9 / ``pipeline.py``)
-----------------------------------------------------------
``parse()`` **may raise** on catastrophic, file-level failures — e.g. the file
does not exist, is unreadable, or is wholesale malformed (a JSON blob that isn't
a list, an undecodable file). Adapters do **not** swallow those here.

Instead, the orchestrator (``pipeline.py``, built in M9) is responsible for
wrapping each ``adapter.parse(path)`` call in try/except, logging a warning, and
treating a failed source as an **empty list** so one bad source never aborts the
whole run (assignment "degrade gracefully" constraint). Keeping that try/except
at the orchestration level — not inside ``base.py`` — means the policy lives in
exactly one place and individual adapters stay simple.

Row-/record-level garbage (one bad row among many good ones) is a *different*
case: adapters skip it silently with a ``logging`` warning and keep going. Only
truly catastrophic, whole-file failures are allowed to propagate out of
``parse()``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from candidate_transformer.model.raw_candidate import RawCandidate, RawExperienceEntry


class SourceAdapter(ABC):
    """Abstract base for all source adapters."""

    @abstractmethod
    def parse(self, input_path: str) -> list[RawCandidate]:
        """Parse ``input_path`` into a list of pre-merge ``RawCandidate`` records.

        May raise on catastrophic file-level failures (missing/unreadable file,
        wholesale-malformed content). The M9 orchestrator catches those and
        treats them as an empty list. Per-row garbage must be skipped, not raised.
        """
        raise NotImplementedError

    @staticmethod
    def experience_from_company_title(
        company: str | None, title: str | None
    ) -> list[RawExperienceEntry]:
        """Build a one-item experience list from a single company/title pair.

        Several structured sources (CSV ``current_company``/``title``, ATS
        ``employer``/``role_title``) report only the candidate's *current* role,
        which becomes a single ``RawExperienceEntry`` with no dates. Company and
        title are kept raw — there is no normalizer for them. Returns ``[]`` when
        both are blank so an empty role doesn't pollute the experience list.
        """
        company = (company or "").strip() or None
        title = (title or "").strip() or None
        if company is None and title is None:
            return []
        return [RawExperienceEntry(company=company, title=title)]
