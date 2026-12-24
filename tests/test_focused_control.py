"""Bug 17 (24 Dec 2026): no real look ever marked the control that has the keyboard. Everything that asks for it (the
box typing lands in, the button Enter presses, `type hello` into the focused field) worked in tests, whose fakes set
the state "focused", and found nothing on a real screen. These go through the real readers, ax.py and uia.py, on made-up
trees, and on through the driver's own mapping (desktop/controls.py)."""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest

from backend.companion import ax, commits, escalate, prompt, uia
from backend.companion.autopilot.desktop import controls as ctl
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine import asked_send, instant, loop
from tests.chrome_tree import node

RECT = [0, 36, 1000, 800]


def marked(items) -> list[str]:
    """The controls the engine would see as focused, through the driver's mapping."""
    return [c["name"] for c in items if "focused" in ctl.to_control(c, 1).state]


# -- macOS ---------------------------------------------------------------------------------------------------------
@pytest.fixture
def mac(monkeypatch):
    twins = [node("AXTextField", "Name", (20, 100, 200, 24)), node("AXTextField", "Name", (20, 100, 200, 24))]
    label = node("AXStaticText", "Hello", (20, 200, 200, 24))
    web = node("AXWebArea", "Page", RECT, [node("AXButton", "Pay now", (20, 300, 80, 24)), *twins, label])
    win = node("AXWindow", "Shop", RECT, [web], subrole="AXStandardWindow")
    app = N(attrs={"AXWindows": [win]}, asked=[], web=web, win=win, twins=twins, label=label, pay=web["children"][0])

    def attr(el, name):
        app.asked.append(name)
        return app.attrs.get(name) if el is app else el.get(name)

    monkeypatch.setattr(ax, "_app", lambda pid: app)
    monkeypatch.setattr(ax, "_attr", attr)
    monkeypatch.setattr(ax, "_read", lambda el: dict(el) if isinstance(el, dict) else None)
    monkeypatch.setattr(ax, "_equal", lambda p, q: p is q)
    monkeypatch.setattr(ax, "_run", lambda fn, timeout: fn())
    return app


def mac_look(web_root=False, popup=False):
    return ax.elements(7, RECT, win={"hwnd": 7, "pid": 70, "rect": RECT, "popup": popup, "web_root": web_root})


@pytest.mark.parametrize("web_root", [False, True], ids=["window", "browser page"])
def test_mac_marks_the_one_control_with_the_keyboard_and_reads_it_once(mac, web_root):
    mac.attrs["AXFocusedUIElement"] = mac.pay
    assert marked(mac_look(web_root)) == ["Pay now"]
    assert mac.asked.count("AXFocusedUIElement") == 1


def test_mac_tells_twins_apart_by_the_element_itself(mac):
    mac.attrs["AXFocusedUIElement"] = mac.twins[1]  # the same name in the same place as the other
    got = mac_look()
    assert len(got) == 3 and marked(got) == ["Name"]


@pytest.mark.parametrize("where", ["label", "web", "win", None])
def test_mac_marks_nothing_when_focus_is_outside_the_list_or_unreadable(mac, where):
    mac.attrs["AXFocusedUIElement"] = getattr(mac, where) if where else None
    got = mac_look()
    assert len(got) == 3 and marked(got) == []


def test_mac_an_open_menu_reads_no_focus(mac):
    mac.attrs["AXChildren"] = [node("AXMenu", "", RECT, [node("AXMenuItem", "Copy", (20, 300, 80, 24))])]
    assert [c["name"] for c in mac_look(popup=True)] == ["Copy"] and "AXFocusedUIElement" not in mac.asked


# -- Windows -------------------------------------------------------------------------------------------------------
class El:
    """One UI Automation element, its properties already cached."""

    def __init__(self, rid, ct, name="", rect=(0, 0, 0, 0), kids=(), **props):
        x, y, w, h = rect
        self.kids, self.rid = list(kids), rid
        self.CachedControlType, self.CachedName, self.CachedIsOffscreen, self.CachedIsEnabled = ct, name, False, True
        self.CachedBoundingRectangle = N(left=x, top=y, right=x + w, bottom=y + h)
        self.props = {uia._P_RUNTIME_ID: rid, **props}

    def GetCachedPropertyValue(self, pid):  # noqa: N802
        return self.props.get(pid)

    def FindAllBuildCache(self, _scope, _cond, _cache):  # noqa: N802
        return N(Length=len(self.kids), GetElement=lambda i: self.kids[i])


@pytest.fixture
def win(monkeypatch):
    kids = [El((1, 2), 50000, "Pay now", (20, 300, 80, 24)), El((1, 3), 50004, "Name", (20, 100, 200, 24)),
            El((1, 4), 50004, "Name", (20, 100, 200, 24)), El((), 50000, "No id", (20, 400, 80, 24))]
    w = N(root=El((1, 1), 50032, "Shop", RECT, kids), focus=None, reads=0, error=None)

    def focused(_cache):
        w.reads += 1
        if w.error:
            raise w.error
        return w.focus

    api = N(ElementFromHandle=lambda h: w.root, ControlViewWalker=None, ControlViewCondition=None,
            CreateCacheRequest=lambda: N(AddProperty=lambda pid: None), GetFocusedElementBuildCache=focused)
    monkeypatch.setattr(uia, "_uia", lambda: api)

    def run(fn, timeout):
        try:
            return fn()
        except Exception:
            return None  # as the real one: a failure is logged, never raised
    monkeypatch.setattr(uia, "_run", run)
    return w


