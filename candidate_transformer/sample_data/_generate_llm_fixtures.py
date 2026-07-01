"""Dev-only generator for the cached Mistral LLM response fixtures.

Run after the resume fixtures exist:

    python3 candidate_transformer/sample_data/_generate_llm_fixtures.py

Why this exists: live Mistral calls aren't reproducible (a reviewer has no
``MISTRAL_API_KEY``, output drifts, costs money), so the resume adapter's
self-test runs the LLM tier in *cached* mode. A cached response is keyed by
``cache_key(select_input_text(sections, raw_text))`` — the hash of the EXACT
text the extractor would send. This script derives those keys from the real
resume fixtures (using the same functions the runtime uses, so keys always
match) and writes a realistic model response under each.

Fixture format: each file ``llm_fixtures/{key}.json`` holds the JSON object the
model is expected to return, i.e. ``{"headline","years_experience","skills"}``.
The extractor loads it through the same parse/normalize path as a live response.
"""

from __future__ import annotations

import json
from pathlib import Path

from candidate_transformer.extract.llm_extractor import cache_key, select_input_text
from candidate_transformer.sources.resume_source import ResumeSource

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "llm_fixtures"

# Realistic model responses per resume fixture filename.
RESPONSES = {
    "sample_resume_clean.pdf": {
        "headline": "Lead Engineer",
        "years_experience": 7.0,
        # Tier 2 already got the SKILLS section; LLM adds nothing new here.
        "skills": [],
    },
    "sample_resume_messy.docx": {
        # The whole point: recover skills Tier 2 missed because the section
        # header ("Technical Proficiencies") isn't recognized.
        "headline": "Backend Developer",
        "years_experience": None,
        "skills": ["Python", "Django", "REST APIs", "Kubernetes"],
    },
}


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    for fixture, response in RESPONSES.items():
        path = HERE / fixture
        text = ResumeSource.extract_text(str(path))
        sections = ResumeSource.split_sections(text)
        key = cache_key(select_input_text(sections, text))
        out = OUT_DIR / f"{key}.json"
        out.write_text(json.dumps(response, indent=2), encoding="utf-8")
        print(f"{fixture}: key={key} -> {out.name}")


if __name__ == "__main__":
    main()
