"""F228 and F226 (UIX-Z): verify checks each action by what it should do, not only "the screen changed".

    type     the field is read back: it shows the typed text -> done; it still shows its old value -> failed; anything
             else (another value, the field gone, a secure field, whose value is never read) -> can't tell
    key      (a key the model chose, on no control) focus moved, or another page or window -> done; nothing at all
             changed -> failed; something else changed -> can't tell
    scroll   a control moved, or the list of controls changed -> done; positions known and nothing moved -> failed;
             positions unknown -> can't tell
    F226     a plan step's `match` (a title or a name that shows the change) must be on the screen after, and its
             `name` must be the control acted on; otherwise can't tell

"Can't tell" is the loop's one more look, then verify_unknown. Guide's own check (guide_advance.verify) is unchanged:
these checks live in autopilot/verify.py. Offline: FakeDriver."""

from __future__ import annotations

import pytest
from uix_loop_helpers import FakeHost, ScriptDecider, Trace, ref

from backend.companion import guide_advance
from backend.companion.autopilot import errors, loop as L, verify as V
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Control, Lane, Observation

HERE, THERE = "https://a.test/", "https://a.test/next"


def obs(*controls, text="Form", where=HERE, title="A", window="w1"):
    return Observation(lane=Lane.WEB, controls=tuple(controls), data_text=text, title=title, where=where,
                       window_id=window)


def ctl(ref_, role, name, value=None, state=(), box=None, secure=False, path=None):
    return Control(ref=ref_, role=role, name=name, state=frozenset(state), value=value, box=box, secure=secure,
                   fingerprint={"role": role, "name": name, "path": list(path or ["Form", f"{role}:{ref_}"])})


async def check(cmd, before, after, **kw):
    return await V.check(cmd, before, after, ActResult(True), **kw)


# -- type: read the field back ---------------------------------------------------------------------------------------------
NAME0 = ctl(1, "textbox", "Name", value="")


async def test_typing_is_done_when_the_field_reads_back_the_text():
    assert await check(Command(CommandKind.TYPE, ref=1, text="Asha"), obs(NAME0),
                       obs(ctl(1, "textbox", "Name", value="Asha"))) == "done"


async def test_typing_failed_when_the_field_still_shows_its_old_value():
    assert await check(Command(CommandKind.TYPE, ref=1, text="Asha"), obs(NAME0), obs(NAME0)) == "failed"


async def test_a_field_showing_something_else_is_not_done_even_if_the_page_changed():
    """Autocomplete put another value in: F120's rule alone sees "value changed" and says done."""
    after = obs(ctl(1, "textbox", "Name", value="Asha Rao (Delhi)"), ctl(2, "listbox", "Suggestions"))
    assert await check(Command(CommandKind.TYPE, ref=1, text="Asha"), obs(NAME0), after) == "unsure"


async def test_the_field_is_read_back_where_it_is_now_found_by_fingerprint():
    moved = ctl(7, "textbox", "Name", value="Asha")  # a new ref, the same role, name and path ("Form", "textbox:1")
    moved = Control(ref=7, role="textbox", name="Name", value="Asha", fingerprint=dict(NAME0.fingerprint))
    assert await check(Command(CommandKind.TYPE, ref=1, text="Asha"), obs(NAME0), obs(moved)) == "done"


async def test_a_field_that_is_gone_after_typing_cant_be_told():
    assert await check(Command(CommandKind.TYPE, ref=1, text="Asha"), obs(NAME0), obs(text="Thanks")) == "unsure"


async def test_a_secure_fields_value_is_never_read_so_it_cant_be_told():
    pw = ctl(1, "textbox", "Nickname", secure=True)
    assert await check(Command(CommandKind.TYPE, ref=1, text="x"), obs(pw), obs(pw)) == "unsure"


async def test_in_the_loop_a_field_showing_something_else_stops_with_verify_unknown_and_is_not_typed_again():
    d = FakeDriver([Screen("a", [FakeControl("textbox", "Name", value="")], where=HERE)])
    real = d.act

    async def autocomplete(command):
        res = await real(command)
        if command.kind == CommandKind.TYPE:
            d.screens["a"].controls[0].value = command.text + " Rao"
        return res

    d.act = autocomplete
    host = FakeHost()
    ap = L.Autopilot(goal="type Asha in Name on a.test", driver=d, host=host, trace=Trace(), enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f'type @{ref(o, "Name")} "Asha"', 'done "x"']))
    res = await ap.run()
    assert (res.state, res.reason) == (L.FAILED, L.VERIFY_UNKNOWN)
    assert [c[1].kind for c in d.calls if c[0] == "act"] == [CommandKind.TYPE]


# -- key: focus moved ------------------------------------------------------------------------------------------------------
NAME_F = ctl(1, "textbox", "Name", value="", state=("focused",))
EMAIL = ctl(2, "textbox", "Email", value="")


async def test_a_key_is_done_when_focus_moves():
    before = obs(NAME_F, EMAIL)
    after = obs(ctl(1, "textbox", "Name", value=""), ctl(2, "textbox", "Email", value="", state=("focused",)))
    assert await check(Command(CommandKind.KEY, key="Tab"), before, after) == "done"


