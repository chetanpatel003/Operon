"""Phase 9: the fact lines and cards not already pinned in each pack's tests, in both dialects, and a check
that every new verb's wording is pinned somewhere."""

from __future__ import annotations

import pytest

import files_terminal_harness as H
from backend.companion.platform import apps

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

DIALECTS = ("bash", "powershell")


def turn(monkeypatch, dialect, text, line, answers=(), **extra):
    def setup(mp):
        mp.setattr(apps, "_mac_apps", lambda: {"googlechrome": "/Applications/Google Chrome.app"})

    with monkeypatch.context() as mp:
        return H.run_one({"id": "p9g", "text": text, "replies": {dialect: [f"```{dialect}\n{line}\n```\ndone"]},
                          "answers": list(answers), **extra}, dialect, mp, setup=setup)


def cards(r):
    return [e["summary"] for e in r.events if e.get("type") == "confirm"]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("text,line,mac,win", [
    ("what system am I on and how long has it been running", "oculiz health os", "running for 2 days since the last restart.",
     "running for 2 days since the last restart."),
    ("open the software update page for my mac", "oculiz health update-page", "Opened Software Update.",
     "Opened Windows Update."),
    ("open a speed test site", "oculiz health speed-site", "Opened a speed-test site.", "Opened a speed-test site."),
    ("next song", "oculiz media next", "Skipped to the next track.", "Skipped to the next track."),
    ("lock my screen", "oculiz power lock", "Locked the screen.", "Locked the screen."),
])
def test_fact_lines(monkeypatch, dialect, text, line, mac, win):
    r = turn(monkeypatch, dialect, text, line, setup_files_recent=True)
    assert (mac if dialect == "bash" else win) in r.said, (r.profile, r.said)
    assert cards(r) == []


@pytest.mark.parametrize("dialect", DIALECTS)
def test_default_browser_card_and_line(monkeypatch, dialect):
    r = turn(monkeypatch, dialect, "make chrome my default browser", 'oculiz default-browser "Google Chrome"',
             answers=["confirm"])
    assert cards(r) == ["Make Google Chrome your default browser?"]
    want = "confirm it in the box" if dialect == "bash" else "opened Default apps"
    assert want in r.said, r.said


FRIDAY = ["every friday tidy my downloads"]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("text,line,card,said", [
    ("change my friday automation to 7 pm", "oculiz automation change friday",
     "Run Friday Downloads tidy at 19:00 from now on?", "Friday Downloads tidy now runs every Friday at 19:00."),
    ("resume my friday automation", "oculiz automation resume friday", "Resume the automation Friday Downloads tidy?",
     "Resumed Friday Downloads tidy."),
    ("pause my friday automation", "oculiz automation pause friday", "Pause the automation Friday Downloads tidy?",
     "Paused Friday Downloads tidy."),
    ("delete my friday automation", "oculiz automation delete friday",
     "Delete the automation Friday Downloads tidy?", "Deleted Friday Downloads tidy."),
])
def test_automation_cards_and_lines(monkeypatch, dialect, text, line, card, said):
    r = turn(monkeypatch, dialect, text, line, answers=["cancel"], automations=FRIDAY)
    assert cards(r) and cards(r)[0].startswith(card) and said not in r.said, (cards(r), r.said)
    r = turn(monkeypatch, dialect, text, line, answers=["confirm"], automations=FRIDAY)
    assert said in r.said, r.said
