"""Skill normalization.

Two pure value transforms:

- :func:`normalize_skill` maps a raw skill token to a canonical display name via
  :data:`SKILL_ALIASES`, falling back to a trimmed, title-cased version of the
  input for unrecognized skills.
- :func:`split_skills` breaks a single delimited string
  (``"Python, Django; REST APIs"``) into separate raw skill tokens.

Per the module brief, :func:`normalize_skill` **never returns ``None``** — an
unrecognized skill is still a skill, just not aliased. This is the one
intentional exception to the "unparseable → None" rule, because dropping an
unknown skill would lose real information. :func:`split_skills` returns an empty
list (not ``None``) for empty input.
"""

from __future__ import annotations

import re

# Lowercased alias -> canonical display name. Covers common engineering
# languages, frameworks/libraries, and tools/infra. Extend freely; keys must be
# lowercase (lookup lowercases the input).
SKILL_ALIASES: dict[str, str] = {
    # --- languages ---
    "js": "JavaScript",
    "javascript": "JavaScript",
    "java script": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "py": "Python",
    "python": "Python",
    "python3": "Python",
    "golang": "Go",
    "go": "Go",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "c sharp": "C#",
    "objective-c": "Objective-C",
    "objc": "Objective-C",
    "sql": "SQL",
    "html": "HTML",
    "html5": "HTML",
    "css": "CSS",
    "css3": "CSS",
    # --- frameworks / libraries ---
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "next": "Next.js",
    "nextjs": "Next.js",
    "next.js": "Next.js",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "vue": "Vue.js",
    "vuejs": "Vue.js",
    "vue.js": "Vue.js",
    "angular": "Angular",
    "angularjs": "Angular",
    "django": "Django",
    "flask": "Flask",
    "spring": "Spring Boot",
    "spring boot": "Spring Boot",
    "springboot": "Spring Boot",
    "express": "Express",
    "expressjs": "Express",
    "dotnet": ".NET",
    ".net": ".NET",
    "asp.net": ".NET",
    "rails": "Ruby on Rails",
    "ruby on rails": "Ruby on Rails",
    "ror": "Ruby on Rails",
    "tensorflow": "TensorFlow",
    "tf": "TensorFlow",
    "pytorch": "PyTorch",
    "torch": "PyTorch",
    # --- tools / infra / concepts ---
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "docker": "Docker",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud Platform",
    "google cloud": "Google Cloud Platform",
    "azure": "Azure",
    "microsoft azure": "Azure",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "psql": "PostgreSQL",
    "mongo": "MongoDB",
    "mongodb": "MongoDB",
    "mysql": "MySQL",
    "redis": "Redis",
    "elasticsearch": "Elasticsearch",
    "elastic search": "Elasticsearch",
    "git": "Git",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "rest": "REST APIs",
    "rest api": "REST APIs",
    "rest apis": "REST APIs",
    "restful": "REST APIs",
    "graphql": "GraphQL",
    "graph ql": "GraphQL",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "ai": "Artificial Intelligence",
    "artificial intelligence": "Artificial Intelligence",
    "nlp": "Natural Language Processing",
}

_DELIMITERS = re.compile(r"[;,\n\r\t]")
# A run of 3+ separator chars is a decorative/underline line (e.g. "--------"),
# which résumé text extraction often runs together with real skills.
_SEPARATOR_RUN = re.compile(r"[-_=~*•·|/\\]{3,}")
# Trim stray leading/trailing separator punctuation from a token, WITHOUT touching
# chars that belong to skill names (+ # . for C++, C#, .NET, Node.js).
_EDGE_SEP = re.compile(r"^[\s\-_=~*•·|/\\]+|[\s\-_=~*•·|/\\]+$")


def normalize_skill(raw: str) -> str:
    """Map a raw skill token to its canonical name.

    Known aliases resolve via :data:`SKILL_ALIASES`; unknown skills fall back to
    the trimmed, title-cased input (never ``None``).
    """
    text = (raw or "").strip()
    if not text:
        return ""
    canonical = SKILL_ALIASES.get(text.lower())
    if canonical is not None:
        return canonical
    return text.title()


