"""Run with:  python -m pytest -q"""
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from alertbot import extract  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("Autobusy 114, 125 i 245 wracają na swoje stałe trasy.", ["114", "125", "245"]),
    ("tramwaje linii 2, 6 i 7 pojadą objazdem do Leśnicy", ["2", "6", "7"]),
    ("Linia N (stała trasa)", ["N"]),
    ("Zmiany w kursowaniu linii 948.", ["948"]),
    ("autobusy linii zastępczej 702 o 22:00", ["702"]),
    ("linie A, D oraz K", ["A", "D", "K"]),
    ("tramwaje nr 0L i 0P", ["0L", "0P"]),
    ("tramwaje 19 grudnia pojadą objazdem", []),      # a day, not a route
    ("linia do Leśnicy", []),                         # Polish word, not route "D"
    ("Autobusy MPK i PT Kłosok", []),                 # operator names
])
def test_find_lines(text, expected):
    assert extract.find_lines(text) == expected


@pytest.mark.parametrize("title,body,pub,expected", [
    ("19 grudnia 2026 r. Koniec remontu", "Data publikacji: 11.12.2026 06:40", date(2026, 12, 11), date(2026, 12, 19)),
    ("Autobusy 930 od poniedziałku 21 września pojadą objazdem", "", date(2026, 9, 20), date(2026, 9, 21)),
    ("Nowe trasy", "Od 7 stycznia linia 3 wraca", date(2026, 12, 20), date(2027, 1, 7)),
    ("Objazd", "W dniach 14–20 grudnia tramwaje 12 i 13", date(2026, 12, 12), date(2026, 12, 14)),
    ("Kolizja na A4", "Utrudnienia zakończone.", date(2026, 12, 8), None),
])
def test_effective_date(title, body, pub, expected):
    assert extract.effective_date(title, body, pub) == expected


def test_passages_keep_only_subscribed_sections():
    body = "Wstęp o zmianach w komunikacji od 19 grudnia, dość długi akapit wprowadzający.\n" \
           "Linia N (stała trasa)\n- Dworzec – Osiedle\nLinia 150 (zmiana trasy)\n- Pętla – Rynek"
    out = extract.passages_for(body, {"150"})
    assert "Linia 150" in out and "Pętla" in out and "Linia N" not in out


def test_end_to_end_dry_run(tmp_path):
    fx = ROOT / "tests" / "fixtures"
    feed = (fx / "feed.template.xml").read_text(encoding="utf-8").replace("FIXTURES", str(fx))
    (tmp_path / "feed.xml").write_text(feed, encoding="utf-8")
    subs = [{"email": "a@example.com", "lines": ["12"]}, {"email": "b@example.com", "lines": ["150"], "lang": "ko"},
            {"email": "c@example.com", "lines": ["99"]}]
    env = os.environ | {"PYTHONPATH": str(ROOT), "FEED_URL": f"file://{tmp_path}/feed.xml", "DRY_RUN": "1",
                        "SUBSCRIBERS_JSON": json.dumps(subs), "DEEPL_API_KEY": ""}
    run = lambda *a: subprocess.run([sys.executable, "-m", "alertbot.main", *a], cwd=tmp_path, env=env,
                                    capture_output=True, text=True, check=True).stdout
    first = run()                    # first run: only remembers what is already there
    assert "0 email(s)" in first.splitlines()[-1]
    out = run("--backfill", "3")     # now process them
    assert "a@example.com" in out and "b@example.com" in out and "c@example.com" not in out
    assert "not a transit notice" in out
    again = run()                    # nothing new: nothing sent twice
    assert "Done. 0 email(s)." in again
    log = (tmp_path / "state" / "notices.csv").read_text(encoding="utf-8")
    assert "2026-12-19" in log and "2026-12-14" in log


def test_first_run_with_backfill_only_processes_newest(tmp_path):
    fx = ROOT / "tests" / "fixtures"
    feed = (fx / "feed.template.xml").read_text(encoding="utf-8").replace("FIXTURES", str(fx))
    (tmp_path / "feed.xml").write_text(feed, encoding="utf-8")
    env = os.environ | {"PYTHONPATH": str(ROOT), "FEED_URL": f"file://{tmp_path}/feed.xml", "DRY_RUN": "1",
                        "SUBSCRIBERS_JSON": json.dumps([{"email": "x@example.com", "lines": ["*"]}]), "DEEPL_API_KEY": ""}
    out = subprocess.run([sys.executable, "-m", "alertbot.main", "--backfill", "1"], cwd=tmp_path, env=env,
                         capture_output=True, text=True, check=True).stdout
    assert "Bujwida" in out and "Testowej" not in out
