"""Matching — group ``RawCandidate`` records that are the same person.

Implements the locked match key (BUILD_ROADMAP.md):

- **Primary (hard identifiers)**: any shared normalized email, **or** any shared
  self-declared profile URL (github/linkedin/portfolio), between two records →
  match. Both are high-trust, unique-to-the-person identifiers. (A record may have
  several; one overlap is enough.)
- **Fallback** (only when two records share no hard identifier): normalized name
  (``match_key_name``) equal AND at least one shared phone. **Never name alone.**

Efficiency: emails are bucketed in one O(n) pass and unioned (union-find). Only
records left in singleton components after that (no email, or an email shared
with no one) enter the O(k²) name+phone fallback — among that leftover set only.

The most important correctness property — proven in the self-test — is that two
distinct people who happen to share a name are **never** merged on the name
alone.

Each returned group is paired with **how it was matched** (M7 needs this for the
fuzzy-merge cap):

- ``"email"`` — the group was formed *purely* by shared-email unions (this
  includes singleton groups, which involved no merge at all).
- ``"fallback"`` — at least one pair inside the group was unioned via the
  lower-trust name+phone fallback path. M7 caps every confidence on such a
  profile at ``≤0.5``.

So ``build_candidate_groups`` returns ``list[tuple[list[RawCandidate], str]]``.
"""

from __future__ import annotations

import re

from candidate_transformer.model.raw_candidate import RawCandidate
from candidate_transformer.normalize.text import match_key_name

# Profile-URL identity patterns. A github/linkedin profile URL is a *self-declared
# hard identifier* — if two records expose the same one, they are the same person.
_GITHUB_RE = re.compile(r"github\.com/([^/?#\s]+)", re.IGNORECASE)
_LINKEDIN_RE = re.compile(r"linkedin\.com/(?:in|pub)/([^/?#\s]+)", re.IGNORECASE)


class _UnionFind:
    """Minimal union-find with path compression + union by smaller-root-keeps."""

    def __init__(self, n: int):
        self._parent = list(range(n))

    def find(self, x: int) -> int:
        while self._parent[x] != x:
            self._parent[x] = self._parent[self._parent[x]]
            x = self._parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Attach larger index under smaller to keep roots stable/low.
            hi, lo = max(ra, rb), min(ra, rb)
            self._parent[hi] = lo


def _emails(record: RawCandidate) -> set[str]:
    """Normalized-email set for a record (already normalized at ingest; lowered defensively)."""
    return {e.strip().lower() for e in (record.emails or []) if e and e.strip()}


def _phones(record: RawCandidate) -> set[str]:
    return {p for p in (record.phones or []) if p}


def _norm_url(url: str) -> str:
    """Normalize a generic URL for matching: lowercase, drop scheme/www/trailing slash."""
    u = url.strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    return u.rstrip("/")


def _link_keys(record: RawCandidate) -> set[str]:
    """Self-declared profile-link identifiers for a record (a HARD match signal).

    Scans every link slot (github/linkedin/portfolio/other), reducing each to a
    canonical key: a GitHub URL anywhere → ``"github:<user>"``; a LinkedIn URL →
    ``"linkedin:<slug>"``; any other URL → ``"url:<normalized>"``. Two records
    that share a key are the same person (someone listed their own profile).
    """
    links = record.links
    if not links:
        return set()
    keys: set[str] = set()
    for url in [links.github, links.linkedin, links.portfolio, *(links.other or [])]:
        if not url or not url.strip():
            continue
        gh = _GITHUB_RE.search(url)
        li = _LINKEDIN_RE.search(url)
        if gh:
            keys.add("github:" + gh.group(1).strip("/").lower())
        elif li:
            keys.add("linkedin:" + li.group(1).strip("/").lower())
        else:
            keys.add("url:" + _norm_url(url))
    return keys


def _name_phone_match(a: RawCandidate, b: RawCandidate) -> bool:
    """Fallback match: equal normalized name AND a shared phone. Never name alone."""
    na, nb = match_key_name(a.name), match_key_name(b.name)
    if not na or not nb or na != nb:
        return False
    return bool(_phones(a) & _phones(b))


def build_candidate_groups(
    all_records: list[RawCandidate],
) -> list[tuple[list[RawCandidate], str]]:
    """Group records into same-person clusters via connected components.

    Returns ``(group, match_method)`` pairs in first-occurrence order; each group
    preserves input order. ``match_method`` is ``"fallback"`` if any pair in the
    group was unioned via the name+phone path, else ``"email"``.
    """
    n = len(all_records)
    if n == 0:
        return []

    uf = _UnionFind(n)

    # --- primary (hard identifiers): union any records sharing a normalized email
    #     OR a self-declared profile URL (github/linkedin/portfolio). Both are
    #     high-trust, so groups formed this way are tagged "email" (not capped). ---
    id_first: dict[str, int] = {}
    for i, record in enumerate(all_records):
        identifiers = {f"email:{e}" for e in _emails(record)} | _link_keys(record)
        for ident in identifiers:
            if ident in id_first:
                uf.union(id_first[ident], i)
            else:
                id_first[ident] = i

    # --- identify the leftover set: records still in a singleton component ---
    component_size: dict[int, int] = {}
    for i in range(n):
        root = uf.find(i)
        component_size[root] = component_size.get(root, 0) + 1
    leftover = [i for i in range(n) if component_size[uf.find(i)] == 1]

    # --- fallback: name+phone, pairwise among leftovers only ---
    # Record every index that participated in a fallback union so the assembled
    # group can be tagged "fallback".
    fallback_idx: set[int] = set()
    for a_pos in range(len(leftover)):
        for b_pos in range(a_pos + 1, len(leftover)):
            i, j = leftover[a_pos], leftover[b_pos]
            if _name_phone_match(all_records[i], all_records[j]):
                uf.union(i, j)
                fallback_idx.add(i)
                fallback_idx.add(j)

    # --- assemble groups, first-occurrence order ---
    groups: dict[int, list[RawCandidate]] = {}
    group_idx: dict[int, list[int]] = {}
    order: list[int] = []
    for i in range(n):
        root = uf.find(i)
        if root not in groups:
            groups[root] = []
            group_idx[root] = []
            order.append(root)
        groups[root].append(all_records[i])
        group_idx[root].append(i)

    result: list[tuple[list[RawCandidate], str]] = []
    for root in order:
        method = "fallback" if any(i in fallback_idx for i in group_idx[root]) else "email"
        result.append((groups[root], method))
    return result


