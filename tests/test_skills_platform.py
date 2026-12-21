"""F34: teach mode goes through the platform layer. A click taught on a
Windows display at 150% arrives from the overlay in physical pixels, is
converted at the edge, and the skill keeps no screen coordinates (only the
control's name, kind, aid, class, its window, and `rel`, a fraction of the
window). Replayed, "Do it for me" clicks the same logical point. A skill
saved before phase 2 still replays. Offline; the Replay isolates data."""

from __future__ import annotations

import asyncio
import copy
import json
import re

import pytest
from fastapi.testclient import TestClient

from backend import skills
from backend.companion import session


@pytest.fixture(autouse=True)
def _skills_switched_on(monkeypatch):
    """Skills are off for launch (skills.ENABLED); these tests keep the stored code working."""
    from backend import skills as _sk

    monkeypatch.setattr(_sk, "ENABLED", True)
from backend.companion.platform.win import WinPlatform
from companion_replay import Replay


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def _email(snap) -> list[int]:
    for answers in snap["elements"].values():
        for c in answers[-1]:
            if c.get("kind") == "edit" and re.search(r"e-?mail", c.get("name") or "", re.I):
                return c["rect"]
    pytest.skip("browser-form has no Email field: re-record it")


def _windows_at_150(snap: dict) -> dict:
    snap = copy.deepcopy(snap)
    snap["platform"] = "win32"  # through the real WinPlatform, as physical pixels
    for m in [snap["monitor"], *snap.get("monitors", [])]:
        m["scale"] = 1.5
    return snap


@pytest.fixture
def shell(monkeypatch):
    """The Rust shell's click, as WinPlatform sends it (physical pixels)."""
    sent: list[tuple[float, float]] = []

    class Shell:
        def input(self, kind, **a):
            sent.append((a["x"], a["y"]))
            return True

    real_init = WinPlatform.__init__

    def init(self, src=None):
        real_init(self, src)
        self.shell = Shell()

    monkeypatch.setattr(WinPlatform, "__init__", init)
    return sent


def _replay_skill(replay, snap, sid) -> dict:
    """Start the skill, then "Do it for me" on its first step: the click step."""
    replay.run(snap, None, "", skill=sid)
    g = session.STATE.guide
    assert g is not None and g.skill and g.target and g.target.get("screen"), "the skill didn't point at its control"
    r = replay.run(snap, None, "", continue_guide=True, do_it=True)
    return next(x for x in r.trace["steps"] if x["cmd"] == "click")


def test_a_skill_taught_and_replayed_at_150_percent_clicks_the_same_logical_point(replay, shell):
    snap = _windows_at_150(replay.fixture("browser-form"))
    x, y, w, h = _email(snap)
    cx, cy = x + w / 2, y + h / 2
    replay._install(snap)
    from backend.main import app

    skills.record_start()
    # The overlay reports the user's click in physical pixels (150%).
    r = TestClient(app).post("/api/skills/record/click", json={"x": cx * 1.5, "y": cy * 1.5}).json()
    assert r["ok"] and r["steps"] == 1 and not r.get("own")
    sk = asyncio.run(skills.record_finish("Fill in the email"))
    step = sk["steps"][0]
    assert step["target"]["name"] and re.search(r"e-?mail", step["target"]["name"], re.I)
    assert step["target"]["kind"] == "edit"
    assert not {"x", "y", "rect"} & set(step) and not {"x", "y", "rect"} & set(step["target"])  # no screen coordinates
    click = _replay_skill(replay, snap, sk["id"])
    assert click["result"] == "ok" and click["path"] == "socket"
    assert abs(click["args"]["x"] - cx) <= 1 and abs(click["args"]["y"] - cy) <= 1  # the same logical point
    assert len(shell) == 1 and abs(shell[0][0] - cx * 1.5) <= 2 and abs(shell[0][1] - cy * 1.5) <= 2


OLD_SKILL = {  # as saved before phase 2 (Windows-style app key, `rel`, no coordinates)
    "id": "old0skill001", "title": "Fill in the email", "summary": "", "expert": "office", "app": "chrome.exe",
    "steps": [{"n": 1, "action": "click", "target": {"name": "Email", "kind": "edit", "aid": "", "cls": ""},
               "say": "Click the “Email” box", "window": {"title": "Test form", "process": "chrome.exe"},
               "rel": [0.31, 0.42]}],
    "source": "taught", "runs": 3, "last_run": 1764900000, "saved_s": 12, "created": 1764800000,
}


@pytest.mark.parametrize("on", ["mac", "windows-150"])
def test_an_old_saved_skill_still_replays(replay, shell, monkeypatch, on):
    from test_companion_act import Overlay

    overlay = Overlay(monkeypatch, "ok")  # the Mac recording has no shell socket: the overlay clicks
    snap = replay.fixture("browser-form")
    x, y, w, h = _email(snap)
    name = next(c["name"] for answers in snap["elements"].values() for c in answers[-1]
                if c.get("kind") == "edit" and re.search(r"e-?mail", c.get("name") or "", re.I))
    if on == "windows-150":
        snap = _windows_at_150(snap)
    old = json.loads(json.dumps(OLD_SKILL))
    old["steps"][0]["target"]["name"] = name  # the field's name as this recording has it
    path = skills._dir() / f"{old['id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(old), encoding="utf-8")
    assert skills.get(old["id"])["steps"][0]["target"]["name"] == name
    click = _replay_skill(replay, snap, old["id"])
    assert click["result"] == "ok"
    assert abs(click["args"]["x"] - (x + w / 2)) <= 1 and abs(click["args"]["y"] - (y + h / 2)) <= 1
    if on == "windows-150":
        assert click["path"] == "socket" and len(shell) == 1 and not overlay.asked
        assert abs(shell[0][0] - (x + w / 2) * 1.5) <= 2 and abs(shell[0][1] - (y + h / 2) * 1.5) <= 2
    else:
        assert click["path"] == "overlay" and len(overlay.asked) == 1
