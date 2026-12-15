"""Step (c): macOS behind the platform interface. Each test feeds recorded
data through the real MacPlatform logic (RecordedMacSource), offline.

F10: windows() reports the real frontmost app (z-order, not a stale NSWorkspace).
F11: the System Settings sidebar is read (a row's label is in a child AXStaticText).
F12: real app names and bundle ids; never a Windows process name on a Mac.
F21: with Oculiz's type box in front, the user's app behind it is the active app.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend import apps, skills
from backend.companion import ax, prompt
from backend.companion.platform.mac import MacPlatform
from backend.companion.platform.recorded import RecordedMacSource
from companion_replay import Replay

FIXTURES = Path(__file__).parent / "fixtures" / "snapshots"


def _snap(name: str) -> dict:
    p = FIXTURES / f"{name}.json"
    if not p.exists():
        pytest.skip(f"fixture {name!r} not recorded yet")
    return json.loads(p.read_text(encoding="utf-8"))


def _mac(name: str, **kw) -> MacPlatform:
    return MacPlatform(RecordedMacSource(_snap(name), **kw))


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


# -- F10 -------------------------------------------------------------------------------
@pytest.mark.parametrize("fixture,front", [("browser-form", "Safari"), ("system-settings", "System Settings")])
def test_the_front_app_is_the_frontmost_window_not_a_stale_workspace(fixture, front):
    snap = _snap(fixture)
    assert snap["window"]["app"] == "Finder"  # what NSWorkspace (stale) said when this was recorded
    w = MacPlatform(RecordedMacSource(snap)).windows().front
    # PR F: the app's frontmost window that isn't a helper strip (Safari keeps a 96 px "Safari" strip in front of the
    # page window in this recording, as Chrome keeps three; the real window is the user's)
    from backend.companion import macos

    real = next(a for a in snap["app_windows"] if a.get("app") == front
                and not macos.is_helper({"rect": a["rect"], "layer": a.get("layer") or 0}))
    assert w["app"] == front and w["hwnd"] == real["hwnd"]


# -- F12 -------------------------------------------------------------------------------
def test_mac_windows_carry_real_names_and_bundle_ids():
    wins = _mac("finder").windows()
    finder = wins.front
    assert (finder["app"], finder["bundle_id"], finder["process"]) == ("Finder", "com.apple.finder", "finder")
    every = [wins.front, *wins.stack, *wins.popups]
    assert not any(str(w.get("process", "")).endswith(".exe") for w in every)
    assert prompt.window_line(finder).startswith("Active app: Finder")


def test_lookups_use_real_names_and_old_mac_skills_still_match():
    assert apps.canonical("Finder", "darwin") == "finder" != apps.canonical("explorer.exe", "win32")
    assert apps.same("explorer.exe", "finder") if __import__("sys").platform == "darwin" else True
    assert apps.canonical("explorer.exe", "darwin") == "finder"  # a skill saved on a Mac before phase 2
    assert skills.app_name("finder") == "Finder" and skills.app_name("excel.exe") == "Excel"
    assert skills.categorise("finder", "") == skills.categorise("explorer.exe", "") == "office"
    assert skills.categorise("com.microsoft.Excel", "") == "data"
    assert "safari" in skills.BROWSERS and "chrome" in skills.BROWSERS


# -- F21 -------------------------------------------------------------------------------
@pytest.mark.parametrize("fixture,app", [("dialog", "TextEdit"), ("spreadsheet", "Numbers")])
def test_with_the_type_box_in_front_the_users_app_is_active(fixture, app):
    snap = _snap(fixture)
    assert snap["window"]["app"] == "Oculiz"  # the type box was in front when this was recorded
    src = RecordedMacSource(snap)
    assert src.window_infos()[0]["kCGWindowOwnerName"] == "Oculiz"
    w = MacPlatform(src).windows().front
    assert w["app"] == app


def test_the_prompt_keeps_the_users_app_with_the_type_box_open(replay):
    snap = replay.fixture("dialog")
    r = replay.run(snap, "who wrote Hamlet?", 'say("Shakespeare.")')  # a question that doesn't look
    assert not r.captured
    assert 'Active app: TextEdit' in r.prompt and "Active app: Oculiz" not in r.prompt


def test_oculiz_is_never_a_window_however_it_was_started():
    src = RecordedMacSource(_snap("finder"), front_infos=[
        RecordedMacSource.info("oculiz-backend", 4242, 7, [0, 0, 500, 400], "Oculiz"),
        RecordedMacSource.info("Oculiz", 4243, 8, [0, 0, 500, 400], "Ask Oculiz")])
    wins = MacPlatform(src).windows()
    assert wins.front["app"] == "Finder" and all(w["app"] != "Oculiz" for w in wins.stack)


# -- F11 -------------------------------------------------------------------------------
class _El:
    """A stand-in accessibility element: its attributes and children."""

    def __init__(self, role, rect=None, children=(), **attrs):
        self.a = {"AXRole": role, "rect": rect, "children": list(children), **attrs}


def _sidebar() -> _El:
    """System Settings' sidebar, as the Accessibility API shows it: an outline
    whose rows have no title; each label is a child AXStaticText in a cell."""
    def row(y, label):
        return _El("AXRow", [380, y, 200, 28], [
            _El("AXCell", [380, y, 200, 28], [
                _El("AXImage", [388, y + 4, 20, 20]),
                _El("AXStaticText", [414, y + 6, 120, 16], AXValue=label)])], AXSubrole="AXOutlineRow")
    rows = [row(160 + 30 * i, n) for i, n in enumerate(["Wi-Fi", "Bluetooth", "Appearance", "Desktop & Dock"])]
    outline = _El("AXOutline", [376, 150, 210, 700], rows)
    return _El("AXWindow", [369, 46, 715, 839], [_El("AXSplitGroup", [369, 46, 715, 839], [
        _El("AXScrollArea", [376, 150, 210, 700], [outline]),
        _El("AXGroup", [600, 90, 480, 700], [_El("AXButton", [898, 108, 74, 70], AXTitle="Dark")])])])


def _fake_read(el):
    base = {k: "" for k in ("AXSubrole", "AXTitle", "AXDescription", "AXHelp", "AXPlaceholderValue", "AXIdentifier")}
    base.update({"AXValue": None, "AXEnabled": True, "AXSelected": None, "AXExpanded": None})
    return {**base, **el.a}


def test_the_system_settings_sidebar_is_read(monkeypatch):
    monkeypatch.setattr(ax, "_read", _fake_read)
    out: list[dict] = []
    ax._walk([_sidebar()], (0, 0, 1470, 956), 2.0, False, out)
    rows = [c for c in out if c["kind"] == "treeitem"]
    assert [c["name"] for c in rows] == ["Wi-Fi", "Bluetooth", "Appearance", "Desktop & Dock"]
    assert any(c["name"] == "Dark" for c in out)
    assert all(c["path"][0] == "window:0" for c in out)  # every control has its place in the tree (C2)
    assert len({tuple(c["path"]) for c in out}) == len(out)


def test_the_recorded_system_settings_fixture_has_its_sidebar():
    snap = _snap("system-settings")
    names = {c.get("name") for answers in snap["elements"].values() for c in answers[-1]}
    if "Appearance" not in names:
        pytest.skip("re-record system-settings (F11: recorded before the sidebar fix)")
    assert {"Appearance", "Dark"} <= names
