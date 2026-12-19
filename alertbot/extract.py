"""Pull route numbers, effective dates and relevant passages out of Polish notices.

Rule-based on purpose: route numbers and dates come from regular expressions,
never from a language model, so they can be checked against the original text.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = {
    "stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6,
    "lipca": 7, "sierpnia": 8, "września": 9, "października": 10, "listopada": 11, "grudnia": 12,
}
MONTH_RE = "|".join(MONTHS)

# Words that introduce route numbers: "linia 12", "linie 2, 6 i 7", "tramwaje nr 3",
# "autobusy 114, 125 i 245", "linii zastępczej 702", "busy 930".
TRIGGER = (
    r"(?:lini[aeięą]\w*|tramwaj\w*|autobus\w*|bus(?:y|ów|ami)?|"
    r"komunikacj\w*\s+zastępcz\w*)"
)
FILLER = r"(?:\s+(?:nr\.?|numer\w*|lini[aeięą]\w*|zastępcz\w*|nocn\w*|tramwajow\w*|autobusow\w*|pospiesz\w*))*"
# Case-sensitive even inside IGNORECASE patterns, so Polish words such as "do"
# or "w" are never taken for lettered routes (A, C, D, K, N...).
TOKEN = r"(?-i:(?:0[LP]|\d{1,3}[A-Z]?|[A-Z]\d{0,3})\b)"
SEP = r"(?:\s*,\s*|\s+i\s+|\s+oraz\s+|\s*/\s*|\s+lub\s+|\s+albo\s+)"
LINE_LIST_RE = re.compile(
    rf"\b{TRIGGER}{FILLER}\s+(?P<list>{TOKEN}(?:{SEP}{TOKEN})*)",
    re.IGNORECASE,
)
TOKEN_RE = re.compile(rf"\b{TOKEN}")
# A number right before a month name or "r."/"roku" is a date, not a route.
DATE_AFTER_RE = re.compile(rf"^\s*(?:{MONTH_RE}|r\.|roku|\.\d|:\d|%|min|km|m\b|zł|osób)", re.IGNORECASE)

TEXT_DATE_RE = re.compile(
    rf"\b(?P<d1>\d{{1,2}})(?:\s*[-–]\s*(?P<d2>\d{{1,2}}))?\s+(?P<m>{MONTH_RE})(?:\s+(?P<y>\d{{4}}))?",
    re.IGNORECASE,
)
NUM_DATE_RE = re.compile(r"\b(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})\b")
PUBLICATION_LINE_RE = re.compile(r"Data publikacji:[^\n]*", re.IGNORECASE)

# Notices that mention one of these are about city transit at all.
TRANSIT_WORDS = re.compile(
    r"tramwaj|autobus|lini[aeięą]|przystan|MPK|komunikacj|objazd|rozkład|kursowa|zastępcz",
    re.IGNORECASE,
)


def normalise_line(token: str) -> str:
    return token.strip().upper()


def find_lines(text: str) -> list[str]:
    """Return route numbers mentioned in the text, in order of first appearance."""
    found: list[str] = []
    for m in LINE_LIST_RE.finditer(text):
        list_text = m.group("list")
        list_start = m.start("list")
        for t in TOKEN_RE.finditer(list_text):
            after = text[list_start + t.end(): list_start + t.end() + 12]
            if DATE_AFTER_RE.match(after):
                break  # "tramwaje 19 grudnia" -> 19 is a day, and the list ends there
            tok = normalise_line(t.group())
            if tok.isdigit() and int(tok) == 0:
                continue
            if tok not in found:
                found.append(tok)
    return found


def find_dates(text: str, year_hint: int) -> list[date]:
    """All calendar dates in the text (range starts only), publication line excluded."""
    text = PUBLICATION_LINE_RE.sub(" ", text)
    out: list[tuple[int, date]] = []
    for m in TEXT_DATE_RE.finditer(text):
        y = int(m.group("y")) if m.group("y") else year_hint
        try:
            out.append((m.start(), date(y, MONTHS[m.group("m").lower()], int(m.group("d1")))))
        except ValueError:
            pass
    for m in NUM_DATE_RE.finditer(text):
        try:
            out.append((m.start(), date(int(m.group("y")), int(m.group("m")), int(m.group("d")))))
        except ValueError:
            pass
    return [d for _, d in sorted(out)]


def effective_date(title: str, body: str, published: date) -> date | None:
    """Best guess at the day the change starts: the first date on or after publication.

    Looks at the title first (titles usually lead with the date), then the body.
    Returns None when nothing plausible is found; the email then says so.
    """
    for source in (title, body):
        for d in find_dates(source, published.year):
            # A date in January mentioned in December belongs to next year.
            if d < published and (published - d).days > 180:
                d = d.replace(year=d.year + 1)
            if published <= d <= date.fromordinal(published.toordinal() + 120):
                return d
    return None


def is_transit_notice(title: str, body: str) -> bool:
    return bool(TRANSIT_WORDS.search(title) or TRANSIT_WORDS.search(body[:1500]))


def split_paragraphs(body: str) -> list[str]:
    """One paragraph per line (the page text has one block per line)."""
    out = []
    for line in body.splitlines():
        line = line.strip()
        if line and not PUBLICATION_LINE_RE.match(line):
            out.append(line)
    return out


UPPER = "A-ZĄĆĘŁŃÓŚŹŻ"
BULLET_START_RE = re.compile(r"^\s*[-•*–]\s")
CAPTION_RE = re.compile(r"^\s*(?:Fot\.|(?:Foto|Zdjęcie|Źródło)\b)", re.IGNORECASE)
PHOTO_SENTENCE_RE = re.compile(r"fotograf|fotoreporter|fotoreporterk|zdjęci|\bfot\.|na zdjęciu", re.IGNORECASE)
_ABBR = {"ul", "al", "pl", "os", "im", "ok", "godz", "nr", "r", "tzw", "św", "ks", "gen", "dr", "prof", "np", "tj",
         "wg", "pn", "wt", "śr", "czw", "pt", "sob", "ndz", "ob", "zw", "ww", "tys", "mln", "zł"}
_SENT_BREAK = re.compile(rf"(?<=[.!?…])\s+(?=[{UPPER}\d„\"(])")


def split_sentences(text: str) -> list[str]:
    """Split Polish text into sentences without breaking after 'ul.', 'godz.', 'r.' and the like."""
    out, start = [], 0
    for m in _SENT_BREAK.finditer(text):
        word = re.search(r"([\w]+)\.$", text[start:m.start()])
        if word and word.group(1).lower() in _ABBR:
            continue
        out.append(text[start:m.start()].strip())
        start = m.end()
    out.append(text[start:].strip())
    return [x for x in out if x]


def _cut(text: str, limit: int) -> str:
    """Shorten at the end of a sentence if possible, never in the middle of one."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
    if end > limit // 3:
        return head[:end + 1]
    return head.rsplit(" ", 1)[0] + " …"


