"""F27, folded into Files in phase 8 (F79): "open youtube" routes to Files
(rule words:open_site), whose rules fast path writes the command line
"open https://…": no model call, no screenshot, a fact line written by code,
and the turn ends. During a walkthrough F26 still asks first. Offline;
Replay isolates data; nothing is really opened (tests/conftest.py)."""

from __future__ import annotations

import pytest

from backend.companion import router, session
from companion_replay import Replay
from conftest import OPENED


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


@pytest.fixture
def opened(monkeypatch):
    urls: list[str] = []
    monkeypatch.setattr(session.CompanionHost, "open_url", lambda self, url: urls.append(url))
    return urls


@pytest.mark.parametrize("text,name,url", [
    ("open youtube", "YouTube", "https://www.youtube.com"),
    ("please open gmail", "Gmail", "https://mail.google.com"),
    ("go to example.com", "example.com", "https://example.com"),
])
def test_open_a_site_is_one_command_with_no_model_and_no_look(replay, opened, text, name, url):
    snap = replay.fixture("finder")
    r = replay.run(snap, text, 'say("never asked")')
    assert OPENED == [["/usr/bin/open", url]] and opened == []  # the Files opener, recorded, never run
    assert not r.calls and replay.captures == 0          # no brain call, no screenshot
    assert r.first("line")["text"] == f"Opened {name}."  # the fact line, from code
    assert r.trace["profile"] == "files" and r.trace["router"]["rule"] == "words:open_site"
    assert r.trace["terminal"]["calls"] == 0 and r.trace["terminal"]["budget_kind"] == "rules"
    step = next(s for s in r.trace["steps"] if s["cmd"] == "term_read")
    assert step["tier"] == "read_only" and url not in str(step)  # the trace never keeps the URL
    assert session.STATE.guide is None and r.of("end")[-1]["guiding"] is False


@pytest.mark.parametrize("text", ["open finder", "open my invoice"])
def test_apps_and_files_go_to_files_with_the_model(replay, opened, text):
    assert router.shortcut(router.Request(text=text)) is None
    r = replay.run(replay.fixture("finder"), text, 'say("Here it is.")')
    assert not opened and not OPENED and r.calls and r.trace["profile"] == "files"
    assert r.trace["router"]["rule"] == "words:files_do"


def test_open_youtube_during_a_walkthrough_still_asks(replay, opened):
    snap = replay.fixture("system-settings")
    replay.run(snap, "walk me through switching to dark mode",
               'plan(["Open Appearance", "Pick Dark"])\nstep(1, 2)\nsay("Open Appearance.")')
    r = replay.run(snap, "open youtube", 'say("never asked")')
    assert not opened and r.trace["router"]["rule"] == "ask:new_task"
    assert "Stop that and open youtube instead?" in r.first("line")["text"]


def test_a_walkthrough_that_one_open_url_finishes_ends_with_done(replay, opened):
    """Guide is told to finish with done() right after an open_url that completes the goal."""
    r = replay.run(replay.fixture("finder"), "walk me through opening the YouTube website",
                   'say("Opening YouTube for you.")\nopen_url("https://www.youtube.com")\ndone()')
    assert "If a single open_url(...) completes what they asked" in r.calls[0]["system"]
    assert opened == ["https://www.youtube.com"]
    assert r.of("guide_done") and not r.of("step") and not r.of("target")
    assert session.STATE.guide is None
