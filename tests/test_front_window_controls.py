"""F61: the model is sent the front window's controls (the window under the
mouse, else the active one) plus the menu bar and any open menu or popup,
and the parts of that window (a toolbar strip, a sheet and the document it
belongs to); never the controls of a separate window behind it, even one of
the same app. Offline, on the recorded fixtures."""

from __future__ import annotations

import pytest

from companion_replay import Replay


def _ctl(rp, snap):
    return rp.controls(snap)


def _has(ctls, name, kind):
    return any(c["name"] == name and c["kind"] == kind for c in ctls)


def test_finder_sends_the_front_window_and_the_menu_bar_only(monkeypatch, tmp_path):
    rp = Replay(monkeypatch, tmp_path)
    snap = rp.fixture("finder")
    ctls = _ctl(rp, snap)
    assert _has(ctls, "icon view", "combobox")     # the front window's view menu
    assert _has(ctls, "Search", "button")
    assert _has(ctls, "File", "menuitem")          # the menu bar
    assert not _has(ctls, "list view", "radio")    # the "Downloads" window behind (F61: fi-list-view)
    front = snap["window"]["rect"]
    for c in ctls:
        if c["kind"] == "menuitem" and c["rect"][1] < 40:
            continue  # the menu bar
        x, y = c["rect"][0] + c["rect"][2] / 2, c["rect"][1] + c["rect"][3] / 2
        f = [v * 0.87 for v in front]  # recorded pixels -> the logical points controls are in (approx.)
        assert f[0] - 4 <= x <= f[0] + f[2] + 4 and f[1] - 4 <= y <= f[1] + f[3] + 4, c


def test_a_zoom_button_behind_isnt_offered(monkeypatch, tmp_path):
    rp = Replay(monkeypatch, tmp_path)
    ctls = _ctl(rp, rp.fixture("finder"))
    # fi-new-folder's last target snapped to the Downloads window's zoom button (F61)
    zooms = [c for c in ctls if "zoom the window" in c["name"]]
    assert all(c["rect"][1] > 120 for c in zooms), zooms


def test_system_settings_drops_the_finder_windows_behind(monkeypatch, tmp_path):
    rp = Replay(monkeypatch, tmp_path)
    ctls = _ctl(rp, rp.fixture("system-settings"))
    assert _has(ctls, "Dark", "button") or any(c["name"] == "Dark" for c in ctls)
    assert not any((c.get("app") or "").startswith("explorer") or (c.get("app") or "") == "Finder" for c in ctls), \
        {c.get("app") for c in ctls}


@pytest.mark.parametrize("fixture,needs", [
    ("browser-form", [("Full name", "edit")]),   # the page, and Safari's toolbar strip above it
    ("dialog", [("Delete", "button"), ("Cancel", "button"), ("Save", "button")]),  # the sheet
])
def test_parts_of_the_front_window_stay(monkeypatch, tmp_path, fixture, needs):
    rp = Replay(monkeypatch, tmp_path)
    ctls = _ctl(rp, rp.fixture(fixture))
    for name, kind in needs:
        assert _has(ctls, name, kind), (name, kind)
