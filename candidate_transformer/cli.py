"""Command-line entry point for the candidate data transformer.

Run:  ``python3 -m candidate_transformer.cli --csv ... --resumes ... [--config ...] [--output ...]``

Feeds input files through the full pipeline (extract → merge → confidence →
project → validate) and writes schema-valid JSON. Requires **at least one
structured source** (``--csv`` / ``--ats-json``) AND **at least one unstructured
source** (``--resumes`` / ``--github-usernames`` / ``--enable-linkedin`` +
``--linkedin``), per the assignment's "one from each group" rule — checked up
front so an obviously invalid invocation fails fast.

``--also`` lets one expensive merge+confidence pass feed multiple configs (the
default/primary config plus each ``--also`` config), each written to its own
file — handy for showing default + custom output from a single run.

Exit codes: ``0`` on success (including partial success — some profiles failed
validation but at least one succeeded); ``1`` on a fail-fast invalid invocation,
a config load failure, or when **every** merged profile failed validation.
Genuinely unexpected exceptions propagate with a normal traceback.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from candidate_transformer.pipeline import get_scored_profiles, project_and_validate
from candidate_transformer.project.config import ConfigError, default_config, load_config

logger = logging.getLogger("candidate_transformer.cli")


def _load_env() -> None:
    """Auto-load environment variables from a ``.env`` file, if python-dotenv is
    installed. Looks first at ``candidate_transformer/.env`` (next to this file —
    where the project's .env lives even when you run from the repo root), then at
    any ``.env`` in the current dir / its parents. Real shell exports always win
    (``override=False``); a missing python-dotenv just skips this silently.

    Recognized keys: ``MISTRAL_API_KEY`` (résumé LLM tier),
    ``GITHUB_TOKEN`` (raises the GitHub API rate limit).
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        logger.debug("python-dotenv not installed; skipping .env autoload")
        return
    load_dotenv(Path(__file__).resolve().parent / ".env")  # candidate_transformer/.env
    load_dotenv()  # also pick up a .env in cwd / parents, if any


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="candidate_transformer.cli",
        description="Transform messy multi-source candidate data into canonical profiles.",
    )
    # structured sources
    p.add_argument("--csv", metavar="PATH", help="Recruiter CSV export.")
    p.add_argument("--ats-json", metavar="PATH", help="ATS JSON blob.")
    # unstructured sources
    p.add_argument("--resumes", nargs="+", metavar="PATH", help="Resume files (PDF/DOCX).")
    p.add_argument("--github-usernames", metavar="PATH",
                   help="Text file of GitHub usernames/URLs (one per line).")
    p.add_argument("--github-fixture-dir", metavar="PATH",
                   help="If given, GitHub runs in offline fixture mode from this dir.")
    p.add_argument("--enable-linkedin", action="store_true",
                   help="Enable the LinkedIn mock adapter (local fixtures only, never scraping).")
    p.add_argument("--linkedin", metavar="PATH",
                   help="LinkedIn mock JSON fixture (only used with --enable-linkedin).")
    # config / behavior
    p.add_argument("--config", metavar="PATH",
                   help="Projection config JSON (default schema used if omitted).")
    p.add_argument("--also", action="append", metavar="PATH", default=[],
                   help="Additional projection config(s) to run against the same profiles "
                        "(repeatable). Each writes its own output file.")
    p.add_argument("--llm-cache-dir", metavar="PATH",
                   help="Cached LLM responses dir (offline deterministic resume LLM tier).")
    p.add_argument("--output", metavar="PATH",
                   help="Output JSON path (stdout if omitted).")
    return p


def _has_structured(args) -> bool:
    return bool(args.csv or args.ats_json)


def _has_unstructured(args) -> bool:
    return bool(args.resumes or args.github_usernames or (args.enable_linkedin and args.linkedin))


def _summary_line(label: str, summary: dict, out_target: str) -> str:
    n_sources = len(summary.get("sources", {}))
    return (
        f"[{label}] Processed {n_sources} source(s), "
        f"{summary.get('raw_records_total', 0)} raw records, "
        f"{summary.get('profiles_merged', 0)} unique candidates, "
        f"{summary.get('profiles_valid', 0)} valid / {summary.get('profiles_failed', 0)} failed, "
        f"output → {out_target}"
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    _load_env()  # load .env (MISTRAL_API_KEY / GITHUB_TOKEN) before any source runs
    args = _build_parser().parse_args(argv)

    # --- fail fast: require one structured AND one unstructured source ---
    if not (_has_structured(args) and _has_unstructured(args)):
        print(
            "error: need at least one structured source (--csv / --ats-json) AND at least "
            "one unstructured source (--resumes / --github-usernames / --enable-linkedin "
            "with --linkedin).",
            file=sys.stderr,
        )
        return 1

    sources = {
        "csv": args.csv,
        "ats_json": args.ats_json,
        "resumes": args.resumes or [],
        "github_usernames_file": args.github_usernames,
        "github_fixture_dir": args.github_fixture_dir,
        "linkedin": args.linkedin,
    }

    # --- extract → merge → confidence (the one expensive pass, reused by all configs) ---
    profiles, extract_summary = get_scored_profiles(
        sources, llm_cache_dir=args.llm_cache_dir, enable_linkedin=args.enable_linkedin)

    # --- load configs (a bad config is a loud startup failure → clean exit 1) ---
    primary_label = Path(args.config).stem if args.config else "default"
    try:
        configs: list[tuple[str, object]] = [
            (primary_label, load_config(args.config) if args.config else default_config())
        ]
        for also_path in args.also:
            configs.append((Path(also_path).stem, load_config(also_path)))
    except (ConfigError, FileNotFoundError) as exc:
        print(f"error: failed to load config: {exc}", file=sys.stderr)
        return 1

    multi = len(configs) > 1
    out_stem = None
    if args.output:
        op = Path(args.output)
        out_stem = op.with_suffix("")  # strip .json for suffixed multi-config names

    total_valid = 0
    stdout_payload: dict[str, list[dict]] = {}

    for label, cfg in configs:
        results, proj_summary = project_and_validate(profiles, cfg)
        summary = {**extract_summary, **proj_summary}
        total_valid += proj_summary["profiles_valid"]

        if args.output:
            if multi:
                target = f"{out_stem}_{label}.json"
            else:
                target = str(args.output)
            Path(target).write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
            print(_summary_line(label, summary, target), file=sys.stderr)
        else:
            if multi:
                stdout_payload[label] = results  # combine; emitted as one JSON object below
            else:
                print(json.dumps(results, indent=2, ensure_ascii=False))
            print(_summary_line(label, summary, "stdout"), file=sys.stderr)

    if not args.output and multi:
        # Keep stdout a single valid JSON document: {config_label: [profiles...]}
        print(json.dumps(stdout_payload, indent=2, ensure_ascii=False))

    # --- exit code: 1 only if profiles existed but EVERY one failed across all configs ---
    if profiles and total_valid == 0:
        print("error: all profiles failed validation — no valid output produced.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
