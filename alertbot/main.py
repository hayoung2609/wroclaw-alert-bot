"""One run of the bot: read new notices, email subscribers, send evening reminders.

GitHub Actions runs this every 30 minutes. State (which notices were already
handled) lives in state/state.json, and every transit notice is logged to
state/notices.csv: publication date, effective date and routes, ready for analysis.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import extract, mailer, sources

WARSAW = ZoneInfo("Europe/Warsaw")
STATE_DIR = Path(os.environ.get("STATE_DIR", "state"))
STATE_FILE = STATE_DIR / "state.json"
LOG_FILE = STATE_DIR / "notices.csv"
EVENING_HOUR = int(os.environ.get("EVENING_HOUR", "18"))
MAX_FETCH_ATTEMPTS = 5


def load_subscribers() -> list[dict]:
    raw = os.environ.get("SUBSCRIBERS_JSON")
    if not raw and Path("subscribers.json").exists():
        raw = Path("subscribers.json").read_text(encoding="utf-8")
    if not raw:
        print("No subscribers configured (SUBSCRIBERS_JSON secret or subscribers.json).")
        return []
    subs = json.loads(raw)
    for s in subs:
        s["lines"] = [str(x).strip().upper() for x in s.get("lines", [])]
        s.setdefault("lang", "en")
        s.setdefault("evening", False)
    return [s for s in subs if s.get("email") and s["lines"]]


def load_state() -> dict | None:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return None


def save_state(state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    # Keep the file small: forget notices whose change started more than 60 days ago.
    cutoff = (date.today() - timedelta(days=60)).isoformat()
    state["notices"] = {u: n for u, n in state["notices"].items()
                        if (n.get("effective") or n.get("published", "")[:10]) >= cutoff}
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def log_notice(n: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    new_file = not LOG_FILE.exists()
    with LOG_FILE.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["published", "effective", "days_notice", "routes", "title", "url"])
        days = ""
        if n.get("effective"):
            days = (date.fromisoformat(n["effective"]) - date.fromisoformat(n["published"][:10])).days
        w.writerow([n["published"][:16], n.get("effective") or "", days, " ".join(n["lines"]), n["title"], n["url"]])


def matches(sub: dict, lines: list[str]) -> list[str]:
    if "*" in sub["lines"]:
        return lines or ["*"]
    return [l for l in lines if l in sub["lines"]]


def process_notice(item: sources.Notice) -> dict | None:
    body = sources.fetch_article_text(item.url)
    if not extract.is_transit_notice(item.title, body):
        return {"url": item.url, "title": item.title, "published": item.published.isoformat(),
                "lines": [], "effective": None, "transit": False}
    pub_local = item.published.astimezone(WARSAW).date()
    lines = extract.find_lines(item.title + "\n\n" + body)
    eff = extract.effective_date(item.title, body, pub_local)
    return {"url": item.url, "title": item.title, "published": item.published.astimezone(WARSAW).isoformat(),
            "lines": lines, "effective": eff.isoformat() if eff else None, "transit": True,
            "lead": extract.lead_paragraph(body, item.title) or item.summary, "body": body}


def notify(notice: dict, subs: list[dict], sender: mailer.Sender, reminder: bool = False) -> int:
    sent = 0
    for s in subs:
        if reminder and not s["evening"]:
            continue
        hit = matches(s, notice["lines"])
        if not hit:
            continue
        passages = extract.passages_for(notice.get("body", ""), set(hit), notice["title"]) if notice.get("body") else ""
        msg = mailer.compose(s, notice, hit, passages, notice.get("lead", ""), reminder=reminder)
        sender.send(msg)
        sent += 1
    return sent


def run(args: argparse.Namespace) -> int:
    subs = load_subscribers()
    sender = mailer.Sender()
    state = load_state()
    first_run = state is None
    state = state or {"seen": {}, "notices": {}, "last_evening": None}

    feed = sources.fetch_feed()
    print(f"Feed: {len(feed)} items, {len(subs)} subscribers, dry_run={sender.dry}")

    if first_run:
        # Do not flood subscribers with the 25 notices already in the feed.
        for item in feed:
            state["seen"][item.url] = {"done": True}
        print("First run: existing notices marked as seen" + ("" if args.backfill else ". Use --backfill N to process some."))
    backfill = set(i.url for i in sorted(feed, key=lambda i: i.published)[-args.backfill:]) if args.backfill else set()

    for item in sorted(feed, key=lambda i: i.published):
        seen = state["seen"].get(item.url, {})
        if seen.get("done") and item.url not in backfill:
            continue
        print(f"- {item.title}")
        try:
            notice = process_notice(item)
        except Exception as exc:
            attempts = seen.get("attempts", 0) + 1
            print(f"  ! could not read the notice ({exc}); attempt {attempts}")
            state["seen"][item.url] = {"done": attempts >= MAX_FETCH_ATTEMPTS, "attempts": attempts}
            continue
        state["seen"][item.url] = {"done": True}
        if not notice["transit"]:
            print("  not a transit notice")
            continue
        print(f"  routes={notice['lines']} effective={notice['effective']}")
        log_notice(notice)
        n = notify(notice, subs, sender)
        print(f"  {n} email(s)")
        keep = {k: notice[k] for k in ("url", "title", "published", "lines", "effective", "lead")}
        if notice["effective"] and notice["lines"]:  # only these can get an evening reminder
            state["notices"][item.url] = keep | {"body": notice["body"][:8000]}
        save_state(state)  # after every notice, so a crash later never re-sends these emails

    # Evening reminder for changes that start tomorrow.
    now = datetime.now(WARSAW)
    today = now.date().isoformat()
    if args.force_evening or (now.hour >= EVENING_HOUR and state.get("last_evening") != today):
        tomorrow = (now.date() + timedelta(days=1)).isoformat()
        due = [n for n in state["notices"].values() if n.get("effective") == tomorrow]
        print(f"Evening reminders: {len(due)} notice(s) start tomorrow ({tomorrow})")
        for n in due:
            notify(n, subs, sender, reminder=True)
        state["last_evening"] = today

    save_state(state)
    sender.close()
    print(f"Done. {sender.count} email(s).")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description="Wrocław route-change email alerts")
    p.add_argument("--backfill", type=int, default=0, help="process the N newest feed items even if seen")
    p.add_argument("--force-evening", action="store_true", help="send tomorrow's reminders now")
    sys.exit(run(p.parse_args()))


if __name__ == "__main__":
    main()
