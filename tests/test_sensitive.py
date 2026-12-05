"""Phase 5, step (e): sign-in, codes, payment, CAPTCHAs and unexpected
dialogs go straight to the user, with no retries; the rules live in
backend/companion/sensitive.py. A label alone never fires. Oculiz never
types into a secure field. Offline."""

from __future__ import annotations

import asyncio
import copy

import pytest

from backend.companion import act, escalate, loop, platform, sensitive, session
from backend.companion.platform import fingerprint
from test_companion_act import NEXT, Overlay, _start_walkthrough, replay  # noqa: F401 (fixture)
from test_escalate_ways import HELP, WIN, World, run


def C(kind, name, x=0, y=0, w=80, h=24, **kw):
    return {"kind": kind, "name": name, "rect": [x, y, w, h], "enabled": True, **kw}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))


# -- the rules ----------------------------------------------------------------------------
def test_system_settings_passwords_sidebar_item_triggers_nothing():
    sidebar = [C("row", n) for n in ("Wi-Fi", "Bluetooth", "Appearance", "Touch ID & Password", "Passwords",
                                      "Users & Groups")]
    assert sensitive.classify(sidebar + [C("radio", "Dark"), C("radio", "Light")]) is None


@pytest.mark.parametrize("controls", [
    [C("link", "Sign in"), C("button", "Subscribe")],                       # a sign-in link, no field for it
    [C("text", "Payment"), C("edit", "Email")],                             # a payment heading, no card field
    [C("text", "Enter the verification code"), C("button", "Continue")],    # a code label, no field
    [C("text", "This site uses CAPTCHA to fight spam")],                    # a word, not a frame
    [C("heading", "Event sign-up"), C("edit", "Email"), C("edit", "Phone")],  # the test form
])
def test_a_label_alone_never_fires(controls):
    assert sensitive.classify(controls) is None


@pytest.mark.parametrize("controls,kind,why", [
    ([C("text", "Sign in to iCloud"), C("edit", "Apple ID"), C("edit", "Password", password=True)],
     "sign_in", "secure_field"),
    ([C("heading", "Sign in"), C("edit", "Email or phone"), C("button", "Next")], "sign_in", "user_field"),
    ([C("text", "Enter the 6-digit code we sent"), C("edit", "Code")], "code", "code_field"),
    ([C("text", "Two-factor authentication"), C("edit", "", password=True)], "code", "secure_field"),
    ([C("heading", "Payment"), C("edit", "Card number"), C("edit", "MM / YY")], "payment", "card_field"),
    ([C("frame", "reCAPTCHA")], "captcha", "frame"),
    ([C("checkbox", "I'm not a robot")], "captcha", "frame"),
    ([C("button", "OK", dialog="alert"), C("text", "The disk is full", dialog="alert")], "dialog", "alert"),
])
def test_each_rule_fires_with_its_field(controls, kind, why):
    assert sensitive.classify(controls) == sensitive.Hit(kind, why)


def test_a_sign_in_sheet_with_a_secure_field_fires_even_though_sheets_can_be_ours():
    sheet = [C("text", "Sign in to continue", dialog="sheet"), C("edit", "Password", password=True, dialog="sheet")]
    ours = sensitive.dialogs_of(sheet)
    assert sensitive.classify(sheet, ours=ours).kind == "sign_in"


def test_a_dialog_is_unexpected_only_when_it_isnt_ours_and_the_step_isnt_in_it():
    sheet = [C("button", "Save", dialog="sheet"), C("button", "Cancel", dialog="sheet")]
    outside = C("button", "Export…")
    assert sensitive.classify(sheet + [outside], outside) == sensitive.Hit("dialog", "not_ours")
    assert sensitive.classify(sheet + [outside], sheet[0]) is None                    # the step is in it
    assert sensitive.classify(sheet + [outside], outside, sensitive.dialogs_of(sheet)) is None  # we opened it


# -- through the ladder: straight to the user, nothing run ---------------------------------
def test_a_sign_in_screen_goes_straight_to_the_user():
    w = World(C("button", "Continue", 300, 400, path=["window"]), works={"press", "click"})
    w.snap["elements"]["1"] = [[w.target, HELP, C("text", "Sign in"), C("edit", "Password", 300, 300, password=True)]]
    out, turn = run(w)
    assert out.result == "sensitive" and out.reason == "sign_in"
    assert not w.p.performed and not w.p.inputs and not out.attempts  # no way ran, nothing retried
    step = next(s for s in turn.tr.rec["steps"] if s["cmd"] == "sensitive")
    assert step["result"] == "sign_in" and step["why"] == "secure_field" and step["args"] == {}


def test_an_alert_after_our_action_goes_to_the_user_not_retried():
    w = World(C("button", "Empty Trash", 300, 400, path=["window"]), works=())

    def alert(kind, element, value):
        w.snap["elements"]["1"] = [[w.target, HELP, C("button", "OK", 500, 500, dialog="alert")]]

    w.p.on_action = alert
    out, turn = run(w)
    assert out.result == "sensitive" and out.reason == "dialog" and [a.way for a in out.attempts] == ["press"]
    assert not w.p.inputs