def _is_itinerary(p: str) -> bool:
    return len(re.findall(r"\s[–—-]\s", p)) >= 3


def lead_paragraph(body: str, title: str = "", limit: int = 500) -> str:
    """The opening of the notice: full sentences, not a headline, list lead-in, photo credit or bullet fragment.

    Skipped: bullet teasers ("- od kiedy ...,"), lines ending in ',' or ':' (they introduce something
    that follows), photo captions and credits, and route itineraries. Returns "" when nothing
    suitable exists, and the email then simply has no summary section.
    """
    paras = split_paragraphs(body)

    def ok(p: str, bullets: bool = False) -> bool:
        is_bullet = bool(BULLET_START_RE.match(p))
        return (len(p) >= 60 and is_bullet == bullets and not CAPTION_RE.match(p)
                and not p.rstrip().endswith((",", ":")) and not _is_itinerary(p)
                and p.strip(" .") != title.strip(" ."))

    for bullets in (False, True):
        sentences: list[str] = []
        for p in (x for x in paras if ok(x, bullets)):
            sentences += [x for x in split_sentences(p) if not PHOTO_SENTENCE_RE.search(x)]
            if len(" ".join(sentences)) >= 200:
                break
        sentences = [x for x in sentences if not x.rstrip().endswith((",", ":"))]
        if sentences:
            return _cut(" ".join(sentences), limit)
    return ""


SECTION_HEAD_RE = re.compile(rf"^\s*(?:\*\*)?\s*Lini[ae]\s+{TOKEN}", re.IGNORECASE)


def passages_for(body: str, lines: set[str], title: str = "", limit: int = 1800) -> str:
    """Text that concerns the given routes.

    If the notice has per-route sections ("Linia 150 (zmiana trasy)" followed by
    its itinerary), the whole section is kept; otherwise each paragraph that
    mentions one of the routes.
    """
    paras = [p for p in split_paragraphs(body) if p.strip(" .") != title.strip(" .")]
    picked: list[str] = []
    in_section = False
    for p in paras:
        if SECTION_HEAD_RE.match(p):
            in_section = bool(set(find_lines(p)) & lines)
            if in_section:
                picked.append(p)
            continue
        if in_section or set(find_lines(p)) & lines:
            if p not in picked:
                picked.append(p)
    text = "\n\n".join(picked)
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + " …"
    return text
