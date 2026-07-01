"""End-to-end pipeline orchestration — wire all 8 prior modules into one run.

Stages (the locked order): **extract+normalize → match/merge → confidence →
project → validate**.

- Adapters (`sources/`) parse + normalize-at-ingest → ``RawCandidate``s.
- ``merge.resolver.merge_all`` groups + collapses them →
  ``(CanonicalProfile, match_method)`` pairs.
- ``merge.confidence.score_all`` fills every confidence number.
- ``project.projector.project`` reshapes each profile per the runtime config.
- ``project.validator.validate_or_raise`` checks each output against the config.

Robustness contract (assignment "a missing/garbage source must not crash the
run"): every adapter ``parse()`` is wrapped — a catastrophic file-level failure
(missing/unreadable file, bad GitHub config, network error) is logged and that
source contributes zero records; the run continues. Row/record-level garbage is
already skipped inside the adapters.

Per-profile failure policy (resolved by the owner for M9): a
``MissingRequiredFieldError`` / ``SchemaValidationError`` during project/validate
is logged (with the offending ``candidate_id``) and that one profile is dropped;
the batch continues. The caller (CLI) exits non-zero only if **every** profile
failed (zero valid output is a real failure) — partial success is success.

The module is split so multiple configs can reuse one expensive
merge+confidence pass:
- :func:`get_scored_profiles` — extract→merge→confidence (the costly part).
- :func:`project_and_validate` — project+validate one config (cheap, repeatable).
- :func:`run_pipeline` — composes both for the single-config case.
"""

from __future__ import annotations

import logging
from typing import Optional

from candidate_transformer.merge.confidence import score_all
from candidate_transformer.merge.resolver import merge_all
from candidate_transformer.model.canonical import CanonicalProfile
from candidate_transformer.model.raw_candidate import RawCandidate
from candidate_transformer.project.config import default_config, load_config
from candidate_transformer.project.projector import MissingRequiredFieldError, project
from candidate_transformer.project.validator import SchemaValidationError, validate_or_raise
from candidate_transformer.sources.ats_json_source import ATSJsonSource
from candidate_transformer.sources.csv_source import CSVSource
from candidate_transformer.sources.github_source import GitHubSource
from candidate_transformer.sources.linkedin_mock_source import LinkedInMockSource
from candidate_transformer.sources.resume_source import ResumeSource

logger = logging.getLogger(__name__)


def _safe_parse(label: str, parse_fn) -> list[RawCandidate]:
    """Run one adapter parse under the robustness contract: a catastrophic
    file-level failure is logged and treated as zero records (never crashes)."""
    try:
        records = parse_fn()
        logger.info("%s: %d record(s)", label, len(records))
        return records
    except Exception as exc:  # file-level catastrophic failure — degrade, don't crash
        logger.error("%s: parse failed (%s) — treating as 0 records", label, exc)
        return []


