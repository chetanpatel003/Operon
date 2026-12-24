"""Live, 18 Dec 2026 (Outlook, new): what stopped "draft an email" and "summarise my latest email"."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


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

    src = inspect.getsource(dmod.DesktopDriver._act)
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


async def test_plain_navigation_needs_no_risk_call_and_a_repeat_is_scored_once():
    """Speed, 18 Dec ("open gmail, summarise the latest email" was slow): ~0.9 s of risk model per click."""
    from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
    from backend.companion.engine import safety
    from backend.companion.engine.modes import Mode

    asked = []

    class Quick:
        async def ask(self, kind, text, **k):
            asked.append(text)
            return 0.0

    ctls = (Control(ref=1, role="link", name="The latest jobs picked for you"),
            Control(ref=2, role="button", name="Equals"), Control(ref=3, role="link", name="Delete account"))
    obs = Observation(lane=Lane.WEB, controls=ctls, data_text="Inbox", title="Inbox - Gmail",
                      where="https://mail.google.com/mail/u/0/#inbox", window_id="1", ts=0.0)
    s = safety.Safety(quick=Quick())
    goal = "open gmail and summarise the latest email"
    v = await s.assess(Command(CommandKind.CLICK, ref=1), ctls[0], obs, Mode.DRIVE, goal)
    assert v.action == safety.ALLOW and v.rule == "fast:navigate" and not asked
    v = await s.assess(Command(CommandKind.CLICK, ref=3), ctls[2], obs, Mode.DRIVE, goal)
    assert v.action == safety.CONFIRM  # a risky word still asks, link or not
    for _ in range(3):
        v = await s.assess(Command(CommandKind.CLICK, ref=2), ctls[1], obs, Mode.DRIVE, goal)
        assert v.action == safety.ALLOW
    assert len(asked) <= 1  # a button is scored, once for the same target in the same task


def test_endless_speech_nearby_spaces_the_wake_checks_out():
    """Smooth, 18 Dec: a meeting or a video ran speech recognition at every pause."""
    import collections

    from backend.companion import wake

    m = collections.deque(maxlen=wake.BUSY_MISSES)
    assert wake.check_gap(m, 100.0) == wake.QUIET_GAP_S
    m.extend([90.0, 95.0, 99.0])
    assert wake.check_gap(m, 100.0) == wake.BUSY_GAP_S  # three misses within 30 s
    assert wake.check_gap(m, 125.0) == wake.QUIET_GAP_S  # the oldest is long ago: back to normal


def test_the_voice_is_let_go_after_ten_quiet_minutes(monkeypatch):
    """Light, 18 Dec: the natural voice (~170 MB) was held from startup for the whole day."""
    from backend.voice import natural

    monkeypatch.setattr(natural, "_kokoro", object())
    monkeypatch.setattr(natural, "_last_used", 1000.0)
    assert not natural.release_if_idle(1000.0 + natural.IDLE_RELEASE_S - 1)
    assert natural._kokoro is not None
    assert natural.release_if_idle(1000.0 + natural.IDLE_RELEASE_S + 1)
    assert natural._kokoro is None


def test_startup_no_longer_loads_the_voice():
    import inspect

    from backend import main

    assert "voice_natural.warm()" not in inspect.getsource(main._preload_voice_pipeline)


def test_voice_replies_are_off_by_default_and_then_nothing_is_spoken(monkeypatch, tmp_path):
    """The user, 18 Dec: a Companion setting for Oculiz's voice, off by default (lighter; answers show on screen)."""
    from backend import settings as app_settings
    from backend.companion import speech

    assert app_settings._DEFAULTS["companion_voice_replies"] is False
    store = dict(app_settings._DEFAULTS)
    monkeypatch.setattr(app_settings, "load", lambda: store)
    assert speech.provider() == "off" and speech.describe()["replies"] is False
    events = []
    sp = speech.LineSpeaker(lambda kind, lid: events.append((kind, lid)))
    sp.say("a", "The answer.")
    sp.finish()
    assert sp.wait(3) and events == [("start", "a"), ("end", "a")]  # shown at once, with no sound
    store["companion_voice_replies"] = True
    assert speech.provider() != "off"


def test_typing_aimed_at_the_to_button_goes_into_the_to_box():
    """Live, 18 Dec (Outlook, new): the address was typed into the "To" button, which opens Add Recipients."""
    from backend.companion.autopilot.types import Control, Lane, Observation
    from backend.companion.engine.loop import field_for

    to_btn = Control(ref=1, role="button", name="To", box=(300, 200, 30, 24))
    to_box = Control(ref=2, role="combobox", name="", box=(340, 200, 500, 24))
    cc_box = Control(ref=3, role="combobox", name="", box=(340, 240, 500, 24))
    subject_lbl = Control(ref=4, role="text", name="Subject", box=(300, 280, 50, 24))
    subject = Control(ref=5, role="textbox", name="Add a subject", box=(360, 280, 480, 24))
    send = Control(ref=6, role="button", name="Send", box=(300, 150, 60, 30))
    obs = Observation(lane=Lane.DESKTOP, controls=(to_btn, to_box, cc_box, subject_lbl, subject, send),
                      data_text="", title="Untitled - Message", where="olk", window_id="1", ts=0.0)
    assert field_for(to_btn, obs).ref == 2  # the box beside it on its row, not Cc below
    assert field_for(subject_lbl, obs).ref == 5
    assert field_for(to_box, obs) is None  # already a box
    lone = Observation(lane=Lane.DESKTOP, controls=(send,), data_text="", title="x", where="x", window_id="1", ts=0.0)
    assert field_for(send, lone) is None  # nothing to type into: the planner is told


def test_an_answer_card_holds_a_paragraph():
    """Live, 18 Dec: a correct 430-character summary of an email was refused as too long."""
    from backend.companion.autopilot import translator

    assert translator.translate('done "' + "word " * 100 + '"').ok
    assert not translator.translate('done "' + "x" * 1600 + '"').ok
    assert not translator.translate('ask "' + "x" * 450 + '"').ok  # a question stays short


def test_a_long_point_label_is_cut_not_refused():
    """Live, 18 Dec (Gmail): click_at with the email's subject as its label was refused."""
    from backend.companion.autopilot import translator

    r = translator.translate('click_at 250,280 "eFinancialCareers - The latest jobs picked for you!"')
    assert r.ok and len(r.command.text) <= 40


def test_a_request_carrying_on_a_task_goes_back_to_its_window():
    """Live, 18 Dec: "ok, add the Fade transition to it" worked in the Claude app in front, not the deck."""
    from types import SimpleNamespace

    from backend.companion.engine import entry

    ppt = {"hwnd": 11, "pid": 5, "process": "POWERPNT.EXE", "app": "POWERPNT", "title": "Deck.pptx - PowerPoint"}
    claude = {"hwnd": 22, "pid": 6, "process": "claude.exe", "app": "claude", "title": "Claude"}
    task = SimpleNamespace(work_window=None)
    turn = SimpleNamespace(task=task)
    entry.remember_task_window(turn, SimpleNamespace(scope=SimpleNamespace(window=ppt)), acted=1)
    entry.remember_task_window(turn, SimpleNamespace(scope=SimpleNamespace(window=claude)), acted=0)  # only answered
    assert task.work_window["hwnd"] == 11
    wins = SimpleNamespace(front=claude, stack=[claude, ppt])
    assert entry.task_window(turn, wins)["hwnd"] == 11
    assert entry.task_window(turn, SimpleNamespace(front=claude, stack=[claude])) is None  # closed since: none
    assert entry.task_window(SimpleNamespace(task=None), wins) is None
