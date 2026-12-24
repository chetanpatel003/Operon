"""Bug 26: ax.focused() asked only the system which control has the keyboard. On a real Mac that question fails now and
then (measured, 25 Dec: -25204, -25208), and every check behind it ran without an answer: is this a password box, is it
a text box, did the click reach the box. The apps are asked themselves then. No real Accessibility call here."""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

from backend.companion import ax

SYS, KEYBOARD, FRONT = "sys", 11, 22  # the system, the app with the keyboard, the app whose window is in front
FIELD = {"AXRole": "AXTextField", "AXTitle": "Search", "rect": [1, 2, 3, 4]}


@pytest.fixture
def mac(monkeypatch):
    """`says`: what each asked thing answers for AXFocusedUIElement; a list answers in turn. `app`: AXFocusedApplication."""
    m = SimpleNamespace(says={}, app=None, front=FRONT, fields={}, owner={}, asked=[])

    def attr(el, name):
        if name == "AXFocusedApplication":
            return m.app
        if name != "AXFocusedUIElement":
            return None
        m.asked.append(el)
        got = m.says.get(el)
        return (got.pop(0) if got else None) if isinstance(got, list) else got

    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementCreateSystemWide=lambda: SYS,
        AXUIElementGetPid=lambda el, _: (0, m.owner.get(el, el if isinstance(el, int) else 4242))))
    monkeypatch.setattr(ax, "_attr", attr)
    monkeypatch.setattr(ax, "_app", lambda pid: pid)
    monkeypatch.setattr(ax, "_front_pid", lambda: m.front)
    monkeypatch.setattr(ax, "_read", lambda el: dict(m.fields.get(el, FIELD)))
    return m


def held():
    got = ax.hold_focused()
    return got[0] if got else None


READS = [ax.focused, held]


@pytest.mark.parametrize("read", READS)
def test_the_systems_answer_is_used_and_nobody_else_is_asked(mac, read):
    mac.says = {SYS: "box", FRONT: "other"}
    assert read()["name"] == "Search" and mac.asked == [SYS]


@pytest.mark.parametrize("read", READS)
def test_the_front_app_is_asked_when_the_system_cant_say(mac, read):
    mac.says = {FRONT: "box"}
    assert read()["kind"] == "edit"


@pytest.mark.parametrize("read", READS)
def test_a_password_box_is_known_as_one(mac, read):
    mac.says, mac.fields = {FRONT: "pw"}, {"pw": {**FIELD, "AXSubrole": "AXSecureTextField"}}
    assert read()["password"] is True


@pytest.mark.parametrize("read", READS)
def test_the_app_with_the_keyboard_comes_before_the_one_whose_window_is_in_front(mac, read):
    """Measured, 25 Dec: they were not the same app in 14 of 20 reads."""
    mac.app, mac.says = KEYBOARD, {KEYBOARD: "pw", FRONT: "box"}
    mac.fields = {"pw": {**FIELD, "AXSubrole": "AXSecureTextField"}}
    assert read()["password"] is True and FRONT not in mac.asked


@pytest.mark.parametrize("read", READS)
def test_an_app_with_the_keyboard_and_nothing_selected_is_the_answer(mac, read):
    mac.app, mac.says = KEYBOARD, {FRONT: "box"}
    assert read() is None and FRONT not in mac.asked  # the front window's box isn't where the keys go


@pytest.mark.parametrize("read", READS)
def test_the_system_is_asked_once_more_at_the_end(mac, read):
    mac.says = {SYS: [None, "box"]}
    assert read()["name"] == "Search"


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize("front", [0, FRONT])
def test_nothing_anywhere_is_still_nothing(mac, read, front):
    mac.front = front
    assert read() is None


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize("pid", [os.getpid(), os.getppid()])
def test_oculiz_itself_is_never_asked_in_the_systems_place(mac, read, pid):
    mac.front, mac.says = pid, {pid: "ours"}
    assert read() is None and pid not in mac.asked
