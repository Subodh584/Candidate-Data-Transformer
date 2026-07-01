"""Dev-only generator for the resume sample fixtures.

Run once to (re)create the two resume fixtures used by ``ResumeSource``'s
self-test:

    python3 candidate_transformer/sample_data/_generate_resume_fixtures.py

Why this exists: `pdfplumber` and `python-docx` (the runtime extractors, both in
requirements.txt) can only *read* their formats. To produce a real ``.pdf``
fixture programmatically we use ``reportlab`` — but ONLY here, as a one-time
authoring tool. ``reportlab`` is intentionally **not** added to requirements.txt
and is never imported by ``resume_source.py``; the committed fixtures are what
the adapter and its self-test actually depend on.

Fixture design:
- ``sample_resume_clean.pdf``  — well-formatted, name on the first line, standard
  section headers; everything Tier 1+2 can get should extract cleanly.
- ``sample_resume_messy.docx`` — deliberately adversarial: a symbol banner as the
  first line (so name extraction correctly declines), an obfuscated email (so
  email extraction correctly yields nothing), a non-standard skills header
  ("Technical Proficiencies", so section-scoped skill parsing finds nothing),
  yet a recoverable phone + scheme-less LinkedIn (so the record is still kept).
  This exercises the documented Tier-2 limitations.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

CLEAN_LINES = [
    "Ada Lovelace",
    "Senior Software Engineer",
    "",
    "Email: ada.lovelace@example.com",
    "Phone: +91 98765 43210",
    "GitHub: https://github.com/adalovelace",
    "LinkedIn: https://linkedin.com/in/ada-lovelace",
    "Portfolio: https://ada.dev",
    "",
    "SUMMARY",
    "Experienced engineer passionate about analytical engines and mathematics.",
    "",
    "SKILLS",
    "Python, JavaScript, React, PostgreSQL, Docker, Kubernetes, REST APIs",
    "",
    "EXPERIENCE",
    "Lead Engineer, Analytical Engines - Jan 2020 to Present",
    "Designed the first general-purpose computing framework.",
    "",
    "Software Engineer, Babbage Corp - Jun 2017 to Dec 2019",
    "Worked on mechanical computation routines.",
    "",
    "EDUCATION",
    "B.Sc. Mathematics, University of London - 1842",
]

MESSY_LINES = [
    "~~~ Candidate Profile ~~~",        # symbol banner -> not name-like
    "Confidential - do not distribute",
    "",
    "Contact: bhaskar [at] example [dot] in",   # obfuscated -> no email match
    "Mobile: 99887 76655",                       # recoverable national IN phone
    "linkedin: linkedin.com/in/bhaskar-rao-99",  # scheme-less linkedin
    "",
    "Technical Proficiencies",          # non-standard header -> no skills section
    "py | django | rest apis | k8s",
    "",
    "Work History",                     # non-standard ('Work History' not in set)
    "Backend Developer at Infosys, 2019 - present",
]


def _write_pdf(path: Path, lines: list[str]) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    text = c.beginText(72, 720)
    text.setFont("Helvetica", 11)
    for line in lines:
        text.textLine(line)
    c.drawText(text)
    c.save()


def _write_docx(path: Path, lines: list[str]) -> None:
    from docx import Document

    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    doc.save(str(path))


def main() -> None:
    pdf_path = HERE / "sample_resume_clean.pdf"
    docx_path = HERE / "sample_resume_messy.docx"
    _write_pdf(pdf_path, CLEAN_LINES)
    _write_docx(docx_path, MESSY_LINES)
    print(f"wrote {pdf_path.name} and {docx_path.name} to {HERE}")


if __name__ == "__main__":
    main()
