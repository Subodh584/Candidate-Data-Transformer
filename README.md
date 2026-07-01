# Running Guide

Run everything from the project root (`EightFoldAI/`).

## Setup (once)
```bash
pip install -r candidate_transformer/requirements.txt
```

## Option A — CLI
Reproduces the default + custom output, fully offline (no keys/network):
```bash
python3 -m candidate_transformer.cli \
  --csv candidate_transformer/sample_data/real_data/csv.csv \
  --ats-json candidate_transformer/sample_data/real_data/ats.json \
  --resumes candidate_transformer/sample_data/real_data/resumes/*.pdf \
  --github-usernames candidate_transformer/sample_data/real_data/github.txt \
  --github-fixture-dir candidate_transformer/sample_data/real_data/github_fixtures \
  --enable-linkedin --linkedin candidate_transformer/sample_data/real_data/linkedin.json \
  --config candidate_transformer/sample_data/real_data/configs/full_with_provenance.json \
  --also candidate_transformer/sample_data/real_data/configs/contact_only.json \
  --output out.json
```
Writes `out_full_with_provenance.json` and `out_contact_only.json`; the summary (28 raw → 15 candidates) prints to the terminal.

## Option B — UI
```bash
streamlit run candidate_transformer/ui.py
```
Then in the browser:
1. Upload from `candidate_transformer/sample_data/real_data/`: `csv.csv`, `ats.json`, all `resumes/*.pdf`, `github.txt`, `linkedin.json`.
2. Keep **GitHub: offline fixtures** ON (path already = `real_data/github_fixtures`) and **Résumé LLM: offline sample cache** ON.
3. Click **▶ Run pipeline** (28 raw → 15 candidates).
4. Under **3 · Output config**, switch between `Default`, `contact_only`, `ats_export`, … to reshape the output instantly.

## Optional — live LLM
Set `MISTRAL_API_KEY` in `candidate_transformer/.env`, then drop `--llm-cache-dir` (CLI) / uncheck the LLM cache box (UI) to enrich résumé headline/skills.

## Demo (UI walkthrough)

**1. Run summary** — 28 raw records → 15 unique candidates; garbage rows skipped, per-source counts shown.
![Run summary](docs/screenshots/01-run-summary.png)

**2. Candidate profile** — normalized fields, plus each skill with its sources and confidence (GitHub contributes JavaScript/TypeScript/HTML/CSS at 0.6; Python is 1.0 where sources agree).
![Profile fields and skills](docs/screenshots/02-profile-fields.png)

**3. Experience & provenance** — company spelling variants deduped, education, and full provenance: every field traced to a source, method, and confidence.
![Experience, education, provenance](docs/screenshots/03-profile-provenance.png)

**4. Projected output JSON** — the canonical records shaped by a projection config.
![Projected output JSON](docs/screenshots/04-projected-output.png)

**5. Runtime output config** — pick a preset (contact_only, ats_export, full_with_provenance, …) to reshape the output instantly, with no pipeline re-run.
![Output config presets](docs/screenshots/05-config-presets.png)

**6. Custom config (`contact_only`)** — a slim, remapped output: name, email, phone, city, github, linkedin.
![Contact-only output](docs/screenshots/06-contact-only-output.png)
