"""Machine translation through the DeepL API (free tier: 500,000 characters a month).

Without a DEEPL_API_KEY the bot still works: it sends the Polish text with a
one-click translation link instead.
"""
from __future__ import annotations

import os

import requests

DEEPL_TARGET = {"en": "EN-GB", "ko": "KO"}
_cache: dict[tuple[str, str], str] = {}


def available() -> bool:
    return bool(os.environ.get("DEEPL_API_KEY"))


def translate(text: str, lang: str) -> str | None:
    """Translate Polish text into `lang` ("en" or "ko"). None if no key or the call fails."""
    key = os.environ.get("DEEPL_API_KEY")
    if not key or not text.strip():
        return None
    if (text, lang) in _cache:
        return _cache[(text, lang)]
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    try:
        r = requests.post(
            f"https://{host}/v2/translate",
            headers={"Authorization": f"DeepL-Auth-Key {key}"},
            data={"text": text, "source_lang": "PL", "target_lang": DEEPL_TARGET.get(lang, "EN-GB"),
                  "preserve_formatting": "1"},
            timeout=30,
        )
        r.raise_for_status()
        out = r.json()["translations"][0]["text"]
    except Exception as exc:
        print(f"  ! translation failed ({lang}): {exc}")
        return None
    _cache[(text, lang)] = out
    return out


def google_translate_link(url: str, lang: str) -> str:
    return f"https://translate.google.com/translate?sl=pl&tl={lang}&u={url}"