def _greedy_skill_split(words: list[str]) -> list[str]:
    """Split a word list into skills, greedily merging known multi-word aliases
    (so ``["REST","APIs","GraphQL"]`` -> ``["REST APIs", "GraphQL"]``, not 3)."""
    out: list[str] = []
    i, n = 0, len(words)
    while i < n:
        merged = False
        for span in (3, 2):  # try longest known multi-word alias first
            if i + span <= n and " ".join(words[i:i + span]).lower() in SKILL_ALIASES:
                out.append(" ".join(words[i:i + span]))
                i += span
                merged = True
                break
        if not merged:
            out.append(words[i])
            i += 1
    return out


def split_skills(raw: str) -> list[str]:
    """Split a skill string into separate, cleaned skill tokens.

    Splits on commas, semicolons, newlines and tabs. A token containing a run of
    3+ separator chars (e.g. a dashed underline that résumé text extraction
    merged with skills) is treated as a malformed/joined line: the run is removed
    and the remainder split into individual skills (re-merging known multi-word
    aliases). Stray edge punctuation is trimmed; punctuation-only tokens are
    dropped. Returns ``[]`` for empty/missing input.
    """
    if not raw:
        return []
    tokens: list[str] = []
    for piece in _DELIMITERS.split(raw):
        piece = piece.strip()
        if not piece:
            continue
        if _SEPARATOR_RUN.search(piece):
            # malformed/joined line → drop the run, split the run-together skills
            words = [w for w in _SEPARATOR_RUN.sub(" ", piece).split() if w]
            tokens.extend(_greedy_skill_split(words))
        else:
            piece = _EDGE_SEP.sub("", piece)
            if piece:
                tokens.append(piece)
    # drop anything with no alphanumeric content (pure punctuation / leftover runs)
    return [t for t in tokens if re.search(r"[A-Za-z0-9]", t)]


if __name__ == "__main__":
    # --- normalize_skill ---
    # normal valid case (alias hit)
    assert normalize_skill("js") == "JavaScript"
    assert normalize_skill("k8s") == "Kubernetes"
    # messy-but-parseable (whitespace + casing variant)
    assert normalize_skill("  ReactJS ") == "React"
    assert normalize_skill("REST apis") == "REST APIs"
    # unknown skill -> title-cased fallback (NOT None — still a skill)
    assert normalize_skill("kotlin coroutines") == "Kotlin Coroutines"
    # empty -> "" (never guessed); callers split first so this is rare
    assert normalize_skill("   ") == ""

    # --- split_skills ---
    # normal valid case
    assert split_skills("Python, Django; REST APIs") == ["Python", "Django", "REST APIs"]
    # messy-but-parseable (extra delimiters / whitespace dropped)
    assert split_skills("Go,, ; Docker , ") == ["Go", "Docker"]
    # empty / missing -> [] (never None)
    assert split_skills("") == []
    assert split_skills(None) == []
    # newlines / tabs are delimiters too
    assert split_skills("Python\nDjango\tDocker") == ["Python", "Django", "Docker"]

    # --- separator-run cleaning (the dashed-underline-merged-with-skills bug) ---
    # the exact reported case: a dash run run-together with space-separated skills
    assert split_skills("--------------------------- Python Java React Django") == [
        "Python", "Java", "React", "Django"
    ]
    # known multi-word aliases survive the split (greedy re-merge)
    assert split_skills("====== REST APIs GraphQL") == ["REST APIs", "GraphQL"]
    # a pure separator line yields nothing (no punctuation-only "skills")
    assert split_skills("--------------------") == []
    # a NON-run token is left intact (no over-splitting of unknown multi-word skills)
    assert split_skills("Kotlin Coroutines") == ["Kotlin Coroutines"]
    # edge punctuation trimmed, but skill-name chars (+ # .) preserved
    assert split_skills("React---, C++, C#, .NET") == ["React", "C++", "C#", ".NET"]

    print("skills.py self-test passed")
