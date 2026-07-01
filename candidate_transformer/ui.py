"""Simple Streamlit UI for the Candidate Data Transformer.

A pure-Python upload-and-view front end over the same pipeline the CLI uses
(extract → merge → confidence → project → validate). Upload your source files,
click Run, and see one clean canonical profile per candidate.

The expensive part (extract → merge → confidence) runs ONCE on "Run pipeline"
and is cached in session state. After that, changing the output config
re-projects the cached profiles INSTANTLY — no pipeline re-run.

Run it from the project root (``EightFoldAI/``):

    streamlit run candidate_transformer/ui.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

# --- make the `candidate_transformer` package importable under `streamlit run` ---
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import streamlit as st

from candidate_transformer.cli import _load_env
from candidate_transformer.model.canonical import CanonicalProfile
from candidate_transformer.pipeline import get_scored_profiles, project_and_validate
from candidate_transformer.project.config import ConfigError, default_config, load_config

_SAMPLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_data")
_CONFIG_DIR = os.path.join(_SAMPLE_DIR, "real_data", "configs")

_load_env()  # MISTRAL_API_KEY / GITHUB_TOKEN from candidate_transformer/.env

st.set_page_config(page_title="Candidate Data Transformer", page_icon="🧩", layout="wide")

NOT_SURE = ":red[**not sure**]"  # shown (red) wherever a value is honestly missing


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _save(uploaded, tmpdir: str) -> str:
    path = os.path.join(tmpdir, uploaded.name)
    with open(path, "wb") as fh:
        fh.write(uploaded.getbuffer())
    return path


def _conf_badge(value) -> str:
    if value is None:
        return "—"
    dot = "🟢" if value >= 0.8 else "🟡" if value >= 0.5 else "🔴"
    return f"{dot} {value:.2f}"


def _val(value) -> None:
    """Render a scalar value, or a red 'not sure' if it's missing/empty."""
    if value is None or value == "" or value == [] or value == {}:
        st.markdown(NOT_SURE)
    else:
        st.write(value)


def _ns(v):
    """For table cells: substitute a 'not sure' string for a missing value."""
    return v if v not in (None, "") else "not sure"


def _list_presets() -> list[str]:
    if not os.path.isdir(_CONFIG_DIR):
        return []
    return sorted(f for f in os.listdir(_CONFIG_DIR) if f.endswith(".json"))


def _resolve_config(choice: str, uploaded_cfg):
    """Return (ProjectionConfig | None, error str | None, label)."""
    if choice == "Default (full schema)":
        return default_config(), None, "default schema"
    if choice == "Upload custom…":
        if uploaded_cfg is None:
            return default_config(), None, "default schema (no file uploaded yet)"
        try:
            with tempfile.TemporaryDirectory() as t:
                p = os.path.join(t, uploaded_cfg.name)
                with open(p, "wb") as fh:
                    fh.write(uploaded_cfg.getbuffer())
                return load_config(p), None, uploaded_cfg.name
        except (ConfigError, FileNotFoundError) as exc:
            return None, str(exc), uploaded_cfg.name
    # a preset filename
    try:
        return load_config(os.path.join(_CONFIG_DIR, choice)), None, choice
    except (ConfigError, FileNotFoundError) as exc:
        return None, str(exc), choice


