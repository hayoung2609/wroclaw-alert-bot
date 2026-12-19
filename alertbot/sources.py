"""Fetch the city's transport RSS feed and the full text of each notice."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import feedparser
import requests
from bs4 import BeautifulSoup

FEED_URL = os.environ.get("FEED_URL", "https://www.wroclaw.pl/komunikacja/rss")
HEADERS = {"User-Agent": "WroclawTransitAlertBot/1.0 (student project; route-change alerts in English)"}


@dataclass
class Notice:
    url: str
    title: str
    summary: str
    published: datetime


def _get(url: str) -> bytes:
    if url.startswith("file://"):
        return Path("/" + url[7:].lstrip("/")).read_bytes()  # local test files
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.content


def fetch_feed(url: str = FEED_URL) -> list[Notice]:
    feed = feedparser.parse(_get(url))
    if feed.bozo and not feed.entries:
        raise RuntimeError(f"Feed could not be read: {feed.bozo_exception}")
    out = []
    for e in feed.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        published = datetime(*t[:6], tzinfo=timezone.utc) if t else datetime.now(timezone.utc)
        summary = BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" ", strip=True)
        out.append(Notice(url=e.link, title=e.title.strip(), summary=summary, published=published))
    return out


def fetch_article_text(url: str) -> str:
    """Main text of a notice page, tables included, with paragraph breaks kept."""
    html = _get(url).decode("utf-8", errors="replace")
    try:
        import trafilatura

        text = trafilatura.extract(html, include_tables=True, include_comments=False,
                                   favor_recall=True, output_format="txt")
        if text and len(text) > 200:
            return text
    except Exception:  # fall back to a plain parse below
        pass
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    blocks = [el.get_text(" ", strip=True) for el in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr"])]
    return "\n\n".join(b for b in blocks if b)
