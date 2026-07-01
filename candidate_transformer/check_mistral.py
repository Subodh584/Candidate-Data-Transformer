"""Diagnostic — is the Mistral (résumé LLM) tier actually working?

Run from the project root (``EightFoldAI/``):

    python3 -m candidate_transformer.check_mistral

It (1) loads your ``.env``, (2) reports whether ``MISTRAL_API_KEY`` is set, and
(3) makes ONE real test call to Mistral and prints the result — so you can tell
"working" apart from "silently skipped".
"""

from __future__ import annotations

import os

from candidate_transformer.cli import _load_env
from candidate_transformer.extract.llm_extractor import API_KEY_ENV, DEFAULT_MODEL


def main() -> int:
    _load_env()  # same .env autoload the CLI/UI use

    print("=" * 60)
    print("Mistral LLM tier — diagnostic")
    print("=" * 60)

    key = os.environ.get(API_KEY_ENV)
    if not key:
        print(f"❌ {API_KEY_ENV} is NOT set (empty or missing).")
        print("   → The live LLM tier is SKIPPED. Résumés still parse via")
        print("     text + regex; headline/years_experience/LLM-skills are empty.")
        print(f"   Fix: put a real key in candidate_transformer/.env →  {API_KEY_ENV}=sk-...")
        return 1

    masked = key[:4] + "…" + key[-3:] if len(key) > 8 else "(short)"
    print(f"✅ {API_KEY_ENV} is set ({masked}), length {len(key)}.")
    print(f"   Model: {DEFAULT_MODEL}")
    print("\nMaking one live test call to Mistral…")

    try:
        from mistralai import Mistral
    except ImportError:
        print("❌ mistralai package not installed.  Fix: pip install 'mistralai>=1.0,<2'")
        return 1

    try:
        client = Mistral(api_key=key)
        resp = client.chat.complete(
            model=DEFAULT_MODEL,
            temperature=0,
            messages=[{"role": "user", "content": "Reply with exactly: PONG"}],
        )
        content = resp.choices[0].message.content
        print(f"✅ Mistral responded: {content!r}")
        print("\n→ The LLM tier is WORKING. On your own résumés, uncheck the")
        print("  'offline sample cache' box (UI) / omit --llm-cache-dir (CLI) so")
        print("  live extraction runs instead of cached sample answers.")
        return 0
    except Exception as exc:
        print(f"❌ Live call FAILED: {exc}")
        print("   Common causes: wrong/expired key, no internet, billing/quota.")
        print("   (In a real run this is caught and the LLM tier is skipped — the")
        print("    pipeline never crashes, it just produces no LLM fields.)")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
