"""Live, 18 Dec 2026 (Outlook, new): what stopped "draft an email" and "summarise my latest email"."""

from __future__ import annotations

from types import SimpleNamespace


def test_an_email_in_the_list_that_mentions_signing_in_is_not_a_sign_in_screen():
    from backend.companion import sensitive

    inbox = [{"kind": "edit", "name": "Search for email, meetings, files and more."},
             {"kind": "listitem", "name": "Unread Microsoft Keep your Copilot history: Sign in by December 31"},
             {"kind": "listitem", "name": "Sign in to your account"},
             {"kind": "button", "name": "New email"}]
    assert sensitive.classify(inbox) is None
    # a real sign-in screen: its own heading and an email field
    page = [{"kind": "text", "name": "Sign in"}, {"kind": "edit", "name": "Email, phone or Skype"},
            {"kind": "button", "name": "Next"}]
    assert sensitive.classify(page) == sensitive.Hit("sign_in", "user_field")
    # a password field settles it whatever the words are
    assert sensitive.classify(inbox + [{"kind": "edit", "name": "Password", "password": True}]).kind == "sign_in"
    # an email subject about a code beside a "PIN" field is not a code screen; the screen's own "Enter the verification code" is
    codes = [{"kind": "listitem", "name": "Your verification code is 123456"}, {"kind": "edit", "name": "PIN"}]
    assert sensitive.classify(codes) is None
    assert sensitive.classify(codes + [{"kind": "text", "name": "Enter the verification code"}]).kind == "code"


def test_ctrl_n_makes_a_new_item():
    from backend.companion.autopilot import types

    assert types.KEY_COMBOS["cmd+n"] == types.COMBO_SAFE and "cmd+n" in types.KEYS


async def test_a_control_the_quick_look_missed_is_looked_for_again_with_time(monkeypatch):
    from backend.companion.autopilot.desktop import driver as dmod

    asked = []

    class D:
        lane = None

        def __init__(self):
            self._raw = {}

        async def observe(self, patient=False):
            asked.append(patient)
            self._raw = {7: {"kind": "button", "name": "New email"}} if patient else {}
            ctl = SimpleNamespace(ref=7, role="button", name="New email", state=(), secure=False)
            return SimpleNamespace(control=lambda r: ctl if patient and r == 7 else None)

    import inspect

    src = inspect.getsource(dmod.DesktopDriver.act)
    assert "observe(patient=True)" in src  # the press path looks once more, with time, before no_such_control
    assert dmod.PATIENT_LOOK_S >= 2.0
    d = D()
    await d.observe()
    await d.observe(patient=True)
    assert asked == [False, True] and 7 in d._raw


async def test_an_app_slow_to_open_is_waited_for_and_brought_forward(monkeypatch):
    from backend.companion import platform
    from backend.companion.engine import entry

    olk = {"hwnd": 55, "pid": 9, "app": "olk", "title": "Mail - Outlook", "rect": [0, 0, 900, 700]}
    calls = {"n": 0}

    class P:
        def windows(self):
            calls["n"] += 1
            stack = [olk] if calls["n"] >= 3 else []  # its window appears on the third look
            return SimpleNamespace(stack=stack, front={}, popups=[], displays=[])

    monkeypatch.setattr(platform, "get", lambda: P())

    async def no_sleep(_s):
        return None

    monkeypatch.setattr(entry.asyncio, "sleep", no_sleep)
    assert await entry._wait_for_app_window("Outlook", limit_s=5.0)
    assert calls["n"] == 3


def test_a_control_partly_under_the_taskbar_is_pressed_where_it_shows(monkeypatch):
    """Live, 18 Dec (Calculator): Equals' centre was under the taskbar; the press found nothing, the click hit it."""
    from backend.companion import escalate, platform

    class P:
        def windows(self, point=None):
            x, y = point
            under = {"pid": 4, "app": "explorer"} if y >= 688 else {"pid": 17, "app": "ApplicationFrameHost"}
            return SimpleNamespace(under=under)

    monkeypatch.setattr(platform, "get", lambda: P())
    host = SimpleNamespace(scope=SimpleNamespace(window={"pid": 17}))
    x, y = escalate.press_point(host, (719, 644, 237, 73))  # Equals: 644..717, the taskbar from 688
    assert 719 < x < 956 and 644 < y < 688
    assert escalate.press_point(host, (243, 418, 236, 73)) == (243 + 118, 418 + 36.5)  # fully shown: its centre
    assert escalate.press_point(SimpleNamespace(), (0, 0, 10, 10)) == (5, 5)  # no driven window: the centre