def test_a_click_on_export_that_opens_a_sheet_is_done_and_its_sheet_is_ours():
    export = C("button", "Export…", 100, 100, path=["window", "toolbar"])
    save = C("button", "Save", 400, 400, dialog="sheet")
    w = World(export, works=())

    def opens_sheet(kind, element, value):
        w.snap["elements"]["1"] = [[export, HELP, save, C("button", "Cancel", 300, 400, dialog="sheet")]]

    w.p.on_action = opens_sheet
    out, _ = run(w)
    assert out.result == "done" and out.reason == "sheet" and ("button", "Save", "sheet") in out.ours

    # The next step, in that sheet, isn't stopped as an unexpected dialog.
    w.target = save
    w.p.on_action = lambda kind, el, v: w.snap["elements"].__setitem__("1", [[export, HELP]])  # the sheet closes
    prev = platform.install(w.p)
    try:
        from test_escalate_ways import Turn

        turn = Turn(session.prepare(None, (50, 50), False))
        out2 = asyncio.run(escalate.run_step(turn, session.HOST, fingerprint.fingerprint(save), "click",
                                             label="Save", ours=out.ours))
    finally:
        platform.install(prev)
    assert out2.result == "done"


def _with(snap, *extra):
    s = copy.deepcopy(snap)
    key = str((s.get("window") or {}).get("hwnd") or next(iter(s["elements"])))
    if key not in s["elements"]:
        key = next(iter(s["elements"]))
    s["elements"][key] = [a + [dict(c) for c in extra] for a in s["elements"][key]]
    return s


@pytest.mark.parametrize("extra,kind", [
    ((C("text", "Sign in to continue", 40, 40), C("edit", "Password", 40, 80, 200, 24, password=True)), "sign_in"),
    ((C("frame", "reCAPTCHA", 40, 40, 300, 80),), "captcha"),
])
def test_do_it_for_me_hands_a_sign_in_or_captcha_screen_straight_to_the_user(replay, monkeypatch, extra, kind):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    overlay = Overlay(monkeypatch, "ok")
    r = replay.run(_with(snap, *extra), None, NEXT, continue_guide=True, do_it=True)
    ev = r.first("input_unsure")
    assert ev["status"] == "sensitive" and ev["handoff"] == "user" and ev["kind"] == kind
    assert r.of("line")[-1]["text"] == sensitive.LINES[kind]
    assert not overlay.asked and not r.of("input")  # nothing clicked, nothing retried
    assert session.STATE.guide.handovers == 1 and r.of("end")[-1]["guiding"] is True


# -- never type into a secure field ---------------------------------------------------------
@pytest.mark.parametrize("name,caught_by", [
    ("Password", "sensitive"),   # its own label makes it a sign-in screen: handed over before anything runs
    ("Secret", "refused"),       # no label for the rules: act() itself refuses the secure field
])
def test_typing_into_a_secure_field_is_refused(name, caught_by):
    pw = C("edit", name, 100, 300, 200, 24, password=True, path=["window", "form"])
    w = World(pw)
    out, turn = run(w, kind="set_value", value="hunter2")
    assert out.result == caught_by
    assert not [p for p in w.p.performed if p["action"] == "set_value"]
    assert not [i for i in w.p.inputs if i["kind"] == "type"]
    assert "hunter2" not in str(turn.tr.rec)
    steps = [s for s in turn.tr.rec["steps"] if s["cmd"] == "set_value"]
    assert all(s["result"] == "refused:secure_field" for s in steps) and (steps or caught_by == "sensitive")


def test_act_refuses_a_secure_field_found_at_the_point_even_without_the_flag(monkeypatch):
    """The control the caller passed doesn't say it's secure (a skill's saved
    target): the field at the point does, so nothing is typed."""
    pw = C("edit", "Password", 100, 300, 200, 24, password=True)
    w = World(pw)
    prev = platform.install(w.p)
    try:
        from test_escalate_ways import Turn

        turn = Turn(session.prepare(None, (50, 50), False))
        res = asyncio.run(act.act(turn, session.HOST, act.Action(
            "set_value", {"x": 200, "y": 312, "value": "hunter2"}, label="Password",
            control={"kind": "edit", "name": "Password"}, user_asked=True), profile="guide"))
    finally:
        platform.install(prev)
    assert res.status == "refused" and res.detail["reason"] == "secure_field" and not w.p.performed


def test_the_keyboard_way_never_types_into_a_focused_secure_field():
    pw = C("edit", "Password", 100, 300, 200, 24, password=True, path=["window", "form"])
    w = World(pw, supports=("focus",))
    w.focus_lands_on = pw
    w.snap["focused"] = None

    async def go():
        from test_escalate_ways import Turn

        turn = Turn(session.prepare(None, (50, 50), False))
        # Call the way directly, past act's own refusal, to test this guard on its own.
        return await act._by_way(turn, session.HOST, act.Action("set_value", {"x": 200, "y": 312, "value": "x"},
                                                                control=dict(pw, password=False), way="keyboard"))

    prev = platform.install(w.p)
    try:
        w.p.on_action = lambda kind, el, v: w.snap.__setitem__("focused", dict(pw))
        res = asyncio.run(go())
    finally:
        platform.install(prev)
    assert res.status == "not_attempted" and not [i for i in w.p.inputs if i["kind"] == "type"]


def test_the_os_layers_refuse_secure_fields_too():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "backend" / "companion"
    ax = (root / "ax.py").read_text(encoding="utf-8")
    uia = (root / "uia.py").read_text(encoding="utf-8")
    body = ax[ax.index("def _set_value_at"):ax.index("def _set_value_at") + 600]
    assert "AXSecureTextField" in body
    assert "CurrentIsPassword" in uia[uia.index("def _set_value_at"):uia.index("def _set_value_at") + 400]
