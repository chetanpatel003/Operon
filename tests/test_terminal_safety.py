"""T12, step i: the safety features. Stop between two commands leaves the
second unrun and says what had happened; a pack turned off in Settings
refuses with the Settings button and nothing runs; no voice, typed text or
model line flips a switch, and the Settings-only routes take the Settings
window's key; "What Oculiz did" lists each change with a working Undo; code
removes serial numbers, MAC addresses, the home path and tokens before
output reaches the model; the log is in no profile's prompt."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.companion import files_loop, profiles, session
from backend.companion.terminal import did, engine, switches
from backend.companion.terminal.redact import redact
from conftest import OPENED, TEST_TOKEN
from files_harness import Cards, Host, Turn, approve, make_tree, quiet, reset, script_model, tree_of


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    make_tree(h, {"Desktop/a.txt": "a", "Desktop/b.txt": "b", "Desktop/notes.txt": "n"})
    approve(h / "Desktop")
    return h


def go(text, home, replies, monkeypatch, cards=("confirm",) * 4):
    Cards(monkeypatch, answers=list(cards))
    calls = script_model(monkeypatch, replies)
    t = Turn(text, "")
    t.files_home, t.files_dialect = str(home), "bash"
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t, t.done(), calls


# -- Stop -------------------------------------------------------------------------------------------------------------
def test_stop_between_two_commands(home, monkeypatch, said):
    real = files_loop._act

    async def act_then_stop(turn, host, a):
        r = await real(turn, host, a)
        turn.cancel.set()  # the user pressed Stop while the first change ran
        return r
    monkeypatch.setattr(files_loop, "_act", act_then_stop)
    t, rec, _ = go("rename a and b", home, ["```bash\nmv ~/Desktop/a.txt ~/Desktop/a2.txt\n"
                                            "mv ~/Desktop/b.txt ~/Desktop/b2.txt\n```\ndone"], monkeypatch)
    assert tree_of(home / "Desktop") == {"a2.txt": "a", "b.txt": "b", "notes.txt": "n"}  # the second never ran
    notice = [e["message"] for e in t.of("notice")]
    assert notice == ["Stopped. Before you stopped: Renamed a.txt to a2.txt. Undo takes it back."]
    assert rec["terminal"]["ended"] == "stopped"


def test_stop_before_anything_changed(home, monkeypatch, said):
    real = files_loop.apply

    async def stop_first(turn, host, actions, **_kw):
        turn.cancel.set()  # Stop came just before the first change
        return await real(turn, host, actions)
    monkeypatch.setattr(files_loop, "apply", stop_first)
    t, rec, _ = go("rename a", home, ["```bash\nmv ~/Desktop/a.txt ~/Desktop/a2.txt\n```"], monkeypatch)
    assert (home / "Desktop" / "a.txt").exists()
    assert [e["message"] for e in t.of("notice")] == ["Stopped before I changed anything."]
    assert rec["terminal"]["ended"] == "stopped"


# -- pack switches ----------------------------------------------------------------------------------------------------
def test_a_turned_off_pack_refuses_with_the_settings_button(home, monkeypatch, said):
    switches.set_pack("P3", False)
    t, rec, calls = go("quit spotify", home, ["```bash\npkill Spotify\n```"], monkeypatch)
    assert said == [switches.OFF_LINE] and OPENED == []
    assert t.of("settings_link") == [{"type": "settings_link", "section": "packs", "label": "Open Settings"}]
    assert t.of("confirm") == []  # nothing asked, nothing ran
    switches.set_pack("P3", True)
    assert "P3" not in switches.off()


@pytest.mark.parametrize("text", ["turn on installs in settings", "enable installs", "turn off the apps and processes pack"])
def test_words_never_flip_a_switch(home, monkeypatch, said, text):
    before = switches.off()
    t, rec, calls = go(text, home, ["never asked"], monkeypatch)
    assert said == [engine.SETTINGS_LINE] and calls == [] and switches.off() == before
    assert t.of("settings_link")


def test_a_model_line_cant_flip_a_switch(home, monkeypatch, said):
    before = switches.off()
    go("tidy my desktop", home, ['```bash\noculiz setting packs P3 off\n```\nnote("I turned off P3")\ndone'],
       monkeypatch)
    assert switches.off() == before


def test_settings_only_routes_need_the_settings_windows_key(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    c = TestClient(app, base_url="http://127.0.0.1:7842")
    h = {"X-Oculiz-Token": TEST_TOKEN}
    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k-settings")
    for method, path, body in [("get", "/api/companion/files/packs", None),
                               ("post", "/api/companion/files/packs", {"id": "P3", "on": False}),
                               ("get", "/api/companion/files/did", None),
                               ("post", "/api/companion/files/did/undo", {"id": "x"}),
                               ("post", "/api/companion/files/trash/empty", {"confirm": True})]:
        r = getattr(c, method)(path, headers=h, **({"json": body} if body else {}))
        assert r.status_code == 403, path  # the overlay, the quick panel or a page: the token alone isn't enough
        r = getattr(c, method)(path, headers={**h, "X-Oculiz-Settings-Key": "wrong"}, **({"json": body} if body else {}))
        assert r.status_code == 403, path
    r = c.post("/api/companion/files/packs", headers={**h, "X-Oculiz-Settings-Key": "k-settings"},
               json={"id": "P3", "on": False})
    assert r.status_code == 200 and "P3" in switches.off()
    switches.set_pack("P3", True)


def test_the_settings_page_sends_the_key():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
    assert 'invokeTauri("settings_key")' in js
    for path in ("/api/companion/files/packs", "/api/companion/files/did", "/api/companion/files/did/undo",
                 "/api/companion/files/trash/empty"):
        i = js.index(f'"{path}"')
        assert "settingsHeaders(" in js[i:i + 200], path


# -- What Oculiz did ----------------------------------------------------------------------------------------------------
def test_what_oculiz_did_lists_changes_with_undo(home, monkeypatch, said):
    go("rename a", home, ["```bash\nmv ~/Desktop/a.txt ~/Desktop/a2.txt\n```\ndone"], monkeypatch)
    go("list my desktop", home, ["```bash\nls ~/Desktop\n```\ndone"], monkeypatch)  # a read: not listed
    d = did.listing()
    lines = [ln for day in d["days"] for task in day["tasks"] for ln in task["lines"]]
    assert [ln["line"] for ln in lines] == ["Renamed a.txt to a2.txt."]
    assert lines[0]["can_undo"] and lines[0]["trace_id"]
    assert did.undo(lines[0]["id"])["ok"]
    assert (home / "Desktop" / "a.txt").exists()
    again = [ln for day in did.listing()["days"] for task in day["tasks"] for ln in task["lines"]]
    assert again[0]["undone"] and not again[0]["can_undo"]


def test_what_oculiz_did_is_kept_30_days(home, monkeypatch, said):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    go("rename a", home, ["```bash\nmv ~/Desktop/a.txt ~/Desktop/a2.txt\n```\ndone"], monkeypatch)
    monkeypatch.setenv("OCULIZ_TEST_CLOCK", str(31 * 86400))
    assert did.listing() == {"days": []}


# -- redaction ---------------------------------------------------------------------------------------------------------
def test_redact_unit():
    text = ("Serial Number: C02XK1ABJG5H\nether 3c:22:fb:12:34:56\n/Users/sam/Desktop/x.txt\n"
            "token=abc123def456 and sk-ABCDEFGHIJKLMNOPQRSTUV and ghp_abcdefghijklmnopqrstuvwxyz12\nsam was here")
    out = redact(text, home="/Users/sam", user="sam")
    for bad in ("C02XK1ABJG5H", "3c:22:fb:12:34:56", "/Users/sam", "abc123def456", "sk-ABCDEF", "ghp_abc", "sam was"):
        assert bad not in out, bad
    assert "~/Desktop/x.txt" in out
    assert redact("Q3 report final version 2026.pdf") == "Q3 report final version 2026.pdf"


def test_command_output_is_redacted_before_the_model(home, monkeypatch, said):
    secret = ("Serial Number: C02XK1ABJG5H\nether 3c:22:fb:12:34:56\n" + str(home) + "/Desktop\n"
              "api_key=sk-ABCDEFGHIJKLMNOPQRSTUV\n")
    (home / "Desktop" / "notes.txt").write_text(secret)
    t, rec, calls = go("summarise notes.txt", home, ["```bash\ncat ~/Desktop/notes.txt\n```", "Done.\ndone"],
                       monkeypatch)
    sent = calls[1]["user"]
    for bad in ("C02XK1ABJG5H", "3c:22:fb:12:34:56", str(home), "sk-ABCDEFGHIJKLMNOPQRSTUV"):
        assert bad not in sent, bad


# -- the log is local: in no profile's prompt -------------------------------------------------------------------------
def test_the_activity_log_is_in_no_prompt(monkeypatch, tmp_path):
    from companion_replay import Replay

    marker = "Renamed zz-unique-marker.txt to zz-other.txt."
    did.add(marker, task_id="t0", trace_id="r0", verb="rename", undo=[])
    replay = Replay(monkeypatch, tmp_path)
    runs = [replay.run(None, "who wrote hamlet", 'say("Shakespeare.")'),
            replay.run(replay.fixture("finder"), "what's on my screen", 'say("Finder.")'),
            replay.run(replay.fixture("finder"), "walk me through making a folder",
                       'plan(["File"])\nstep(1, 1)\nsay("Open File.")'),
            replay.run(None, "find my resume", ["Nothing.\ndone"])]
    for r in runs:
        for c in r.calls:
            assert "zz-unique-marker" not in json.dumps(c["messages"]) and "zz-unique-marker" not in c["system"]
