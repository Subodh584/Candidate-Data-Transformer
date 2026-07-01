"""GitHub source adapter.

Reads a ``.txt`` file of GitHub profile URLs / bare usernames (one per line;
blank lines and ``#`` comments skipped), and for each user fetches the public
profile and repo list, mapping them into a :class:`RawCandidate`.

Two modes, chosen by constructor flag:

- **Live** (default): hits ``api.github.com``.
- **Fixture** (``use_fixture=True, fixture_dir=...``): reads cached
  ``{username}_profile.json`` / ``{username}_repos.json`` from ``fixture_dir``
  instead. This exists for **deterministic, offline, rate-limit-free** runs —
  the self-test and demo can't depend on live GitHub access (someone else's
  machine has no token, hits rate limits, and the API data drifts), so the
  assignment's determinism requirement is met by parsing fixtures with the exact
  same code path as live responses.

Error policy (per the ``SourceAdapter`` contract):
- **404 / user-not-found** → logged warning, skip that user, continue. In
  fixture mode a missing fixture file is treated the same way (so the offline
  self-test can exercise the not-found path).
- **403 rate-limit** → logged warning, skip that user, continue.
- **Network/connection failure** (can't reach the API at all) → catastrophic,
  propagates for the M9 orchestrator to catch.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from candidate_transformer.model.raw_candidate import RawCandidate, RawLinks, RawLocation
from candidate_transformer.normalize.skills import normalize_skill
from candidate_transformer.normalize.text import normalize_email, normalize_name
from candidate_transformer.sources.base import SourceAdapter

logger = logging.getLogger(__name__)

SOURCE_NAME = "github"
API_BASE = "https://api.github.com"
# Optional personal-access token (read from the environment / .env). Unauthenticated
# requests are limited to ~60/hour; a token raises this to ~5000/hour. Live mode
# works without one — the token is purely a rate-limit lift.
TOKEN_ENV = "GITHUB_TOKEN"


def _gh_headers() -> dict[str, str]:
    """Request headers for the GitHub API, adding bearer auth iff a token is set."""
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get(TOKEN_ENV)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class GitHubSource(SourceAdapter):
    """Adapter for public GitHub profiles."""

    def __init__(self, use_fixture: bool = False, fixture_dir: str | None = None):
        self.use_fixture = use_fixture
        self.fixture_dir = Path(fixture_dir) if fixture_dir else None
        if self.use_fixture and self.fixture_dir is None:
            raise ValueError("fixture_dir is required when use_fixture=True")

    # ------------------------------------------------------------------ public
    def parse(self, input_path: str) -> list[RawCandidate]:
        """Parse the username list at ``input_path`` into ``RawCandidate`` records."""
        candidates: list[RawCandidate] = []
        with open(input_path, encoding="utf-8") as fh:
            lines = fh.readlines()

        for raw_line in lines:
            username = self._extract_username(raw_line)
            if username is None:
                continue

            profile = self._get_profile(username)
            if profile is None:  # 404 / rate-limited / missing fixture → skip
                continue
            repos = self._get_repos(username) or []

            candidates.append(self._build_candidate(username, profile, repos))

        return candidates

    # --------------------------------------------------------------- username
    @staticmethod
    def _extract_username(line: str) -> str | None:
        """Reduce a URL or bare username line to a username, or ``None`` to skip."""
        line = line.strip()
        if not line or line.startswith("#"):
            return None
        # Strip everything up to and including 'github.com/' if present.
        marker = "github.com/"
        if marker in line:
            line = line.split(marker, 1)[1]
        # Take the first path segment (drops trailing slashes / sub-paths).
        username = line.strip("/").split("/")[0].strip()
        return username or None

    # ---------------------------------------------------------------- fetch
    def _get_profile(self, username: str) -> dict | None:
        """Return the profile dict, or ``None`` if not found / rate-limited."""
        if self.use_fixture:
            return self._read_fixture(f"{username}_profile.json")
        return self._http_get_json(f"{API_BASE}/users/{username}", username)

    def _get_repos(self, username: str) -> list | None:
        """Return the repo list, or ``None`` if not found / rate-limited."""
        if self.use_fixture:
            data = self._read_fixture(f"{username}_repos.json")
            return data if isinstance(data, list) else None
        return self._http_get_json(f"{API_BASE}/users/{username}/repos", username)

    def _read_fixture(self, filename: str):
        """Read a fixture JSON file. Missing file → ``None`` (treated as 404)."""
        path = self.fixture_dir / filename
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except FileNotFoundError:
            logger.warning("%s: fixture %s not found — skipping user", SOURCE_NAME, path)
            return None

    def _http_get_json(self, url: str, username: str):
        """GET ``url`` and return parsed JSON.

        ``None`` (skip) on 404 / 403-rate-limit / other non-200. Network errors
        are NOT caught here — they propagate as catastrophic per the contract.
        """
        import requests  # lazy: only needed in live mode

        resp = requests.get(url, headers=_gh_headers(), timeout=10)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 404:
            logger.warning("%s: user '%s' not found (404) — skipping", SOURCE_NAME, username)
            return None
        if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
            logger.warning("%s: rate-limited fetching '%s' (403) — skipping", SOURCE_NAME, username)
            return None
        logger.warning(
            "%s: unexpected status %d for '%s' — skipping", SOURCE_NAME, resp.status_code, username
        )
        return None

    # ----------------------------------------------------------------- mapping
    def _build_candidate(self, username: str, profile: dict, repos: list) -> RawCandidate:
        name = normalize_name(profile.get("name"))
        email = normalize_email(profile.get("email"))
        headline = (profile.get("bio") or "").strip() or None

        # Skills = unique repo languages (in first-seen order), canonicalized.
        skills: list[str] = []
        for repo in repos:
            if not isinstance(repo, dict):
                continue
            lang = repo.get("language")
            if not lang:
                continue
            canonical = normalize_skill(str(lang))
            if canonical and canonical not in skills:
                skills.append(canonical)

        return RawCandidate(
            source=SOURCE_NAME,
            source_record_id=username,
            name=name,
            emails=[email] if email else [],
            headline=headline,
            location=self._build_location(profile.get("location")),
            links=self._build_links(profile),
            skills=skills,
        )

    @staticmethod
    def _build_location(raw_location) -> RawLocation | None:
        """GitHub 'location' is free text → city only; country is NOT guessed."""
        city = (raw_location or "").strip() or None
        if city is None:
            return None
        return RawLocation(city=city, country=None)

    @staticmethod
    def _build_links(profile: dict) -> RawLinks:
        """github link from login; blog (if present) → portfolio."""
        login = (profile.get("login") or "").strip()
        github_url = f"https://github.com/{login}" if login else None

        blog = (profile.get("blog") or "").strip()
        portfolio = None
        if blog:
            portfolio = blog if blog.lower().startswith(("http://", "https://")) else "https://" + blog

        return RawLinks(github=github_url, portfolio=portfolio)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sd = Path(__file__).resolve().parent.parent / "sample_data"

    # Fixture mode: deterministic, offline (no network) — see module docstring.
    src = GitHubSource(use_fixture=True, fixture_dir=str(sd / "github_fixtures"))
    results = src.parse(str(sd / "sample_github_usernames.txt"))

    print(f"\nGitHubSource (fixture mode) parsed {len(results)} candidate(s):\n")
    for rc in results:
        print(json.dumps(rc.model_dump(exclude_none=True), indent=2, ensure_ascii=False))
        print("-" * 60)

    # 3 lines, 1 nonexistent user (no fixture files) → skipped → 2 candidates.
    assert len(results) == 2, f"expected 2, got {len(results)}"
    linus, octo = results
    assert linus.source == "github" and linus.source_record_id == "torvalds"
    assert linus.name == "Linus Torvalds"
    assert linus.headline == "Creator of Linux and Git."
    assert linus.skills == ["C", "C++"]                    # null language dropped, deduped
    assert linus.location.city == "Portland, OR" and linus.location.country is None
    assert linus.emails == [] and linus.links.portfolio is None  # null email, empty blog
    assert linus.links.github == "https://github.com/torvalds"
    assert octo.emails == ["octocat@github.com"]
    assert octo.links.portfolio == "https://github.blog"
    assert octo.skills == ["Python", "HTML", "JavaScript", "Ruby"]
    print("github_source.py self-test passed")
