"""F27: "open youtube" is a shortcut: one open_url through act(), no model
call, no screenshot, and the turn ends. Apps and files route as before, and
during a walkthrough F26 still asks first. Offline; Replay isolates data."""

from __future__ import annotations

import pytest

from backend.companion import router, session
from companion_replay import Replay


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
def test_open_a_site_is_one_open_url_with_no_model_and_no_look(replay, opened, text, name, url):
    snap = replay.fixture("finder")
    r = replay.run(snap, text, 'say("never asked")')
    assert opened == [url]
    assert not r.calls and replay.captures == 0          # no brain call, no screenshot
    assert r.first("line")["text"] == f"Opening {name}."
    assert r.trace["path"] == "shortcut:open_site" and r.trace["router"]["rule"] == "shortcut:open_site"
    step = next(s for s in r.trace["steps"] if s["cmd"] == "open_url")
    assert step["tier"] == "reversible" and step["result"] == "opened"
    assert step["args"] == {"host": url.split("/")[2]}  # the trace keeps only the host
    assert session.STATE.guide is None and r.of("end")[-1]["guiding"] is False


@pytest.mark.parametrize("text", ["open finder", "open my invoice"])
def test_apps_and_files_route_as_before(replay, opened, text):
    assert router.shortcut(router.Request(text=text)) is None
    r = replay.run(replay.fixture("finder"), text, 'say("Here it is.")')
    assert not opened and r.calls and r.trace["path"] != "shortcut:open_site"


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
