"""Live, 20 Dec, a real build: Accessibility was off after a rebuild, every look read 0 controls and the engine spent
about 7 credits clicking blind by pixel, with no word to the user. With Accessibility off on a Mac the engine now says
so once, with no model call, and still does what needs no screen (opening a site, answering). The microphone has its
own state and a request. Fakes only."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import macos
from backend.companion.engine import entry
from backend.companion.engine.loop import DONE, REFUSED
from tests.test_engine_everyday import Host, Model, Turn, world  # noqa: F401  (the fixture and fakes)

pytestmark = pytest.mark.engine_routing


def _health(ax: bool):
    return lambda self: {"accessibility": ax, "screen_recording": True, "microphone": "allowed"}


async def _run(world, monkeypatch, words, ax, state="app", mac=True):
    install, said, launched, handed = world
    w = install(state)
    monkeypatch.setattr(type(w), "health", _health(ax), raising=False)
    monkeypatch.setattr(entry, "_is_mac", lambda: mac)
    model = Model(words)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: model)
    Model.calls = 0
    host, t = Host(), Turn(words)
    res = await asyncio.wait_for(entry.run(t, host, words), 10)
    return res, host, w


async def test_a_screen_request_with_accessibility_off_says_so_and_costs_one_text_call_at_most(world, monkeypatch):
    res, host, w = await _run(world, monkeypatch, "click the first video", ax=False)
    assert res.outcome == REFUSED and res.line == entry.ACCESSIBILITY_LINE
    # one text-only planning call (the words must be read to know the screen is needed), never a screenshot loop
    assert Model.calls <= 1 and not w.performed and not w.inputs


async def test_opening_a_site_still_works_with_accessibility_off(world, monkeypatch):
    res, host, w = await _run(world, monkeypatch, "open youtube", ax=False)
    assert res.outcome == DONE and len(host.opened) == 1 and Model.calls == 1  # the planner's, 25 Dec


async def test_with_accessibility_on_a_screen_request_is_not_stopped_by_the_permission_line(world, monkeypatch):
    res, host, w = await _run(world, monkeypatch, "click the first video", ax=True)
    assert res.line != entry.ACCESSIBILITY_LINE


async def test_off_a_mac_the_permission_never_matters(world, monkeypatch):
    res, host, w = await _run(world, monkeypatch, "click the first video", ax=False, mac=False)
    assert res.line != entry.ACCESSIBILITY_LINE


def test_unknown_permission_is_never_a_reason_to_refuse(monkeypatch):
    from backend.companion import platform

    class P:
        def health(self):
            return {"accessibility": None}

    monkeypatch.setattr(entry, "_is_mac", lambda: True)
    monkeypatch.setattr(platform, "get", lambda: P())
    assert entry._accessibility_missing() is False

    class Broken:
        def health(self):
            raise RuntimeError("no")

    monkeypatch.setattr(platform, "get", lambda: Broken())
    assert entry._accessibility_missing() is False


@pytest.mark.parametrize("status,word", [(3, "allowed"), (2, "denied"), (1, "denied"), (0, "undecided")])
def test_microphone_status_words(monkeypatch, status, word):
    import sys
    import types

    av = types.SimpleNamespace(
        AVMediaTypeAudio="soun",
        AVCaptureDevice=types.SimpleNamespace(authorizationStatusForMediaType_=lambda t: status))
    monkeypatch.setitem(sys.modules, "AVFoundation", av)
    assert macos.microphone_status() == word


def test_requesting_the_microphone_asks_macos_once_and_says_whether_it_could(monkeypatch):
    import sys
    import types

    asked = []
    av = types.SimpleNamespace(
        AVMediaTypeAudio="soun",
        AVCaptureDevice=types.SimpleNamespace(
            requestAccessForMediaType_completionHandler_=lambda t, cb: asked.append(t)))
    monkeypatch.setitem(sys.modules, "AVFoundation", av)
    assert macos.request_microphone() is True and asked == ["soun"]
    monkeypatch.setitem(sys.modules, "AVFoundation", types.SimpleNamespace())
    assert macos.request_microphone() is False