def get_scored_profiles(
    sources: dict,
    llm_cache_dir: Optional[str] = None,
    enable_linkedin: bool = False,
) -> tuple[list[CanonicalProfile], dict]:
    """Run extract→merge→confidence. Returns (scored profiles, extract summary).

    ``sources`` keys: ``csv``, ``ats_json``, ``resumes`` (list), ``linkedin``,
    ``github_usernames_file``, ``github_fixture_dir``.
    """
    counts: dict[str, int] = {}
    all_raw: list[RawCandidate] = []

    if sources.get("csv"):
        recs = _safe_parse("csv", lambda: CSVSource().parse(sources["csv"]))
        counts["csv"] = len(recs)
        all_raw += recs

    if sources.get("ats_json"):
        recs = _safe_parse("ats_json", lambda: ATSJsonSource().parse(sources["ats_json"]))
        counts["ats_json"] = len(recs)
        all_raw += recs

    if sources.get("resumes"):
        resume_total = 0
        for path in sources["resumes"]:
            recs = _safe_parse(
                f"resume[{path}]",
                lambda p=path: ResumeSource(
                    use_llm=True, llm_cached_responses_dir=llm_cache_dir
                ).parse(p),
            )
            resume_total += len(recs)
            all_raw += recs
        counts["resume"] = resume_total

    if sources.get("github_usernames_file"):
        fixture_dir = sources.get("github_fixture_dir")
        recs = _safe_parse(
            "github",
            lambda: (
                GitHubSource(use_fixture=True, fixture_dir=fixture_dir)
                if fixture_dir
                else GitHubSource()
            ).parse(sources["github_usernames_file"]),
        )
        counts["github"] = len(recs)
        all_raw += recs

    # LinkedIn: only ever runs behind the explicit --enable-linkedin gate (ToS).
    if enable_linkedin:
        li_path = sources.get("linkedin")
        if not li_path:
            logger.warning("--enable-linkedin set but no linkedin fixture path given — skipping")
        else:
            recs = _safe_parse("linkedin", lambda: LinkedInMockSource().parse(li_path))
            counts["linkedin"] = len(recs)
            all_raw += recs

    if not all_raw:
        logger.info("no input records parsed from any source — empty result")
        return [], {"sources": counts, "raw_records_total": 0, "profiles_merged": 0}

    profiles = score_all(merge_all(all_raw))
    logger.info("merged %d raw record(s) into %d unique candidate(s)", len(all_raw), len(profiles))
    return profiles, {
        "sources": counts,
        "raw_records_total": len(all_raw),
        "profiles_merged": len(profiles),
    }


def project_and_validate(profiles: list[CanonicalProfile], config) -> tuple[list[dict], dict]:
    """Project + validate every profile against ``config`` (read-only on profiles).

    Per-profile failures are logged and dropped; the batch continues. Returns
    (valid output dicts, {profiles_valid, profiles_failed})."""
    results: list[dict] = []
    failed = 0
    for profile in profiles:
        try:
            output = project(profile, config)
            validate_or_raise(output, config)
            results.append(output)
        except (MissingRequiredFieldError, SchemaValidationError) as exc:
            logger.warning("profile %s dropped — failed projection/validation: %s",
                           profile.candidate_id, exc)
            failed += 1
    return results, {"profiles_valid": len(results), "profiles_failed": failed}


def run_pipeline(
    sources: dict,
    config_path: Optional[str] = None,
    llm_cache_dir: Optional[str] = None,
    enable_linkedin: bool = False,
) -> tuple[list[dict], dict]:
    """Full single-config run. Returns (valid output dicts, summary dict)."""
    profiles, extract_summary = get_scored_profiles(sources, llm_cache_dir, enable_linkedin)

    # A bad config is a LOUD startup failure: let ConfigError / FileNotFoundError
    # propagate uncaught (the CLI boundary converts them to a clean exit(1)).
    config = load_config(config_path) if config_path else default_config()

    results, proj_summary = project_and_validate(profiles, config)
    summary = {**extract_summary, **proj_summary}
    return results, summary