def _render_profile(profile: CanonicalProfile) -> None:
    """Neat per-candidate view drawn from the canonical record."""
    name = profile.full_name or "(name unknown)"
    title = f"**{name}**  ·  overall confidence {_conf_badge(profile.overall_confidence)}"
    with st.expander(title, expanded=False):
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**Emails**"); _val(profile.emails)
            st.markdown("**Phones**"); _val(profile.phones)
        with c2:
            st.markdown("**Location**")
            loc = profile.location and ", ".join(
                x for x in (profile.location.city, profile.location.region,
                            profile.location.country) if x
            )
            _val(loc)
            st.markdown("**Headline**"); _val(profile.headline)
            st.markdown("**Years experience**"); _val(profile.years_experience)
        with c3:
            st.markdown("**Links**")
            lk = profile.links
            links = {k: v for k, v in {
                "linkedin": lk.linkedin, "github": lk.github, "portfolio": lk.portfolio,
            }.items() if v}
            if lk.other:
                links["other"] = lk.other
            _val(links)

        if profile.skills:
            st.markdown("**Skills**")
            st.dataframe(
                [{"skill": s.name, "confidence": s.confidence, "sources": ", ".join(s.sources)}
                 for s in profile.skills],
                width="stretch", hide_index=True,
            )
        if profile.experience:
            st.markdown("**Experience**")
            st.dataframe(
                [{"company": _ns(e.company), "title": _ns(e.title), "start": _ns(e.start),
                  "end": _ns(e.end), "confidence": e.confidence, "sources": ", ".join(e.sources)}
                 for e in profile.experience],
                width="stretch", hide_index=True,
            )
        if profile.education:
            st.markdown("**Education**")
            st.dataframe(
                [{"institution": _ns(e.institution), "degree": _ns(e.degree), "field": _ns(e.field),
                  "end_year": _ns(e.end_year), "confidence": e.confidence,
                  "sources": ", ".join(e.sources)}
                 for e in profile.education],
                width="stretch", hide_index=True,
            )

        st.markdown("**Provenance (where each field came from)**")
        if profile.provenance:
            st.dataframe([p.model_dump() for p in profile.provenance],
                         width="stretch", hide_index=True)
        else:
            _val(None)


# --------------------------------------------------------------------------- #
# sidebar — inputs
# --------------------------------------------------------------------------- #
st.title("🧩 Candidate Data Transformer")
st.caption("Upload messy candidate data from multiple sources → get one clean, "
           "deduplicated, confidence-scored profile per person.")

with st.sidebar:
    st.header("1 · Upload sources")
    st.caption("Provide **at least one structured** and **one unstructured** source.")
    st.subheader("Structured")
    csv_file = st.file_uploader("Recruiter CSV", type=["csv"])
    ats_file = st.file_uploader("ATS JSON", type=["json"])
    st.subheader("Unstructured")
    resume_files = st.file_uploader("Résumés (PDF / DOCX)", type=["pdf", "docx"],
                                    accept_multiple_files=True)
    github_file = st.file_uploader("GitHub usernames (.txt)", type=["txt"])
    linkedin_file = st.file_uploader("LinkedIn mock (JSON)", type=["json"], key="linkedin")

    st.header("2 · Options")
    use_gh_fixtures = st.checkbox(
        "GitHub: offline fixtures", value=True,
        help="Use cached GitHub fixture files instead of live API calls. "
             "Uncheck to hit the live API (set GITHUB_TOKEN in .env).")
    gh_fixture_dir = st.text_input(
        "GitHub fixtures folder",
        value=os.path.join(_SAMPLE_DIR, "real_data", "github_fixtures"),
        help="Folder with {user}_profile.json / {user}_repos.json. Only used when "
             "'offline fixtures' is on.",
        disabled=not use_gh_fixtures)
    use_llm_cache = st.checkbox(
        "Résumé LLM: offline sample cache", value=True,
        help="Cached LLM answers for the SAMPLE résumés. For your own résumés, "
             "uncheck and set MISTRAL_API_KEY in .env for live extraction.")

    run = st.button("▶ Run pipeline", type="primary", width="stretch")
    st.caption("Run once. Then change the output config below — it re-shapes the "
               "result instantly, no re-run.")