async def test_a_key_is_done_when_it_leads_to_another_page():
    assert await check(Command(CommandKind.KEY, key="Enter"), obs(NAME_F), obs(text="Results", where=THERE)) == "done"


async def test_a_key_that_changes_nothing_failed():
    assert await check(Command(CommandKind.KEY, key="Tab"), obs(NAME_F, EMAIL), obs(NAME_F, EMAIL)) == "failed"


async def test_a_key_that_changes_something_but_not_focus_cant_be_told():
    """An advert rotating, or a list that filtered itself: not proof the key did what it should."""
    after = obs(NAME_F, EMAIL, text="Form (3 new offers)")
    assert await check(Command(CommandKind.KEY, key="ArrowDown"), obs(NAME_F, EMAIL), after) == "unsure"


async def test_a_key_meant_for_a_control_keeps_f120s_rule():
    """The loop's own Enter on a focused button (F231) names the button: F120's rule judges it, as for a click."""
    btn = ctl(3, "button", "Search", state=("focused",))
    assert await check(Command(CommandKind.KEY, key="Enter"), obs(btn), obs(btn, text="Results", where=THERE),
                       target=btn) == "done"


# -- scroll: position changed ------------------------------------------------------------------------------------------------
ROW = ctl(5, "link", "Result 1", box=(10, 300, 200, 20))


async def test_a_scroll_is_done_when_a_control_moves():
    after = obs(ctl(5, "link", "Result 1", box=(10, 120, 200, 20)))
    assert await check(Command(CommandKind.SCROLL, direction="down"), obs(ROW), after) == "done"


async def test_a_scroll_is_done_when_other_controls_come_into_view():
    after = obs(ROW, ctl(6, "link", "Result 2"))
    assert await check(Command(CommandKind.SCROLL, direction="down"), obs(ROW), after) == "done"


async def test_a_scroll_with_known_positions_that_moved_nothing_failed():
    assert await check(Command(CommandKind.SCROLL, direction="down"), obs(ROW), obs(ROW)) == "failed"


async def test_a_scroll_with_no_positions_cant_be_told():
    row = ctl(5, "link", "Result 1")
    assert await check(Command(CommandKind.SCROLL, direction="down"), obs(row), obs(row)) == "unsure"


async def test_in_the_loop_a_scroll_is_now_checked():
    """Before F228 a scroll was never checked: the loop counted it done whatever happened. UIX-R R9.2: a scroll the
    check can't tell about no longer stops the task (it is read-only): the next round looks again."""
    d = FakeDriver([Screen("a", [FakeControl("link", "Result 1")], where=HERE)])
    tr = Trace()
    ap = L.Autopilot(goal="scroll down on a.test", driver=d, host=FakeHost(), trace=tr, enabled=lambda: True,
                     decider=ScriptDecider(["scroll down", 'done "x"']))
    res = await ap.run()
    assert res.state == L.DONE
    assert CommandKind.SCROLL in L.VERIFY_KINDS


# -- F226: the plan step's match and name ----------------------------------------------------------------------------------------
SAVE = ctl(4, "button", "Save")


async def test_a_match_that_shows_after_is_done():
    cmd = Command(CommandKind.CLICK, ref=4, expect=V.PlanStepChange("page_changed", "Saved", "Save"))
    assert await check(cmd, obs(SAVE), obs(text="Saved. Your changes are kept.", where=THERE)) == "done"


async def test_a_match_that_does_not_show_cant_be_told_even_though_the_page_changed():
    cmd = Command(CommandKind.CLICK, ref=4, expect=V.PlanStepChange("page_changed", "Saved", "Save"))
    assert await check(cmd, obs(SAVE), obs(text="Sign in to continue", where=THERE)) == "unsure"


async def test_a_step_meant_for_another_control_cant_be_told():
    cmd = Command(CommandKind.CLICK, ref=4, expect=V.PlanStepChange("page_changed", "", "Delete"))
    assert await check(cmd, obs(SAVE), obs(text="Done", where=THERE)) == "unsure"


async def test_no_match_and_no_name_is_checked_as_before():
    cmd = Command(CommandKind.CLICK, ref=4, expect=V.PlanStepChange("page_changed"))
    assert await check(cmd, obs(SAVE), obs(text="Done", where=THERE)) == "done"


async def test_the_match_is_compared_ignoring_case_and_spacing():
    cmd = Command(CommandKind.CLICK, ref=4, expect=V.PlanStepChange("page_changed", "order  SAVED", "save"))
    assert await check(cmd, obs(SAVE), obs(text="Your order saved", where=THERE)) == "done"


# -- Guide is untouched ------------------------------------------------------------------------------------------------------------
def test_guide_keeps_its_own_lenient_check():
    """The per-action checks are the executor's: guide_advance.verify has no knowledge of them."""
    import inspect

    src = inspect.getsource(guide_advance)
    for name in ("_typed", "_key_moved", "_scrolled", "_matches"):
        assert name not in src