# --------------------------------------------------------------------------- #
# Final integration self-test: the whole project, end-to-end, on the real
# sample_data/ fixtures. (Documented choice: lives here in pipeline.py __main__.)
# Run: python3 -m candidate_transformer.pipeline
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import json
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    here = Path(__file__).resolve()
    repo_root = here.parents[1]
    data = here.parents[0] / "sample_data"

    base_sources = {
        "csv": str(data / "sample_recruiter.csv"),
        "ats_json": str(data / "sample_ats.json"),
        "resumes": [str(data / "sample_resume_clean.pdf"), str(data / "sample_resume_messy.docx")],
        "github_usernames_file": str(data / "sample_github_usernames.txt"),
        "github_fixture_dir": str(data / "github_fixtures"),
        "linkedin": str(data / "sample_linkedin.json"),
    }
    llm_cache = str(data / "llm_fixtures")

    with tempfile.TemporaryDirectory() as tmp:
        # a small custom config resembling the PDF's example
        custom_cfg_path = Path(tmp) / "custom.json"
        custom_cfg_path.write_text(json.dumps({
            "fields": [
                {"path": "full_name", "type": "string", "required": True},
                {"path": "primary_email", "from": "emails[0]", "type": "string", "required": True},
                {"path": "phone", "from": "phones[0]", "type": "string", "normalize": "E164"},
                {"path": "skills", "from": "skills[].name", "type": "string[]", "normalize": "canonical"},
            ],
            "include_confidence": True,
            "on_missing": "null",
        }), encoding="utf-8")

        # --- 1. default config end-to-end ---
        default_out, default_summary = run_pipeline(
            base_sources, config_path=None, llm_cache_dir=llm_cache, enable_linkedin=True)
        print("\nDEFAULT summary:", default_summary)
        assert default_summary["profiles_valid"] > 0, "default config produced no valid profiles"

        # --- 2. custom config end-to-end (reuse would be via CLI; here run fresh) ---
        custom_out, custom_summary = run_pipeline(
            base_sources, config_path=str(custom_cfg_path), llm_cache_dir=llm_cache, enable_linkedin=True)
        print("CUSTOM summary:", custom_summary)
        assert custom_summary["profiles_valid"] > 0, "custom config produced no valid profiles"

        # --- 3. the two output shapes must visibly differ (config actually reshapes) ---
        default_keys = set(default_out[0].keys())
        custom_keys = set(custom_out[0].keys())
        assert default_keys != custom_keys, (default_keys, custom_keys)
        assert "primary_email" in custom_keys and "primary_email" not in default_keys
        assert "location" in default_keys and "location" not in custom_keys
        print(f"shapes differ OK — default keys={sorted(default_keys)}")
        print(f"                  custom  keys={sorted(custom_keys)}")

        # --- 4. ROBUSTNESS: a broken source path mixed with valid ones → partial result ---
        broken = dict(base_sources)
        broken["csv"] = str(data / "DOES_NOT_EXIST.csv")  # catastrophic, must be tolerated
        robust_out, robust_summary = run_pipeline(
            broken, config_path=None, llm_cache_dir=llm_cache, enable_linkedin=True)
        print("ROBUST (broken csv) summary:", robust_summary)
        assert robust_summary["profiles_valid"] > 0, "broken source aborted the whole run!"
        assert robust_summary["sources"].get("csv", 0) == 0  # the broken source contributed 0
        print("robustness OK — broken source tolerated, run completed with partial results")

        # --- 5. exercise the actual CLI via subprocess (full invocation) ---
        cli_out_path = Path(tmp) / "cli_profiles.json"
        cmd = [
            sys.executable, "-m", "candidate_transformer.cli",
            "--csv", base_sources["csv"],
            "--ats-json", base_sources["ats_json"],
            "--resumes", *base_sources["resumes"],
            "--github-usernames", base_sources["github_usernames_file"],
            "--github-fixture-dir", base_sources["github_fixture_dir"],
            "--enable-linkedin", "--linkedin", base_sources["linkedin"],
            "--llm-cache-dir", llm_cache,
            "--config", str(custom_cfg_path),
            "--output", str(cli_out_path),
        ]
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True)
        print("\n--- CLI stderr (summary + logs) ---")
        print(proc.stderr.strip()[-600:])
        assert proc.returncode == 0, f"CLI exited {proc.returncode}\n{proc.stderr}"
        assert cli_out_path.exists(), "CLI did not write the output file"
        cli_json = json.loads(cli_out_path.read_text(encoding="utf-8"))
        assert isinstance(cli_json, list) and len(cli_json) > 0
        assert "primary_email" in cli_json[0]  # the custom config was applied
        print("CLI subprocess OK — wrote valid JSON list to", cli_out_path.name)

    print("\npipeline.py end-to-end self-test passed")
