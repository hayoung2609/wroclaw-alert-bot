"""Machine translation through the DeepL API (free tier: 500,000 characters a month).

Street, stop and place names are never translated: signs at the stops use the
Polish names, and DeepL turns them into inconsistent transliterations. Three
layers keep them in Polish:

1. Lines that are only a list of stops (itineraries, table rows) are not sent to DeepL at all.
2. Fixed phrases ("Linia 150 (zmiana trasy)", "Kierunek: ...", table headers) are filled in from a small dictionary.
3. In ordinary sentences, capitalised names are wrapped in <x> tags, which DeepL is told to leave untouched.

Without a DEEPL_API_KEY the bot still works: it sends the Polish text with a
one-click translation link instead.
"""
from __future__ import annotations

import html
import os
import re

import requests

DEEPL_TARGET = {"en": "EN-GB", "ko": "KO"}
_cache: dict[tuple[str, str], str] = {}

UP = "A-ZĄĆĘŁŃÓŚŹŻ"
LOW = "a-ząćęłńóśźż"
NAME_WORD = rf"[{UP}][\w'’-]*"
# A run of capitalised words ("Plac Społeczny", "Jana III Sobieskiego", "Kliniki - Politechnika Wrocławska"),
# optionally followed by a short bracket such as (NŻ) or (P+R).
RUN_RE = re.compile(
    rf"{NAME_WORD}(?:(?:[ \u00a0]+|[ \u00a0]+[-–][ \u00a0]+)(?:{NAME_WORD}|[IVX]+\b))*(?:[ \u00a0]*\([^()\s]{{1,12}}\))?"
)
# Words that introduce a name; at the start of a sentence they are translated, the name after them is not.
TRIGGER_RE = re.compile(
    r"^(?:ul\.|ulic\w*|przystan\w*|pl\.|plac\w*|al\.|alej\w*|rondo|most\w*|wiadukt\w*|os\.|osiedl\w*|dworc\w*|pętl\w*)$",
    re.IGNORECASE,
)

# "ul. Żmudzką": the period after these does not end a sentence.
ABBREVIATIONS = {"ul", "al", "pl", "os", "im", "ok", "godz", "nr", "r", "tzw", "św", "ks", "gen", "dr", "prof",
                 "np", "tj", "wg", "pn", "wt", "śr", "czw", "pt", "sob", "ndz", "ob", "zw"}
# Street names are mostly adjectives (Żmudzka, Grabiszyńską, Kiełczowskiej); a lone one at the start of a
# sentence is still a name, so it is protected too.
STREET_ADJ_RE = re.compile(r"^[\w'’-]*(?:sk|ck|dzk|zk)(?:a|ą|ie|iej|i|iego|ich|im)$", re.IGNORECASE)

HEADINGS = {
    "en": {"stała trasa": "fixed route", "zmiana trasy": "route change", "line": "Line {n}", "dir": "Direction:",
           "stop": "Stop name", "pole": "Pole no."},
    "ko": {"stała trasa": "고정 노선", "zmiana trasy": "노선 변경", "line": "{n}번", "dir": "행선지:",
           "stop": "정류장명", "pole": "기둥 번호"},
}
LINE_HEADING_RE = re.compile(r"^\W*Linia\s+(?P<n>\S+)\s*\((?P<t>[^)]*)\)\W*$", re.IGNORECASE)
DIRECTION_RE = re.compile(r"^(?P<lead>\W*)Kierun(?:ek|ki)\s*:\s*(?P<rest>.*)$", re.IGNORECASE)
BULLET_RE = re.compile(r"^(\s*(?:[-•*–]\s+)?)(.*)$", re.DOTALL)


def available() -> bool:
    return bool(os.environ.get("DEEPL_API_KEY"))


