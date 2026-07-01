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