def win_look():
    return uia._listed(7, tuple(RECT), 0.9, False)


def test_windows_marks_the_one_control_with_the_keyboard_and_reads_it_once(win):
    win.focus = El((1, 2), 50000)  # another object for the same control: only its id says so
    assert marked(win_look()) == ["Pay now"] and win.reads == 1


def test_windows_tells_twins_apart_by_the_id(win):
    win.focus = El((1, 4), 50004)
    got = win_look()
    assert len(got) == 4 and marked(got) == ["Name"]


@pytest.mark.parametrize("rid", [(9, 9), ()], ids=["not in the list", "no id"])
def test_windows_marks_nothing_when_focus_is_outside_the_list(win, rid):
    win.focus = El(rid, 50030)
    assert len(win_look()) == 4 and marked(win_look()) == []


def test_windows_a_focus_that_cant_be_read_costs_the_mark_never_the_list(win):
    assert len(win_look()) == 4 and marked(win_look()) == []
    win.error = OSError("the app is busy")
    assert len(win_look()) == 4 and marked(win_look()) == []


# -- the mark isn't a state of the control: taking focus is no result of a click --------------------------------------
def test_a_button_that_only_took_focus_is_not_a_step_that_worked():
    b = {"kind": "button", "name": "Save", "rect": [0, 0, 80, 20], "enabled": True, "path": ["n:0"]}
    before, after = escalate.Look(controls=[b]), escalate.Look(controls=[dict(b, focused=True)])
    fp = ctl.to_control(b, 1).fingerprint
    assert escalate.judge(before, after, fp, "press").result == escalate.FAILED
    assert prompt.control_line(dict(b, focused=True)) == prompt.control_line(b)  # Guide's prompt is as it was


# -- callers that see a focused control on a real screen for the first time --------------------------------------------
def _obs(*controls):
    return Observation(lane=Lane.DESKTOP, controls=tuple(controls), where="Shop", title="Shop")


def _box(name, value=None, role="textbox"):
    return Control(1, role, name, frozenset({"focused"}), value, (0, 0, 200, 20))


def test_live_mode_doesnt_pay_for_a_look_because_the_cursor_moved():
    a = _obs(_box("Email"), Control(2, "textbox", "City"))
    b = _obs(Control(1, "textbox", "Email", box=(0, 0, 200, 20)), Control(2, "textbox", "City", frozenset({"focused"})))
    assert loop.Engine._signature(a) == loop.Engine._signature(b)


def test_type_adds_to_a_field_that_already_holds_words():
    typed = instant.match("type hello")
    assert instant.bind(typed, _obs(_box("Notes", ""))) == [Command(CommandKind.TYPE, ref=1, text="hello")]
    assert instant.bind(typed, _obs(_box("Notes", "Dear Sam"))) == [Command(CommandKind.TYPE, text="hello")]


@pytest.mark.parametrize("name,goal,held", [
    ("Type a message", "send hi to sam on whatsapp", "hi"), ("", "send hi to sam on whatsapp", "hi"),
    ("Search", "find spider man on youtube", ""), ("Search", "send hi to sam on whatsapp", ""),
    ("Customer name", "open the shop", "")])
def test_only_a_box_that_sends_can_still_hold_an_unsent_message(name, goal, held):
    from backend.companion.engine.safety import Safety

    e = N(_obs=_obs(_box(name, "hi")), safety=Safety(None), request=goal)
    assert loop.Engine._box_text(e) == held


def test_a_send_card_never_shows_a_cut_message_as_the_whole_one():
    enter = Command(CommandKind.KEY, key="Enter")
    whole, cut = "see you at six", "see you at six by the old clock tower"[:32]
    assert asked_send.reading(enter, None, _obs(_box("Type a message", whole)), None).text == whole
    assert asked_send.reading(enter, None, _obs(_box("Type a message", cut)), None) is None  # the typed words are used


@pytest.mark.parametrize("field,kind", [("Email address", commits.SUBMIT), ("Subject", commits.SUBMIT),
                                        ("Address and search bar", ""), ("Search", ""), ("", commits.SUBMIT)])
def test_enter_in_a_forms_own_field_still_asks_in_a_task_that_submits(field, kind):
    assert commits.of_key("Enter", field, build("fill in this form and submit it")) == kind


def test_a_subject_or_a_to_field_in_a_task_that_sends_is_no_send():
    for field in ("Subject", "To", "Address"):
        assert commits.of_key("Enter", field, build("send hi to sam by email")) == ""


@pytest.mark.parametrize("name", ["Type a message to Sam", "", "Sam"])
def test_a_link_in_a_message_box_still_asks_before_enter_sends_it(name):
    """The box is known now, and what it holds: a link alone was taken for an address bar's, whatever the box."""
    from backend.companion.engine.safety import Safety

    o, goal = _obs(_box(name, "https://www.amazon.in/dp/1")), "send the link to sam on whatsapp"
    enter = Command(CommandKind.KEY, key="Enter")
    assert Safety(None).commit_of(enter, None, o, goal) == commits.SEND
    e = N(_obs=o, safety=Safety(None), request=goal)
    assert loop.Engine._box_text(e) == "https://www.amazon.in/dp/1"
    bar = _obs(_box("Address and search bar", "www.amazon.in/dp/1"))
    assert Safety(None).commit_of(enter, None, bar, goal) == ""
