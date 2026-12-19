"""Compose and send alert emails (SMTP; Gmail with an app password works)."""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage
from pathlib import Path

from . import translate

T = {
    "en": {
        "new": "Route change", "tomorrow": "Tomorrow", "routes": "Your routes",
        "starts": "Starts", "unclear": "Date not found — check the original notice",
        "changes": "What changes for your routes", "about": "About this notice",
        "original": "Original notice (Polish)", "tr_link": "Open the whole notice translated",
        "no_tr": "Machine translation is not set up, so the text below is the Polish original.",
        "footer": ("Route numbers and dates were picked out of the original notice automatically, "
                   "and the text was machine-translated (DeepL). Street and stop names may be translated "
                   "too: signs at the stop use the Polish names. Always check the original notice. "
                   "To change your routes or unsubscribe, reply to this email."),
        "footer_pl": ("Route numbers and dates were picked out of the original notice automatically. "
                      "Always check the original notice. To change your routes or unsubscribe, reply to this email."),
        "reminder": "Reminder: this change starts tomorrow.",
        "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    },
    "ko": {
        "new": "노선 변경", "tomorrow": "내일", "routes": "구독 노선",
        "starts": "적용일", "unclear": "날짜를 찾지 못했어요. 원문을 확인하세요",
        "changes": "내 노선 변경 내용", "about": "공지 요약",
        "original": "원문 공지(폴란드어)", "tr_link": "공지 전체를 번역해서 보기",
        "no_tr": "기계 번역이 설정되지 않아 아래 내용은 폴란드어 원문입니다.",
        "footer": ("노선 번호와 날짜는 원문에서 자동으로 뽑았고, 본문은 기계 번역(DeepL)입니다. "
                   "거리·정류장 이름도 번역될 수 있으니 정류장 표지판의 폴란드어 이름과 비교하세요. "
                   "중요한 이동 전에는 원문을 꼭 확인하세요. 노선 변경이나 구독 해지는 이 메일에 답장해 주세요."),
        "footer_pl": ("노선 번호와 날짜는 원문에서 자동으로 뽑았습니다. 중요한 이동 전에는 원문을 꼭 확인하세요. "
                      "노선 변경이나 구독 해지는 이 메일에 답장해 주세요."),
        "reminder": "알림: 이 변경은 내일부터 적용됩니다.",
        "days": ["월", "화", "수", "목", "금", "토", "일"],
        "months": None,
    },
}


def fmt_date(d: date, lang: str) -> str:
    t = T[lang]
    if lang == "ko":
        return f"{d.year}년 {d.month}월 {d.day}일({t['days'][d.weekday()]})"
    return f"{t['days'][d.weekday()]} {d.day} {t['months'][d.month - 1]} {d.year}"


def _tr(text: str, lang: str) -> tuple[str, bool]:
    out = translate.translate(text, lang)
    return (out, True) if out else (text, False)


def compose(sub: dict, notice: dict, matched: list[str], passages: str, lead: str,
            reminder: bool = False) -> EmailMessage:
    lang = sub.get("lang", "en") if sub.get("lang") in T else "en"
    t = T[lang]
    title, ok_title = _tr(notice["title"], lang)
    changes, ok_changes = _tr(passages, lang) if passages else ("", True)
    about, ok_about = _tr(lead, lang) if lead and lead not in passages else ("", True)
    translated = ok_title and ok_changes and ok_about

    eff = date.fromisoformat(notice["effective"]) if notice.get("effective") else None
    when = fmt_date(eff, lang) if eff else t["unclear"]
    routes = ", ".join(matched)
    prefix = t["tomorrow"] if reminder else t["new"]
    short_date = (f"{eff.day}/{eff.month}" if eff else "?")
    subject = f"[{prefix}] {routes} · {short_date} · {title}"[:180]

    def para(s: str) -> str:
        return "".join(f"<p style='margin:0 0 10px'>{html.escape(x)}</p>" for x in s.split("\n\n") if x.strip())

    tr_link = translate.google_translate_link(notice["url"], lang)
    footer = t["footer"] if translated else t["footer_pl"]
    body_html = f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:620px;color:#1a1a1a;line-height:1.5">
{f'<p style="background:#fff4d6;padding:10px 12px;border-radius:6px;margin:0 0 14px"><b>{html.escape(t["reminder"])}</b></p>' if reminder else ''}
<h2 style="font-size:19px;margin:0 0 12px">{html.escape(title)}</h2>
<table style="border-collapse:collapse;margin:0 0 16px;font-size:15px">
<tr><td style="padding:3px 14px 3px 0;color:#666">{t['routes']}</td><td style="padding:3px 0"><b>{html.escape(routes)}</b></td></tr>
<tr><td style="padding:3px 14px 3px 0;color:#666">{t['starts']}</td><td style="padding:3px 0"><b>{html.escape(when)}</b></td></tr>
</table>
{'' if translated else f'<p style="color:#a33;font-size:13px">{html.escape(t["no_tr"])}</p>'}
{f'<h3 style="font-size:15px;margin:18px 0 8px">{t["changes"]}</h3>' + para(changes) if changes else ''}
{f'<h3 style="font-size:15px;margin:18px 0 8px">{t["about"]}</h3>' + para(about) if about else ''}
<p style="margin:18px 0 6px"><a href="{html.escape(notice['url'])}">{t['original']}</a> · <a href="{html.escape(tr_link)}">{t['tr_link']}</a></p>
<p style="color:#777;font-size:12px;margin-top:22px;border-top:1px solid #ddd;padding-top:10px">{html.escape(footer)}</p>
</div>"""

    text = "\n".join(filter(None, [
        t["reminder"] if reminder else "", title, "",
        f"{t['routes']}: {routes}", f"{t['starts']}: {when}", "",
        "" if translated else t["no_tr"],
        f"{t['changes']}:\n{changes}" if changes else "",
        f"{t['about']}:\n{about}" if about else "",
        f"{t['original']}: {notice['url']}", f"{t['tr_link']}: {tr_link}", "", footer,
    ]))

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("MAIL_FROM") or os.environ.get("SMTP_USER", "alerts@example.com")
    msg["To"] = sub["email"]
    if os.environ.get("REPLY_TO"):
        msg["Reply-To"] = os.environ["REPLY_TO"]
    msg.set_content(text)
    msg.add_alternative(body_html, subtype="html")
    return msg


class Sender:
    """Sends through SMTP, or writes .eml/.html files to outbox/ when DRY_RUN=1."""

    def __init__(self) -> None:
        self.dry = os.environ.get("DRY_RUN") == "1" or not os.environ.get("SMTP_USER")
        self.server = None
        self.outbox = Path(os.environ.get("OUTBOX", "outbox"))
        self.count = 0

    def send(self, msg: EmailMessage) -> None:
        self.count += 1
        if self.dry:
            self.outbox.mkdir(parents=True, exist_ok=True)
            stem = self.outbox / f"{self.count:03d}"
            stem.with_suffix(".eml").write_bytes(bytes(msg))
            html_part = msg.get_body(("html",))
            stem.with_suffix(".html").write_text(
                f"<p><b>To:</b> {html.escape(msg['To'])}<br><b>Subject:</b> {html.escape(msg['Subject'])}</p><hr>"
                + html_part.get_content(), encoding="utf-8")
            print(f"  [dry-run] {msg['To']}: {msg['Subject']}")
            return
        if self.server is None:
            host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
            port = int(os.environ.get("SMTP_PORT", "465"))
            self.server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60)
            self.server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        self.server.send_message(msg)
        print(f"  sent to {msg['To']}: {msg['Subject']}")

    def close(self) -> None:
        if self.server:
            self.server.quit()