# --------------------------------------------------------------------------- #
# RUN (button-gated): the expensive pass → cache scored profiles in session state
# --------------------------------------------------------------------------- #
if run:
    if not (bool(csv_file or ats_file) and bool(resume_files or github_file or linkedin_file)):
        st.error("Need at least one **structured** source (CSV / ATS JSON) AND one "
                 "**unstructured** source (résumé / GitHub / LinkedIn).")
        st.stop()
    with tempfile.TemporaryDirectory() as tmp:
        sources = {
            "csv": _save(csv_file, tmp) if csv_file else None,
            "ats_json": _save(ats_file, tmp) if ats_file else None,
            "resumes": [_save(f, tmp) for f in resume_files] if resume_files else [],
            "github_usernames_file": _save(github_file, tmp) if github_file else None,
            "github_fixture_dir": (gh_fixture_dir.strip() or None)
                                  if (github_file and use_gh_fixtures) else None,
            "linkedin": _save(linkedin_file, tmp) if linkedin_file else None,
        }
        if sources["github_fixture_dir"] and not os.path.isdir(sources["github_fixture_dir"]):
            st.warning(f"GitHub fixtures folder not found: `{sources['github_fixture_dir']}` — "
                       "every GitHub user will be skipped.")
        llm_cache = os.path.join(_SAMPLE_DIR, "llm_fixtures") if use_llm_cache else None
        with st.spinner("Extracting, merging, scoring…"):
            profiles, extract_summary = get_scored_profiles(
                sources, llm_cache_dir=llm_cache, enable_linkedin=bool(linkedin_file))
    # cache the FULLY-SCORED canonical profiles (in-memory; no temp files needed now)
    st.session_state["profiles"] = profiles
    st.session_state["extract_summary"] = extract_summary


# --------------------------------------------------------------------------- #
# OUTPUT config (runtime): re-projects the cached profiles on every interaction
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.header("3 · Output config")
    st.caption("Reshapes the output at runtime — changing it does NOT re-run the pipeline.")
    options = ["Default (full schema)"] + _list_presets() + ["Upload custom…"]
    config_choice = st.selectbox("Config", options,
                                 help="Pick a preset from real_data/configs/, the full "
                                      "default schema, or upload your own JSON.")
    uploaded_cfg = None
    if config_choice == "Upload custom…":
        uploaded_cfg = st.file_uploader("Projection config (JSON)", type=["json"], key="cfg")


# --------------------------------------------------------------------------- #
# MAIN: render from cached profiles every rerun
# --------------------------------------------------------------------------- #
if "profiles" not in st.session_state:
    st.info("⬅ Upload your files in the sidebar and click **Run pipeline**.\n\n"
            "Bundled curated dataset: `candidate_transformer/sample_data/real_data/` "
            "(csv.csv, ats.json, resumes/, github.txt + github_fixtures/, linkedin.json).")
    st.stop()

profiles = st.session_state["profiles"]
extract_summary = st.session_state["extract_summary"]

cfg, cfg_err, cfg_label = _resolve_config(config_choice, uploaded_cfg)
results, proj_summary = ([], {"profiles_valid": 0, "profiles_failed": 0})
if cfg is not None:
    results, proj_summary = project_and_validate(profiles, cfg)

# ---- summary ----
st.subheader("Run summary")
m1, m2, m3, m4 = st.columns(4)
m1.metric("Raw records", extract_summary["raw_records_total"])
m2.metric("Unique candidates", extract_summary["profiles_merged"])
m3.metric("Valid output", proj_summary["profiles_valid"])
m4.metric("Failed validation", proj_summary["profiles_failed"])
st.caption("Per-source records parsed: " + (
    ", ".join(f"{k}: {v}" for k, v in extract_summary["sources"].items()) or "none"))

if cfg_err:
    st.error(f"Config error (showing no projected output): {cfg_err}")

if not profiles:
    st.warning("No candidates were parsed from the uploaded sources.")
    st.stop()

# ---- per-candidate view (from the canonical records — unaffected by config) ----
st.subheader(f"Candidates ({len(profiles)})")
for profile in profiles:
    _render_profile(profile)

# ---- projected output (live, reshaped by the chosen config) ----
st.subheader("Projected output JSON")
st.caption(f"Shaped by: **{cfg_label}**  ·  {len(results)} valid / "
           f"{proj_summary['profiles_failed']} failed validation")
st.json(results, expanded=False)
st.download_button("⬇ Download output JSON",
                   data=json.dumps(results, indent=2, ensure_ascii=False),
                   file_name="profiles.json", mime="application/json", width="stretch")