def names_only(s: str) -> bool:
    """True for itinerary lines such as 'Pętla – Długa – Testowa – Rynek': stops, no sentence."""
    parts = re.split(r"\s+[–—-]\s+", s.strip())
    if len(parts) < 2:
        return False
    words = re.findall(rf"[{UP}{LOW}]+", s)
    lower = [w for w in words if w[0].islower()]
    return len(lower) <= max(1, len(words) // 6)


def _is_sentence_start(before: str) -> bool:
    before = before.rstrip()
    if before == "" or before.endswith(("•", "-", "–")):
        return True
    if before[-1] in "!?…":
        return True
    if before[-1] == ".":
        m = re.search(r"([\w]+)\.$", before)
        return not (m and m.group(1).lower() in ABBREVIATIONS)
    return False


def protect_names(text: str) -> tuple[str, list[str]]:
    """Escape the text for DeepL's XML mode and wrap names in <x>..</x> so they stay as they are.
    Also returns the protected names (used to clean up afterwards)."""
    out: list[str] = []
    names: list[str] = []
    pos = 0
    for m in RUN_RE.finditer(text):
        run = m.group()
        if _is_sentence_start(text[:m.start()]):
            first, _, rest = run.partition(" ")
            if TRIGGER_RE.match(first) and rest:
                # "Przystanek Bujwida": translate the noun, keep the name.
                span = (m.start() + len(first) + 1, m.end())
            elif len(run.split()) >= 2 or STREET_ADJ_RE.match(run):
                span = (m.start(), m.end())
            else:
                continue  # a lone capitalised first word is normally just the start of a sentence
        else:
            span = (m.start(), m.end())
        out.append(html.escape(text[pos:span[0]], quote=False))
        out.append("<x>" + html.escape(text[span[0]:span[1]], quote=False) + "</x>")
        names.append(text[span[0]:span[1]])
        pos = span[1]
    out.append(html.escape(text[pos:], quote=False))
    return "".join(out), names


def protect(text: str) -> str:
    return protect_names(text)[0]


def _strip_gloss(translated: str, names: list[str]) -> str:
    """DeepL sometimes writes a Korean reading before a kept name: '알레야 할레라(Alei Hallera)'.
    Drop that reading so only the Polish name stays."""
    for n in names:
        k = max(1, len(n.split()))
        pat = rf"(?:[가-힣]+\s?){{1,{k}}}\(\s*{re.escape(n)}\s*\)"
        translated = re.sub(pat, lambda _m, n=n: n, translated)
    return translated


def _unprotect(s: str) -> str:
    return html.unescape(re.sub(r"</?x>", "", s))


def _deepl(lines: list[str], lang: str) -> list[str] | None:
    key = os.environ.get("DEEPL_API_KEY")
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    out: list[str] = []
    try:
        for i in range(0, len(lines), 40):
            chunk = lines[i:i + 40]
            data = [("source_lang", "PL"), ("target_lang", DEEPL_TARGET.get(lang, "EN-GB")),
                    ("tag_handling", "xml"), ("ignore_tags", "x"), ("split_sentences", "nonewlines")]
            protected = [protect_names(c) for c in chunk]
            data += [("text", p[0]) for p in protected]
            r = requests.post(f"https://{host}/v2/translate", headers={"Authorization": f"DeepL-Auth-Key {key}"},
                              data=data, timeout=30)
            r.raise_for_status()
            out += [_strip_gloss(_unprotect(t["text"]), p[1])
                    for t, p in zip(r.json()["translations"], protected)]
    except Exception as exc:
        print(f"  ! translation failed ({lang}): {exc}")
        return None
    return out


def translate(text: str, lang: str) -> str | None:
    """Translate Polish text into `lang` ("en" or "ko"), keeping all names in Polish.
    Returns None if there is no key or the call fails."""
    if not os.environ.get("DEEPL_API_KEY") or not text.strip():
        return None
    if (text, lang) in _cache:
        return _cache[(text, lang)]
    h = HEADINGS.get(lang, HEADINGS["en"])
    slots: list[str | tuple[str, str]] = []     # finished line, or (bullet prefix, text still to translate)
    for raw in text.split("\n"):
        prefix, body = BULLET_RE.match(raw).groups()
        body = body.strip()
        if not body or re.fullmatch(r"[|\s:-]+", body):
            slots.append(raw)
        elif "|" in body:                                   # table row: stop name | pole number
            cells = [c.strip() for c in body.strip("|").split("|")]
            cells = [h["stop"] if c.lower() == "nazwa przystanku" else h["pole"] if c.lower() == "numer słupka" else c
                     for c in cells]
            slots.append(prefix + "| " + " | ".join(cells) + " |")
        elif (m := LINE_HEADING_RE.match(body)):
            kind = h.get(m["t"].strip().lower(), m["t"].strip())
            slots.append(f"{prefix}{h['line'].format(n=m['n'])} ({kind})")
        elif (m := DIRECTION_RE.match(body)):
            slots.append(f"{prefix}{h['dir']} {m['rest']}")
        elif names_only(body):
            slots.append(raw)
        else:
            slots.append((prefix, body))
    todo = [s[1] for s in slots if isinstance(s, tuple)]
    done: list[str] = []
    if todo:
        got = _deepl(todo, lang)
        if got is None:
            return None
        done = got
    it = iter(done)
    result = "\n".join(s if isinstance(s, str) else s[0] + next(it) for s in slots)
    _cache[(text, lang)] = result
    return result


def google_translate_link(url: str, lang: str) -> str:
    return f"https://translate.google.com/translate?sl=pl&tl={lang}&u={url}"