if __name__ == "__main__":
    def rc(rid, name=None, emails=None, phones=None):
        return RawCandidate(
            source="test", source_record_id=rid, name=name,
            emails=emails or [], phones=phones or [],
        )

    def id_sets(result):
        # result is now list[(group, method)] — compare just the id groupings
        return sorted(
            (sorted(r.source_record_id for r in g) for g, _ in result), key=lambda s: s[0]
        )

    def methods(result):
        return [m for _, m in result]

    # ---- THE critical property: same name, different emails, no phones → NOT merged ----
    stress = build_candidate_groups([
        rc("a", name="John Smith", emails=["john1@example.com"]),
        rc("b", name="John Smith", emails=["john2@example.com"]),
    ])
    assert len(stress) == 2, f"name-alone false merge! got {id_sets(stress)}"
    assert methods(stress) == ["email", "email"]  # no fallback union occurred
    print("stress test OK — identical name + different emails stays UNMERGED")

    # ---- name + different/absent phones must also NOT merge (name alone insufficient) ----
    g_name_only = build_candidate_groups([
        rc("p", name="Sam Lee", phones=["+919000000001"]),
        rc("q", name="Sam Lee", phones=["+919000000002"]),
        rc("r", name="Sam Lee"),  # no phone at all
    ])
    assert len(g_name_only) == 3, id_sets(g_name_only)
    assert methods(g_name_only) == ["email", "email", "email"]  # no successful fallback

    # ---- primary: any shared email merges (multi-email overlap) ----
    g_email = build_candidate_groups([
        rc("e1", name="A", emails=["x@y.com"]),
        rc("e2", name="B", emails=["x@y.com", "z@y.com"]),
        rc("e3", name="C", emails=["z@y.com"]),  # transitively joins via z@y.com
    ])
    assert id_sets(g_email) == [["e1", "e2", "e3"]], id_sets(g_email)
    assert methods(g_email) == ["email"]

    # ---- link-matching: shared profile URL is a HARD signal (high-trust "email") ----
    from candidate_transformer.model.raw_candidate import RawLinks

    def rc_links(rid, name=None, emails=None, github=None, linkedin=None, portfolio=None):
        return RawCandidate(
            source="test", source_record_id=rid, name=name, emails=emails or [],
            links=RawLinks(github=github, linkedin=linkedin, portfolio=portfolio),
        )

    # same github profile across two records (different URL spellings) → merge
    g_link = build_candidate_groups([
        rc_links("L1", name="Dev One", github="https://github.com/vipin-Kumar44"),
        rc_links("L2", name="Dev One (resume)", github="github.com/vipin-kumar44/"),
    ])
    assert id_sets(g_link) == [["L1", "L2"]], id_sets(g_link)
    assert methods(g_link) == ["email"], methods(g_link)  # hard signal → not capped
    # shared linkedin slug also merges, even via the 'other' links bucket
    g_li = build_candidate_groups([
        rc_links("M1", name="X", linkedin="https://www.linkedin.com/in/jane-d"),
        RawCandidate(source="test", source_record_id="M2", name="X resume",
                     links=RawLinks(other=["http://linkedin.com/in/jane-d/"])),
    ])
    assert id_sets(g_li) == [["M1", "M2"]], id_sets(g_li)
    # DIFFERENT profile URLs (and no other identifier) must NOT merge
    g_nolink = build_candidate_groups([
        rc_links("N1", name="Same Name", github="https://github.com/userA"),
        rc_links("N2", name="Same Name", github="https://github.com/userB"),
    ])
    assert len(g_nolink) == 2, id_sets(g_nolink)  # name alone never merges
    print("link-matching OK — shared profile URL merges; different URLs stay separate")

    # ---- fallback: no email, same name + shared phone → merge (tagged "fallback") ----
    g_fallback = build_candidate_groups([
        rc("f1", name="Jane Doe", phones=["+919111111111"]),
        rc("f2", name="Jane Doe", phones=["+919111111111", "+919222222222"]),
    ])
    assert id_sets(g_fallback) == [["f1", "f2"]], id_sets(g_fallback)
    assert methods(g_fallback) == ["fallback"]

    # ---- no-identity record → its own singleton, tagged "email" (no merge) ----
    g_singleton = build_candidate_groups([rc("s1"), rc("s2", name="Lonely Person")])
    assert len(g_singleton) == 2
    assert methods(g_singleton) == ["email", "email"]

    # ---- empty input ----
    assert build_candidate_groups([]) == []

    print("matcher.py self-test passed")
