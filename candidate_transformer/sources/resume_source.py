"""Resume adapter — Tier 1 (text extraction) + Tier 2 (regex).

A resume file is exactly one person, so :meth:`ResumeSource.parse` returns a 0-
or 1-element list. It runs two deterministic tiers; a third (LLM) tier is
stubbed for Module 5:

- **Tier 1 — text extraction** (:meth:`extract_text`): PDF via ``pdfplumber``,
  DOCX via ``python-docx``. Unsupported extension → ``ValueError`` (a
  catastrophic, file-level failure that the M9 orchestrator catches per the
  ``SourceAdapter`` contract). Empty/whitespace-only text → ``parse`` returns
  ``[]`` with a warning (e.g. a scanned image-only PDF with no text layer).

- **Tier 2 — regex** over the extracted text for *deterministic* fields only:
  email, phone(s), links (github/linkedin/portfolio), a best-guess name, and
  skills — but skills only when a recognizable "skills" section exists.

- **Tier 3 — LLM** (:meth:`extract_llm_fields`): a stub returning ``{}``. M5
  fills it in; M3 has **zero** LLM dependency and never calls Mistral.

Per the locked policy, every extracted value is run through the Module 1
normalizers before going into the ``RawCandidate``. ``headline``,
``years_experience``, ``experience`` and ``education`` are deliberately left at
their empty defaults in M3 — those are prose/structure fields for Tier 3 (M5).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from candidate_transformer.extract.llm_extractor import extract_resume_fields
from candidate_transformer.model.raw_candidate import RawCandidate, RawLinks
from candidate_transformer.normalize.phone import normalize_phone
from candidate_transformer.normalize.skills import normalize_skill, split_skills
from candidate_transformer.normalize.text import normalize_email, normalize_name
from candidate_transformer.sources.base import SourceAdapter

logger = logging.getLogger(__name__)

SOURCE_NAME = "resume"

# Recognized section-header line -> canonical section key. Matched case-
# insensitively against a whole line (trailing colon tolerated). Synonyms like
# "work experience" collapse to "experience".
SECTION_HEADERS: dict[str, str] = {
    "summary": "summary",
    "experience": "experience",
    "work experience": "experience",
    "professional experience": "experience",
    "education": "education",
    "skills": "skills",
    "technical skills": "skills",
    "projects": "projects",
}

# Pragmatic email shape (mirrors normalize/text.py); validation is delegated to
# normalize_email, so this only needs to find candidates.
_EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
# Permissive phone-like run: a digit (optional leading +), then >=7 chars of
# digits/space/()/./- , ending in a digit. normalize_phone rejects non-numbers.
_PHONE_RE = re.compile(r"\+?\d[\d\s().\-]{7,}\d")
# Link patterns. github/linkedin accept a missing scheme; generic catches the rest.
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9\-_./]+", re.I)
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%./]+", re.I)
_URL_RE = re.compile(r"https?://[^\s)>\]]+", re.I)
# A single name token: starts uppercase, letters/apostrophe/hyphen only.
_NAME_TOKEN_RE = re.compile(r"^[A-Z][A-Za-z'’\-]*$")


class ResumeSource(SourceAdapter):
    """Adapter for resume files (.pdf / .docx).

    ``use_llm`` toggles the Tier-3 LLM pass (M5); set ``False`` to keep the M3
    zero-LLM-dependency behavior. ``llm_cached_responses_dir`` runs the LLM tier
    against pre-saved responses (offline/deterministic) instead of the live API.
    """

    def __init__(self, use_llm: bool = True, llm_cached_responses_dir: str | None = None):
        self.use_llm = use_llm
        self.llm_cached_responses_dir = llm_cached_responses_dir

    def parse(self, input_path: str) -> list[RawCandidate]:
        """Parse a resume into a 0- or 1-element ``RawCandidate`` list."""
        text = self.extract_text(input_path)  # may raise ValueError on bad ext
        if not text or not text.strip():
            logger.warning("%s: no extractable text in %s", SOURCE_NAME, input_path)
            return []

        sections = self.split_sections(text)
        name = self._extract_name(text)
        emails = self._extract_emails(text)
        phones = self._extract_phones(text)
        links = self._extract_links(text)
        skills = self._extract_skills(sections)

        # --- Tier 3: LLM fallback (M5). Fills only what Tier 1+2 left empty;
        # never overwrites a deterministically-extracted value. ---
        headline: str | None = None
        years_experience: float | None = None
        llm_fields: list[str] = []   # scalar fields whose value came from the LLM
        llm_skills: list[str] = []   # skills added by the LLM (subset of `skills`)
        if self.use_llm:
            llm = self.extract_llm_fields(sections, text)
            if llm:
                hv = llm.get("headline", {}).get("value")
                if headline is None and hv:  # headline has no Tier-2 source → LLM-only
                    headline = hv
                    llm_fields.append("headline")
                yv = llm.get("years_experience", {}).get("value")
                if years_experience is None and yv is not None:
                    years_experience = yv
                    llm_fields.append("years_experience")
                for s in llm.get("skills", {}).get("value", []):
                    if s not in skills:  # append-only merge; keep Tier-2 skills
                        skills.append(s)
                        llm_skills.append(s)

        # No usable identity (no name, email, or phone) → don't fabricate a record.
        if name is None and not emails and not phones:
            logger.warning(
                "%s: no usable identity extracted from %s", SOURCE_NAME, input_path
            )
            return []

        # Method/provenance breadcrumb for M7 (not a confidence field): which
        # fields/skills the LLM produced, stored via RawCandidate's extra="allow".
        # M7 reads these to place LLM-sourced values on the LLM confidence rung;
        # absence means "infer method from source/tier as usual".
        llm_provenance: dict = {}
        if llm_fields:
            llm_provenance["fields"] = llm_fields
        if llm_skills:
            llm_provenance["skills"] = llm_skills

        return [
            RawCandidate(
                source=SOURCE_NAME,
                source_record_id=Path(input_path).stem,
                name=name,
                emails=emails,
                phones=phones,
                links=links,
                headline=headline,
                years_experience=years_experience,
                skills=skills,
                **({"llm_provenance": llm_provenance} if llm_provenance else {}),
            )
        ]

    # ------------------------------------------------------------------ Tier 1
    @staticmethod
    def extract_text(path: str) -> str:
        """Extract raw text from a .pdf or .docx resume.

        Raises ``ValueError`` for any other extension (catastrophic, file-level;
        propagates to the orchestrator per the SourceAdapter contract). Imports
        are lazy so the module loads even if only one backend is installed.
        """
        ext = Path(path).suffix.lower()
        if ext == ".pdf":
            import pdfplumber

            with pdfplumber.open(path) as pdf:
                return "\n".join((page.extract_text() or "") for page in pdf.pages)
        if ext == ".docx":
            import docx

            document = docx.Document(path)
            return "\n".join(p.text for p in document.paragraphs)
        raise ValueError(f"Unsupported resume format {ext!r}: {path}")

    # ------------------------------------------------------------------ Tier 2
    @staticmethod
    def split_sections(text: str) -> dict[str, str]:
        """Split resume text into rough sections by recognized header lines.

        Returns ``{canonical_section_name: text_block}``. This is intentionally
        simple and **will miss non-standard headers** (e.g. "Technical
        Proficiencies", "Work History") — a known, documented limitation. Built
        now because Tier 3 (M5) uses it to scope LLM input per field.
        """
        sections: dict[str, str] = {}
        current: str | None = None
        buffer: list[str] = []

        for line in text.splitlines():
            key = SECTION_HEADERS.get(line.strip().rstrip(":").strip().lower())
            if key is not None:
                if current is not None:
                    sections[current] = "\n".join(buffer).strip()
                current = key
                buffer = []
            elif current is not None:
                buffer.append(line)

        if current is not None:
            sections[current] = "\n".join(buffer).strip()
        return sections

    @staticmethod
    def _extract_emails(text: str) -> list[str]:
        """Find and normalize emails. Returns 0 or 1 (the first valid, unique)."""
        seen: list[str] = []
        for match in _EMAIL_RE.findall(text):
            email = normalize_email(match)
            if email and email not in seen:
                seen.append(email)
        return seen[:1]

    @staticmethod
    def _extract_phones(text: str) -> list[str]:
        """Find phone-like runs, keep those that normalize to valid E.164."""
        seen: list[str] = []
        for match in _PHONE_RE.findall(text):
            phone = normalize_phone(match)
            if phone and phone not in seen:
                seen.append(phone)
        return seen

    @staticmethod
    def _extract_links(text: str) -> RawLinks | None:
        """Extract github/linkedin/portfolio/other links. ``None`` if none found."""

        def _clean(url: str) -> str:
            url = url.strip().rstrip(".,);]")
            if not url.lower().startswith(("http://", "https://")):
                url = "https://" + url
            return url

        github = _GITHUB_RE.search(text)
        linkedin = _LINKEDIN_RE.search(text)

        # Generic URLs that are neither github nor linkedin become portfolio/other.
        misc = [
            _clean(u)
            for u in _URL_RE.findall(text)
            if "github.com" not in u.lower() and "linkedin.com" not in u.lower()
        ]

        gh = _clean(github.group(0)) if github else None
        li = _clean(linkedin.group(0)) if linkedin else None
        portfolio = misc[0] if misc else None
        other = misc[1:]

        if not any((gh, li, portfolio, other)):
            return None
        return RawLinks(linkedin=li, github=gh, portfolio=portfolio, other=other)

    @staticmethod
    def _extract_name(text: str) -> str | None:
        """Best-guess name from the first non-empty line, only if name-like.

        Name-like = 2–4 tokens, each a capitalized alphabetic word (apostrophes /
        hyphens allowed), no digits, no '@'. Otherwise ``None`` — we do not guess.
        Reliable name extraction from arbitrary layouts is out of scope for Tier
        2 regex (see PROGRESS.md known limitations).
        """
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            # First non-empty line is our only candidate.
            if "@" in stripped or any(ch.isdigit() for ch in stripped):
                return None
            tokens = stripped.split()
            if not (2 <= len(tokens) <= 4):
                return None
            if all(_NAME_TOKEN_RE.match(tok) for tok in tokens):
                return normalize_name(stripped)
            return None
        return None

    @staticmethod
    def _extract_skills(sections: dict[str, str]) -> list[str]:
        """Parse the skills section (if any) via split_skills + normalize_skill.

        No skills section → ``[]``. We deliberately do **not** scan the whole
        document for skills at the regex tier; that fuzzy inference is Tier 3's
        job (M5), per BUILD_ROADMAP.md.
        """
        block = sections.get("skills")
        if not block:
            return []
        normalized = [normalize_skill(tok) for tok in split_skills(block)]
        return [s for s in normalized if s]

    # ------------------------------------------------------------------ Tier 3
    def extract_llm_fields(self, sections: dict, raw_text: str) -> dict:
        """Delegate to the Mistral extractor (M5), honoring this adapter's mode.

        Returns the extractor's method-tagged dict (see
        ``extract/llm_extractor.py``), or ``{}`` when the LLM is unavailable /
        disabled — the extractor never raises.
        """
        return extract_resume_fields(
            sections, raw_text, cached_responses_dir=self.llm_cached_responses_dir
        )


if __name__ == "__main__":
    import json

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sd = Path(__file__).resolve().parent.parent / "sample_data"
    llm_dir = str(sd / "llm_fixtures")

    # LLM tier runs in cached mode (offline, deterministic — no MISTRAL_API_KEY).
    src = ResumeSource(use_llm=True, llm_cached_responses_dir=llm_dir)
    # Opt-out adapter reproduces the M3 (Tier 1+2 only) behavior.
    src_no_llm = ResumeSource(use_llm=False)

    for fixture in ("sample_resume_clean.pdf", "sample_resume_messy.docx"):
        path = sd / fixture
        results = src.parse(str(path))
        print(f"\n===== {fixture} (use_llm, cached) -> {len(results)} candidate(s) =====")
        for rc in results:
            print(json.dumps(rc.model_dump(exclude_none=True), indent=2, ensure_ascii=False))

    # ---- Tier 1+2 only (use_llm=False): unchanged from M3 ----
    clean2 = src_no_llm.parse(str(sd / "sample_resume_clean.pdf"))[0]
    assert clean2.name == "Ada Lovelace"
    assert clean2.emails == ["ada.lovelace@example.com"]
    assert clean2.phones == ["+919876543210"]
    assert clean2.links.github == "https://github.com/adalovelace"
    assert clean2.links.portfolio == "https://ada.dev"
    assert clean2.skills == ["Python", "JavaScript", "React", "PostgreSQL",
                             "Docker", "Kubernetes", "REST APIs"]
    assert clean2.headline is None and clean2.years_experience is None  # no LLM
    messy2 = src_no_llm.parse(str(sd / "sample_resume_messy.docx"))[0]
    assert messy2.skills == [] and messy2.headline is None  # Tier 2 missed them

    # ---- Tier 3 (cached LLM): fills only what Tier 1+2 left empty ----
    clean = src.parse(str(sd / "sample_resume_clean.pdf"))[0]
    # Tier-2 skills preserved; LLM added none new (clean SKILLS section parsed).
    assert clean.skills == clean2.skills
    # headline / years_experience are LLM-only fields, now populated.
    assert clean.headline == "Lead Engineer" and clean.years_experience == 7.0
    # Method breadcrumb for M7: which fields came from the LLM tier.
    assert clean.llm_provenance == {"fields": ["headline", "years_experience"]}

    messy = src.parse(str(sd / "sample_resume_messy.docx"))[0]
    # The headline payoff: LLM recovers skills Tier 2 missed (non-standard header).
    assert messy.skills == ["Python", "Django", "REST APIs", "Kubernetes"]
    assert messy.headline == "Backend Developer"
    # Deterministic regex fields are untouched by the LLM (no overwrite).
    assert messy.phones == ["+919988776655"]
    assert messy.name is None  # LLM not used for name; still honest-empty
    assert messy.llm_provenance == {
        "fields": ["headline"],
        "skills": ["Python", "Django", "REST APIs", "Kubernetes"],
    }
    print("\nresume_source.py self-test passed")
