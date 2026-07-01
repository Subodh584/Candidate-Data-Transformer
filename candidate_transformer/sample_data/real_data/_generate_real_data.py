"""Dev-only generator for the curated real_data/ end-to-end test dataset.

Run:  python3 candidate_transformer/sample_data/real_data/_generate_real_data.py

Regenerates (consistently): csv.csv, ats.json, linkedin.json, github.txt,
github_fixtures/*.json, resumes/*.pdf. Each candidate is engineered for a
specific pipeline scenario — see ROSTER NOTES at the bottom of this file.

Only dependency is reportlab (for the PDF résumés); it is a dev/authoring tool,
NOT a runtime dependency of the project.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
RESUMES = HERE / "resumes"
GH_FIX = HERE / "github_fixtures"


def write_pdf(path: Path, lines: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    _, height = letter
    y = height - 60
    for line in lines:
        c.drawString(54, y, line)
        y -= 15
        if y < 54:
            c.showPage()
            y = height - 60
    c.save()


# ============================================================ CSV (structured)
# columns: name, email, phone, current_company, title, notes(ignored)
CSV_ROWS = [
    # Subodh — BEST CASE (also appears in ats/resume/github/linkedin)
    ["Subodh Kumar", "subodh.kumar@srmist.edu.in", "+91 98765 43210", "EightFoldAI",
     "Software Developer Intern", "best case — all 5 sources"],
    # Vipin — email + github-link merge
    ["Vipin Kumar", "vp5972@srmist.edu.in", "9256868234", "TCS", "SDE", ""],
    # Rahul Sharma #1 — DIFFERENT person from the ats/resume Rahul (no merge)
    ["Rahul Sharma", "rahul.sharma@corp.com", "+91 91111 22222", "Infosys",
     "Backend Engineer", "twin #1"],
    # Meera — NO email; merges with her résumé via name+phone fallback (cap <=0.5)
    ["Meera Iyer", "", "+91 90000 11111", "Wipro", "QA Engineer", "fallback case"],
    # Karan — résumé has the dashed-underline skills bug (#3)
    ["Karan Mehta", "karan.mehta@example.com", "9888877766", "Zomato",
     "Frontend Developer", "dash-garbage skills test"],
    # --- robustness rows ---
    ["", "", "", "", "", "fully blank → skipped"],
    ["", "", "044-2345-6789", "Ghost Analytics", "Analyst", "no name+email → skipped"],
    # invalid email + invalid phone, but valid name → kept, bad fields dropped
    ["Tarun Gill", "tarun[at]example.com", "not-a-phone", "Paytm", "Data Engineer",
     "invalid email+phone dropped, kept by name"],
]


def gen_csv() -> None:
    with open(HERE / "csv.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "email", "phone", "current_company", "title", "notes"])
        w.writerows(CSV_ROWS)


# ============================================================ ATS JSON (structured)
ATS = [
    {"applicant_id": "ATS-1", "applicant_full_name": "Subodh Kumar",
     "contact_email": "subodh.kumar@srmist.edu.in", "mobile_no": "9876543210",
     "employer": "Eightfold AI", "role_title": "Software Developer Intern.",
     "city_name": "Chennai", "nation": "India",
     "skill_tags": ["Python", "Java", "React", "Django", "PostgreSQL", "LLMs"]},
    {"applicant_id": "ATS-2", "applicant_full_name": "Vipin Kumar",
     "contact_email": "vp5972@srmist.edu.in", "mobile_no": "+91 9256868234",
     "employer": "Tata Consultancy Services", "role_title": "Software Engineer",
     "city_name": "Bengaluru", "nation": "India",
     "skill_tags": "java, spring boot; sql, git, aws"},  # delimited-string skills
    # Rahul Sharma #2 — DIFFERENT email/phone from csv Rahul → must NOT merge
    {"applicant_id": "ATS-3", "applicant_full_name": "Rahul Sharma",
     "contact_email": "rahul.s@gmail.com", "mobile_no": "+91 93333 44444",
     "employer": "Wipro", "role_title": "Full Stack Developer",
     "city_name": "Pune", "nation": "INDIA", "skill_tags": ["reactjs", "node", "mongodb"]},
    {"applicant_id": "ATS-4", "applicant_full_name": "Ananya Rao",
     "contact_email": "ananya.rao@visionmind.ai", "mobile_no": "+91 95555 66666",
     "employer": "VisionMind AI", "role_title": "ML Engineer",
     "city_name": "Bengaluru", "nation": "India", "skill_tags": ["py", "tensorflow", "nlp"]},
    {"applicant_id": "ATS-5", "applicant_full_name": "Roaunak Patwa",
     "contact_email": "roaunak@gmail.com", "mobile_no": "+91 96666 77777",
     "employer": "Infosys Ltd.", "role_title": "Software Engineer",
     "city_name": "Pune", "nation": "India", "skill_tags": ["java", "spring boot", "docker"]},
    None,                                   # null element → skipped
    "this is not an object",                # non-dict → skipped
    {"applicant_id": "ATS-8", "employer": "Phantom Corp"},   # no name+email → skipped
    # invalid email dropped, kept by name; unknown country "Atlantis" → None
    {"applicant_id": "ATS-9", "applicant_full_name": "Nisha Verma",
     "contact_email": "bademail", "mobile_no": "+91 97777 88888",
     "employer": "Google", "role_title": "SWE", "city_name": "Hyderabad",
     "nation": "Atlantis", "skill_tags": ["golang", "k8s", "gcp"]},
]


def gen_ats() -> None:
    (HERE / "ats.json").write_text(json.dumps(ATS, indent=2), encoding="utf-8")


# ============================================================ LinkedIn (mock JSON)
LINKEDIN = [
    {"profile_id": "LI-subodh", "name": "Subodh Kumar",
     "headline": "Software Developer Intern @ EightFoldAI | AI & Full-Stack",
     "url": "linkedin.com/in/subodh-kumar",
     "location": {"city": "Madras", "country": "India"},
     "experience": [
         {"company": "EightFold AI", "title": "Software Developer Intern",
          "start_date": "May 2025", "end_date": "Present",
          "description": "Built backend APIs and LLM workflows."},
         {"company": "Freelance", "title": "React Developer",
          "start_date": "Jan'24", "end_date": "Apr 2025", "description": ""}],
     "education": [{"institution": "SRM Institute of Science & Technology",
                    "degree": "B.Tech", "field_of_study": "CSE (AI & ML)",
                    "end_date": "2026"}]},
    # Vipin R. Kumar — DIFFERENT name spelling; résumé lacks this URL → stays separate
    {"profile_id": "LI-vipin", "name": "Vipin R. Kumar",
     "headline": "Software Engineer @ TCS | Java | SpringBoot",
     "url": "linkedin.com/in/vipin-r-kumar",
     "location": {"city": "Bangalore", "country": "INDIA"},
     "experience": [
         {"company": "TCS", "title": "SDE", "start_date": "07/2024",
          "end_date": "Current", "description": "Backend APIs in Java & PostgreSQL."},
         {"company": "SRM IST", "title": "Student Developer",
          "start_date": "2022-08", "end_date": "Jun'24", "description": ""}],
     "education": [{"institution": "SRM IST", "degree": "B.Tech",
                    "field_of_study": "Computer Science", "end_date": "2025"}]},
    # Priya — LinkedIn ONLY (singleton → low coverage / low overall_confidence)
    {"profile_id": "LI-priya", "name": "Priya Nair",
     "headline": "UX Designer • Figma • Adobe XD", "url": "linkedin.com/in/priya-nair",
     "location": {"city": "Kochi", "country": "India"},
     "experience": [{"company": "Self Employed", "title": "UX Designer",
                     "start_date": "Jan 2024", "end_date": "Present",
                     "description": "Designed dashboards and mobile apps."}],
     "education": [{"institution": "Creative Design Academy",
                    "degree": "Bachelor of Design", "field_of_study": "UX Design",
                    "end_date": "2023"}]},
    # Michael — LinkedIn only, foreign (country normalization: Canada)
    {"profile_id": "LI-michael", "name": "Michael Torres",
     "headline": "Cloud Architect | AWS | Kubernetes",
     "url": "linkedin.com/in/michael-torres",
     "location": {"city": "Toronto", "country": "Canada"},
     "experience": [{"company": "CloudSphere", "title": "Cloud Architect",
                     "start_date": "2022-05", "end_date": "Present",
                     "description": "Designed scalable cloud platforms."}],
     "education": [{"institution": "University of Toronto", "degree": "B.Sc.",
                    "field_of_study": "Computer Science", "end_date": "2019"}]},
    # Ananya — résumé carries this URL + shared email → ats+resume+linkedin all merge
    {"profile_id": "LI-ananya", "name": "Ananya Rao",
     "headline": "Machine Learning Engineer | NLP | CV",
     "url": "linkedin.com/in/ananya-rao",
     "location": {"city": "Bengaluru", "country": "India"},
     "experience": [{"company": "VisionMind AI", "title": "Machine Learning Engineer",
                     "start_date": "2023-09", "end_date": "Present",
                     "description": "Built transformer models and vector search."}],
     "education": [{"institution": "Indian Institute of Technology", "degree": "M.Tech",
                    "field_of_study": "Artificial Intelligence", "end_date": "2023"}]},
]


def gen_linkedin() -> None:
    (HERE / "linkedin.json").write_text(json.dumps(LINKEDIN, indent=2), encoding="utf-8")


# ============================================================ GitHub fixtures
# email is null on every fixture ON PURPOSE: each github record joins its cluster
# ONLY via the résumé's self-declared github URL (proves link-matching).
GH_PROFILES = {
    "Subodh584": {"login": "Subodh584", "name": "Subodh Kumar", "email": None,
                  "bio": "AI & Full-Stack | building LLM workflows",
                  "location": "Chennai, India", "blog": "subodh.dev"},
    "vipin-Kumar44": {"login": "vipin-Kumar44", "name": "Vipin Kumar", "email": None,
                      "bio": "Backend engineer @ TCS", "location": "Bengaluru", "blog": ""},
    "AbhinandanRoy7": {"login": "AbhinandanRoy7", "name": "Abhinandan Roy", "email": None,
                       "bio": "Systems & high-performance APIs", "location": "Kolkata, India",
                       "blog": ""},
    # Daniel — github ONLY (api-tier singleton; free-text location → country None)
    "danielcooper-dev": {"login": "danielcooper-dev", "name": "Daniel Cooper", "email": None,
                         "bio": "Distributed systems", "location": "Remote / SF",
                         "blog": "daniel.io"},
}
GH_REPOS = {
    "Subodh584": ["Python", "JavaScript", "TypeScript", "HTML", "CSS", None],
    "vipin-Kumar44": ["Java", "Python", "Shell"],
    "AbhinandanRoy7": ["C++", "Python", "C"],
    "danielcooper-dev": ["Go", "Rust", "Python"],
}


def gen_github() -> None:
    GH_FIX.mkdir(exist_ok=True)
    for user, prof in GH_PROFILES.items():
        (GH_FIX / f"{user}_profile.json").write_text(json.dumps(prof, indent=2), encoding="utf-8")
        repos = [{"language": lang} for lang in GH_REPOS[user]]
        (GH_FIX / f"{user}_repos.json").write_text(json.dumps(repos, indent=2), encoding="utf-8")
    (HERE / "github.txt").write_text(
        "# GitHub profiles to ingest — one per line (URL or bare username)\n"
        "https://github.com/Subodh584\n"
        "https://github.com/vipin-Kumar44\n"
        "https://github.com/AbhinandanRoy7\n"
        "danielcooper-dev\n"
        "https://github.com/this-user-does-not-exist-xyz999\n",  # 404 / missing-fixture skip
        encoding="utf-8",
    )


# ============================================================ Résumés (PDF)
RESUME_DOCS = {
    # Subodh — clean sections + both profile links + a prose summary (LLM headline/yoe)
    "r_subodh.pdf": [
        "Subodh Kumar",
        "Email: subodh.kumar@srmist.edu.in    Phone: +91 98765 43210",
        "GitHub: https://github.com/Subodh584",
        "LinkedIn: https://www.linkedin.com/in/subodh-kumar",
        "",
        "Summary",
        "Full-stack and AI engineer with about 1 year of hands-on experience",
        "building backend APIs and LLM-powered workflows at EightFoldAI.",
        "",
        "Skills",
        "Python, Java, React, Django, PostgreSQL, REST APIs, Git, Docker",
        "",
        "Experience",
        "EightFoldAI — Software Developer Intern (May 2025 - Present)",
        "Built candidate data pipelines and LLM extraction workflows.",
    ],
    # Vipin — clean, github link, NO linkedin link (so LI 'Vipin R. Kumar' stays separate)
    "r_vipin.pdf": [
        "Vipin Kumar",
        "Email: vp5972@srmist.edu.in    Phone: +91 9256868234",
        "GitHub: https://github.com/vipin-Kumar44",
        "",
        "Skills",
        "java, spring boot, sql, git, aws, k8s",
        "",
        "Experience",
        "TCS — Software Engineer",
    ],
    # Abhinandan — LINK-ONLY: no email, github link, prose-only skills/headline (LLM)
    "r_abhinandan.pdf": [
        "Abhinandan Roy",
        "Phone: +91 98888 00000",
        "GitHub: https://github.com/AbhinandanRoy7",
        "",
        "Abhinandan is a backend developer with roughly 3 years of experience",
        "in C++ and Python, focused on systems programming and high-performance",
        "APIs. He has built distributed services and contributed to open source.",
    ],
    # Rahul Sharma #2 — email matches ATS-3 (rahul.s@gmail.com), NOT csv Rahul
    "r_rahul.pdf": [
        "Rahul Sharma",
        "Email: rahul.s@gmail.com    Phone: +91 93333 44444",
        "",
        "Skills",
        "reactjs, node, mongodb, express",
    ],
    # Meera — NO email; phone matches csv Meera → name+phone fallback merge
    "r_meera.pdf": [
        "Meera Iyer",
        "Phone: +91 90000 11111",
        "",
        "Skills",
        "Selenium, Java, TestNG, Postman",
    ],
    # Ananya — email (→ats) + linkedin url (→linkedin); prose-only skills (LLM enrich)
    "r_ananya.pdf": [
        "Ananya Rao",
        "Email: ananya.rao@visionmind.ai    Phone: +91 95555 66666",
        "LinkedIn: https://www.linkedin.com/in/ananya-rao",
        "",
        "Ananya is a machine learning engineer with around 4 years of experience",
        "building NLP and computer-vision systems. She works extensively with",
        "Python, PyTorch, TensorFlow and vector search, and has deployed",
        "transformer models to production.",
    ],
    # Karan — the DASHED-UNDERLINE skills bug (#3); email matches csv Karan
    "r_karan.pdf": [
        "Karan Mehta",
        "Email: karan.mehta@example.com    Phone: +91 98888 77766",
        "",
        "Skills",
        "--------------------------- Python Java React Django",
        "GraphQL, REST APIs, TypeScript",
    ],
    # Blank — no name-like line / email / phone → no usable identity → skipped.
    # (first line is a lowercase sentence so the name heuristic rejects it)
    "r_blank.pdf": [
        "this document has been redacted prior to review",
        "all identifying contact information was removed by the recruiter",
        "candidate is seeking opportunities in the software industry",
    ],
}


def gen_resumes() -> None:
    RESUMES.mkdir(exist_ok=True)
    for name, lines in RESUME_DOCS.items():
        write_pdf(RESUMES / name, lines)


def main() -> None:
    # clear old résumés so a renamed roster doesn't leave stragglers
    if RESUMES.exists():
        for old in RESUMES.glob("*.pdf"):
            old.unlink()
    gen_csv()
    gen_ats()
    gen_linkedin()
    gen_github()
    gen_resumes()
    print("real_data regenerated:")
    print(f"  csv.csv         ({len(CSV_ROWS)} rows)")
    print(f"  ats.json        ({len(ATS)} elements)")
    print(f"  linkedin.json   ({len(LINKEDIN)} profiles)")
    print(f"  github.txt + github_fixtures/ ({len(GH_PROFILES)} users)")
    print(f"  resumes/        ({len(RESUME_DOCS)} pdfs)")


if __name__ == "__main__":
    main()


# ============================================================ ROSTER NOTES
# Scenario each candidate exercises (expected end-to-end outcome):
#
#  Subodh Kumar     BEST CASE — csv+ats+resume+github+linkedin all merge into ONE
#                   profile. Email links csv/ats/resume; the résumé's github &
#                   linkedin URLs link the github + linkedin records. Company
#                   "EightFoldAI"/"Eightfold AI"/"EightFold AI" dedup to one
#                   experience (fix #2). Skills corroborated by many sources →
#                   agreement-boosted confidence. High overall_confidence.
#  Vipin Kumar      csv+ats+resume (email) + github (résumé link) → ONE profile.
#                   LinkedIn "Vipin R. Kumar" → SEPARATE (different name, and the
#                   résumé does not carry that linkedin URL). Shows link-matching
#                   only fires on a SHARED url.
#  Abhinandan Roy   LINK-ONLY — résumé (no email) + github joined purely by the
#                   shared github URL. Prose-only résumé → LLM recovers headline/
#                   years/skills (method='llm') when run live.
#  Rahul Sharma     TWO different people, same name: csv (rahul.sharma@corp) vs
#                   ats+resume (rahul.s@gmail). Different email & phone → NOT
#                   merged (2 profiles). Proves no false merge on name.
#  Meera Iyer       NO email; csv + résumé share name+phone → FALLBACK merge →
#                   every confidence capped <=0.5.
#  Ananya Rao       ats + résumé (email) + linkedin (résumé url) → ONE profile.
#                   Prose-only résumé skills → LLM enrichment on top of ats skills.
#  Karan Mehta      csv + résumé; résumé skills have a dashed-underline line →
#                   cleaned to real skills (fix #3), no "----" garbage.
#  Priya Nair       LinkedIn ONLY → singleton; few fields populated → low
#                   overall_confidence (coverage penalty).
#  Michael Torres   LinkedIn ONLY; country "Canada" normalized; api/structured mix.
#  Daniel Cooper    GitHub ONLY → api-tier skills from repo languages; free-text
#                   location kept, country None (never guessed).
#  Nisha Verma      ats only; invalid email dropped (kept by name); country
#                   "Atlantis" → None.
#  Tarun Gill       csv only; invalid email + "not-a-phone" dropped, kept by name.
#  (garbage)        blank csv row, no-identity csv row, null/string/no-identity
#                   ats elements, blank résumé → all skipped, run never crashes.
#
# Normalization coverage: phones (+91 spaced / national / +1 / +44 / invalid),
# countries (India/INDIA/IN/Canada/Atlantis→None), skill aliases (py, k8s, reactjs,
# golang, node, postgres), dates (May 2025/Present/07/2024/Jan'24/2022-08/Jun'24),
# company variants (EightFoldAI vs Eightfold AI), names (casing/initials/spacing).
