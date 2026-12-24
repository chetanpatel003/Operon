"""Bug 43 (live, 23 Dec 2026): WhatsApp for Mac's own name starts with an invisible left-to-right mark ("\\u200eWhatsApp"),
so after "open WhatsApp" its window, already in front, was never recognised and the engine waited 25 s for it. Every
comparison of app, process and window names goes through backend/same_name.py. Offline, on fake windows."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import apps, same_name
from backend.companion import platform, sites
from backend.companion.engine import entry
from backend.companion.engine.modes import Mode
from backend.companion.terminal import tiers

LRM, RLM, ZWSP, ZWJ, BOM = "\u200e", "\u200f", "\u200b", "\u200d", "\ufeff"
MARKS = [LRM, RLM, ZWSP, ZWJ, BOM]
OLD = {"hwnd": 1, "pid": 70, "process": "chrome", "app": "Google Chrome", "rect": [0, 0, 1000, 800], "title": "News"}
WHATSAPP = {"hwnd": 2, "pid": 80, "process": LRM + "whatsapp", "app": LRM + "WhatsApp", "rect": [0, 0, 1000, 800],
            "title": LRM + "WhatsApp"}


@pytest.mark.parametrize("mark", MARKS)
def test_a_mark_nobody_sees_never_makes_another_name(mark):
    for name in (mark + "WhatsApp", "Whats" + mark + "App", "WhatsApp" + mark):
        assert same_name.fold(name) == "whatsapp"
        assert same_name.letters(name) == "whatsapp"
        assert apps.canonical(name) == "whatsapp" and apps.same(name, "WhatsApp")
    assert same_name.program("Spotify" + mark + ".EXE" + mark) == "spotify"


def test_ordinary_names_are_as_before():
    assert same_name.fold("  Google  Chrome ") == "google chrome"
    assert same_name.fold("Notepad++") == "notepad++" and same_name.fold("Café") == "café"
    assert same_name.fold("ｗｏｒｄ") == "word" and same_name.fold("STRASSE") == same_name.fold("Straße")
    assert same_name.letters("Adobe Acrobat™ 2.0") == "adobeacrobat20"
    assert apps.canonical("EXCEL.EXE") == apps.canonical("Microsoft Excel") == "excel"
    assert apps.name("Straße.exe") == "Straße"  # what is shown keeps the name's own letters
    assert same_name.fold("WhatsApp") != same_name.fold("WhatsApp Business")
    assert same_name.fold(None) == same_name.letters("") == ""


@pytest.mark.parametrize("window", [
    {"process": LRM + "whatsapp", "app": LRM + "WhatsApp", "title": "Chats"},
    {"process": LRM + "WhatsApp.exe", "app": "", "title": "Chats"},
    {"process": "ApplicationFrameHost.exe", "app": "ApplicationFrameHost", "title": "Whats" + ZWSP + "App"},
    {"process": "ApplicationFrameHost.exe", "app": "ApplicationFrameHost", "title": "Chats - " + RLM + "WhatsApp"},
])
def test_the_apps_window_is_found_whatever_marks_it_has(window):
    w = {"hwnd": 2, "pid": 80, **window}
    assert entry.app_window([OLD, w], "WhatsApp") is w
    assert entry.app_window([OLD, w], LRM + "WhatsApp") is w
    assert entry.app_window([OLD, w], "Spotify") is None


def test_an_app_no_table_lists_is_found_too():
    w = dict(WHATSAPP, process=LRM + "signal", app=LRM + "Signal", title="Chats")
    assert entry.app_window([OLD, w], "Signal") is w


async def test_the_rebind_after_opening_whatsapp_waits_for_nothing(monkeypatch):
    now, slept = [0.0], []

    async def sleep(s):
        slept.append(s)
        now[0] += s

    async def driver(turn, host, mode):
        return None

    monkeypatch.setattr(entry, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(entry, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(entry, "_driver", driver)
    p = SimpleNamespace(windows=lambda: SimpleNamespace(front=dict(WHATSAPP), stack=[dict(WHATSAPP), dict(OLD)]),
                        show_window=lambda w: True)
    monkeypatch.setattr(platform, "get", lambda: p)
    await entry._rebind(SimpleNamespace(engine_front_hwnd=1, engine_opened_app="WhatsApp"), None, Mode.DRIVE)
    assert slept == [] and now[0] == 0.0


def test_oculiz_own_window_and_browsers_are_known_by_name():
    assert entry.own_window({"app": LRM + "Oculiz"})
    assert entry._is_what_opened({"process": "Google" + ZWSP + " Chrome"}, ("browser", ""))


def test_a_service_is_named_with_or_without_marks():
    plain = sites.service_named("send hi to Chetan on WhatsApp")
    assert plain and sites.service_named(f"send hi to Chetan on {LRM}WhatsApp") == plain
    assert sites.service_named(f"send hi to Chetan on Whats{ZWSP}App") == plain


@pytest.mark.parametrize("mark", MARKS)
def test_a_mark_opens_no_app_that_never_opens(mark):
    ctx = tiers.Ctx("bash", "/Users/demo", False)
    for name in ("Keychain" + mark + " Access", mark + "1Password", "Keychain Access.app" + mark,
                 "/Applications/" + mark + "1Password.app"):
        with pytest.raises(tiers.Never):
            tiers.launch(name, ctx)
