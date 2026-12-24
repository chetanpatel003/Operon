"""act() (act.py): every action goes through it with a tier tag, a decide
step ends with at most one action, and "Do it for me" is one round trip:
the backend asks for the click with an "input" event, the overlay reports to
POST /api/companion/input_result, and a click is never repeated
automatically. Offline; the Replay fixture isolates the data dir first."""

from __future__ import annotations

import asyncio
import copy
import re
import threading

import pytest
from fastapi.testclient import TestClient

from backend.companion import act, loop, platform, session
from companion_replay import Replay, controls_in_prompt


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


class Overlay:
    """Stands in for the overlay: answers each "input" event the way the
    test says (ok, failed, something unknown, or never), and counts them.
    A click it reports ok lands: the control under it gets keyboard focus
    (what escalation's check sees, phase 5)."""

    def __init__(self, monkeypatch, answer):
        self.answer, self.asked = answer, []
        real_open = act.INPUTS.open
        real_by_overlay = act._click_by_overlay

        async def by_overlay(turn, action):
            res = await real_by_overlay(turn, action)
            src = getattr(platform.get(), "src", None)
            if res.ok and src is not None and hasattr(src, "snap"):
                from backend.companion.platform.recorded import _smallest_at

                src.snap["focused"] = _smallest_at(src.snap, action.args["x"], action.args["y"])
            return res

        monkeypatch.setattr(act, "_click_by_overlay", by_overlay)

        def open_():
            iid, fut = real_open()
            self.asked.append(iid)
            ans = self.answer(len(self.asked)) if callable(self.answer) else self.answer
            if ans is not None:
                asyncio.get_running_loop().call_later(0.01, act.INPUTS.report, iid, ans)
            return iid, fut

        monkeypatch.setattr(act.INPUTS, "open", open_)


def _email(prompt_text: str) -> dict:
    return next(c for c in controls_in_prompt(prompt_text) if re.search(r"e-?mail", c["name"], re.I))


def _start_walkthrough(replay, snap):
    def first(p):
        c = _email(p)
        return "\n".join(['plan(["Fill in your email", "Press Submit"])', "step(1, 2)",
                          'say("Click the email box.")', f'target(#{c["id"]}, "Email")'])

    r = replay.run(snap, "walk me through filling in this form", first)
    assert session.STATE.guide is not None and session.STATE.guide.target["screen"]
    return r


NEXT = 'step(2, 2)\nsay("Now press Submit.")\nwait_for_user("Press Submit")'


# -- tiers -----------------------------------------------------------------------------
@pytest.mark.parametrize("action,tier", [
    (act.Action("copy", {"text": "x"}), act.REVERSIBLE),
    (act.Action("open_url", {"url": "https://example.com"}), act.REVERSIBLE),
    (act.Action("handoff", {"task": "x"}), act.REVERSIBLE),
    (act.Action("set_value", {"x": 1, "y": 1, "value": "x"}, label="Email"), act.REVERSIBLE),
    (act.Action("click", {"x": 1, "y": 1}, label="Email"), act.REVERSIBLE),
    (act.Action("click", {"x": 1, "y": 1}, label="Send"), act.IRREVERSIBLE),
    (act.Action("click", {"x": 1, "y": 1}, label="Delete account"), act.IRREVERSIBLE),
    (act.Action("click", {"x": 1, "y": 1}, label="Don't Save"), act.IRREVERSIBLE),
])
def test_every_action_has_a_tier(action, tier):
    assert act.tier_of(action) == tier  # the gate itself: tests/test_gate.py


# -- the model's actions ------------------------------------------------------------------
def test_model_actions_go_through_act_with_their_tier(replay, monkeypatch):
    from backend.companion import session as s

    copied = []
    monkeypatch.setattr(s, "_set_clipboard", lambda text: copied.append(text) or True)
    r = replay.run(None, "write a two-line birthday message and copy it", 'say("Here you go.")\ncopy("Happy birthday!")')
    step = next(x for x in r.trace["steps"] if x["cmd"] == "copy")
    assert copied == ["Happy birthday!"] and step["tier"] == "reversible" and step["result"] == "copied"
    assert step["args"] == {"text_chars": 15}  # the trace keeps only the length


def test_a_decide_step_ends_with_at_most_one_action(replay, monkeypatch):
    from backend.companion import session as s

    copied, opened = [], []
    monkeypatch.setattr(s, "_set_clipboard", lambda text: copied.append(text) or True)
    monkeypatch.setattr(s.CompanionHost, "open_url", lambda self, url: opened.append(url))
    r = replay.run(None, "give me the example domain address and copy it", 'say("Done.")\ncopy("https://example.com")\n'
                                                     'open_url("https://example.com")')
    assert copied and not opened
    results = {x["cmd"]: x["result"] for x in r.trace["steps"]}
    assert results["copy"] == "copied" and results["open_url"] == "ignored:one_action"


# -- "Do it for me" -----------------------------------------------------------------------
def test_do_it_for_me_is_one_round_trip_then_the_next_step(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    target = session.STATE.guide.target
    overlay = Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)

    inputs = r.of("input")
    assert len(inputs) == 1 and len(overlay.asked) == 1
    x, y, w, h = _email_on_screen(snap)  # the control find() returned, on the fresh snapshot (C2)
    assert (inputs[0]["action"], inputs[0]["x"], inputs[0]["y"]) == ("click", round(x + w / 2), round(y + h / 2))
    assert target["screen"]  # still drawn from its rectangle, never clicked by it
    # Confirmed: the turn carries on as the user's click would (look again, next step).
    assert replay.captures == 2 and len(r.calls) == 1
    assert "The user just clicked the target" in r.calls[0]["messages"][-1]["content"]
    click = next(x for x in r.trace["steps"] if x["cmd"] == "click")
    assert click["result"] == "ok" and click["tier"] == "reversible"
    assert r.trace["profile"] == "guide" and r.first("step")["n"] == 2


@pytest.mark.parametrize("answer,status,line", [
    (None, "timeout", "I'm not sure that click went through"),        # no report in time
    ("garbage", "unknown", "I'm not sure that click went through"),   # a report we can't read
    ("failed", "failed", "I couldn't do this one. Click here and I'll carry on."),  # every way failed (phase 5 c)
])
def test_an_unconfirmed_click_stops_and_asks_never_repeats(replay, monkeypatch, answer, status, line):
    monkeypatch.setattr(act, "INPUT_TIMEOUT_S", 0.2)
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    step_before = session.STATE.guide.target
    overlay = Overlay(monkeypatch, answer)
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)

    assert len(r.of("input")) == 1 and len(overlay.asked) == 1  # asked once, never again
    assert not r.calls and replay.captures == 1                 # no next step, no new look
    assert r.first("input_unsure") == {"type": "input_unsure", "status": status, "handoff": "guide",
                                       "resume_auto": False}
    assert r.first("line")["text"].startswith(line)
    assert r.trace["outcome"] == "unconfirmed"
    assert next(x for x in r.trace["steps"] if x["cmd"] == "click")["result"] == status
    # The step stays, so the user can press Done or Do it for me themselves.
    assert session.STATE.guide is not None and session.STATE.guide.target is step_before
    assert r.of("end")[-1]["guiding"] is True


def test_esc_during_do_it_for_me_cancels_without_asking(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)

    def stop_instead_of_answering(n):
        asyncio.get_running_loop().call_later(0.02, session.STATE.stop)  # the user pressed Esc
        return None

    overlay = Overlay(monkeypatch, stop_instead_of_answering)
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert len(overlay.asked) == 1 and not r.calls and not r.of("input_unsure") and not r.of("line")
    assert r.trace["outcome"] == "cancelled"
    assert next(x for x in r.trace["steps"] if x["cmd"] == "click")["result"] == "cancelled"


def test_do_it_for_me_with_nothing_to_click_says_so(replay, monkeypatch):
    overlay = Overlay(monkeypatch, "ok")
    r = replay.run(None, None, NEXT, continue_guide=True, do_it=True)
    assert not overlay.asked and not r.calls
    assert r.first("line")["text"] == "There's nothing for me to click on this step. Do it yourself, then press Done."


# -- the report endpoint ---------------------------------------------------------------
def test_input_result_reaches_the_waiting_click_from_another_thread():
    async def wait_for_report():
        iid, fut = act.INPUTS.open()
        threading.Thread(target=act.INPUTS.report, args=(iid, "ok")).start()
        return await asyncio.wait_for(fut, 2)

    assert asyncio.run(wait_for_report()).status == "ok"


def test_input_result_route_ignores_reports_nothing_waits_for(monkeypatch, tmp_path):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    from fastapi import FastAPI

    from backend.companion import routes

    app = FastAPI()
    app.include_router(routes.router)
    r = TestClient(app).post("/api/companion/input_result", json={"id": "nobody", "status": "ok"})
    assert r.status_code == 200 and r.json() == {"ok": False}


@pytest.mark.usefixtures("skills_on")
def test_a_skills_auto_type_goes_through_act(replay, monkeypatch):
    """"Do it for me" on a replayed skill: the click, then the step's typing
    (set_value), both through act() (the typing through the ladder since F45);
    the typed value never reaches the trace."""
    from backend import skills as skills_mod
    from backend.companion import session as s

    skill = {"id": "email", "title": "Fill my email", "steps": [
        {"n": 1, "say": "Type your email", "action": "type", "value": "demo@example.com",
         "target": {"name": "Email", "kind": "edit"}, "window": {"process": "Safari", "title": "Oculiz test form"}},
        {"n": 2, "say": "Press Submit", "action": "click", "value": "",
         "target": {"name": "Submit", "kind": "button"}, "window": {"process": "Safari", "title": "Oculiz test form"}}]}
    monkeypatch.setattr(skills_mod, "find", lambda name: skill)
    typed = []
    monkeypatch.setattr(s.CompanionHost, "perform",
                        lambda self, el, action, value=None: typed.append(value) or True if action == "set_value" else False)
    monkeypatch.setattr(s.CompanionHost, "typed_value", lambda self, box, x, y: typed[-1] if typed else "")
    snap = replay.fixture("browser-form")
    first = replay.run(snap, "do my fill my email skill for me", 'say("never asked")')
    assert first.first("skill")["auto"] is True and session.STATE.guide.target
    Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, 'say("never asked")', continue_guide=True, do_it=True)
    assert typed == ["demo@example.com"]
    steps = {x["cmd"]: x for x in r.trace["steps"]}
    assert steps["click"]["result"] == "ok" and steps["set_value"]["result"] == "ok" and steps["type"]["result"] == "done"
    assert steps["set_value"]["tier"] == "reversible" and steps["set_value"]["args"]["value_chars"] == 16
    assert "demo@example.com" not in str(r.trace)


# -- F23: only a snapped target is clicked --------------------------------------------
def test_do_it_for_me_never_clicks_a_drawn_target(replay, monkeypatch):
    """A target the model drew at coordinates (not snapped to a real control)
    isn't clicked: Oculiz says so and waits for the user's own click."""
    snap = replay.fixture("browser-form")

    def drawn(p):
        return "\n".join(['plan(["Fill in your email", "Press Submit"])', "step(1, 2)",
                          'say("Click the empty area.")', 'target(1200, 780, 30, 20, "Somewhere")'])

    replay.run(snap, "walk me through filling in this form", drawn)
    target = session.STATE.guide.target
    assert target["screen"] and not target.get("snapped")  # drawn, not on a control
    overlay = Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)

    assert not overlay.asked and not r.of("input") and not r.calls  # no click sent, no next step
    assert r.first("line")["text"] == "I can't find that exact button. Please click it yourself and I'll carry on."
    assert r.first("input_unsure") == {"type": "input_unsure", "status": "not_snapped"}
    assert next(x for x in r.trace["steps"] if x["cmd"] == "click")["result"] == "refused:not_snapped"
    assert session.STATE.guide.target is target and r.of("end")[-1]["guiding"] is True  # the step stays


def test_do_it_for_me_still_clicks_a_snapped_target(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    assert session.STATE.guide.target.get("snapped")
    overlay = Overlay(monkeypatch, "ok")
    replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert len(overlay.asked) == 1


# -- C2: "Do it for me" finds the control again by fingerprint ---------------------------
def _email_on_screen(snap) -> list[int]:
    for answers in snap["elements"].values():
        for c in answers[-1]:
            if c.get("kind") == "edit" and re.search(r"e-?mail", c.get("name") or "", re.I):
                return c["rect"]
    pytest.skip("browser-form has no Email field: re-record it")


def _moved(snap, dx, dy, rename=None):
    out = copy.deepcopy(snap)
    for answers in out["elements"].values():
        for ans in answers:
            for c in ans:
                if c.get("kind") == "edit" and re.search(r"e-?mail", c.get("name") or "", re.I):
                    c["rect"] = [c["rect"][0] + dx, c["rect"][1] + dy, c["rect"][2], c["rect"][3]]
                    if rename is not None:
                        c["name"] = rename
    return out


def test_do_it_for_me_clicks_the_control_where_it_is_now(replay, monkeypatch):
    """The page scrolled after the step was shown: the click goes where the
    control is now, found by fingerprint, not where it was."""
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    old = list(session.STATE.guide.target["screen"])
    Overlay(monkeypatch, "ok")
    moved = _moved(snap, 0, -120)
    r = replay.run(moved, None, NEXT, continue_guide=True, do_it=True)
    x, y, w, h = _email_on_screen(moved)
    click = r.first("input")
    assert (click["x"], click["y"]) == (round(x + w / 2), round(y + h / 2))
    assert abs(click["y"] - (old[1] + old[3] / 2)) >= 100  # not the saved rectangle
    find = next(s for s in r.trace["steps"] if s["cmd"] == "find")
    assert find["result"] == "found" and find["args"]["score"] >= 0.6 and find["args"]["threshold"] == 0.6


def test_do_it_for_me_hands_the_step_over_when_find_returns_nothing(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    overlay = Overlay(monkeypatch, "ok")
    gone = copy.deepcopy(snap)
    for answers in gone["elements"].values():
        for ans in answers:
            ans[:] = [c for c in ans if not (c.get("kind") == "edit" and re.search(r"e-?mail", c.get("name") or "", re.I))]
    r = replay.run(gone, None, NEXT, continue_guide=True, do_it=True)
    assert not overlay.asked and not r.of("input") and not r.calls
    assert r.first("input_unsure") == {"type": "input_unsure", "status": "not_found"}
    assert r.first("line")["text"] == loop.NOT_SNAPPED
    steps = {s["cmd"]: s for s in r.trace["steps"]}
    assert steps["find"]["result"] == "not_found" and steps["find"]["args"]["score"] < 0.6
    assert steps["click"]["result"] == "refused:not_found"
    assert session.STATE.guide is not None and r.of("end")[-1]["guiding"] is True


# -- F24: the same step twice after a click -> hand it to the user -------------------
def _same_step(p):
    c = _email(p)
    return "\n".join(["step(1, 2)", 'say("Click the email box.")', f'target(#{c["id"]}, "Email")'])


def test_a_step_repeated_twice_is_handed_to_the_user_no_third_click(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    overlay = Overlay(monkeypatch, "ok")

    once = replay.run(snap, None, _same_step, continue_guide=True, do_it=True)  # click 1 -> step 1 again
    assert once.first("target") and not once.of("wait_user")
    snap.pop("focused", None)  # focus moved away meanwhile, so the second click shows too
    twice = replay.run(snap, None, _same_step, continue_guide=True, do_it=True)  # click 2 -> step 1 again
    assert len(overlay.asked) == 2

    # Handed off instead of guessing again; the walkthrough ends there (F26).
    assert twice.first("wait_user") == {"type": "wait_user", "label": "Fill in your email", "handoff": True}
    assert not twice.of("target") and session.STATE.guide is None
    assert twice.of("line")[-1]["text"] == loop.HANDOFF_LINE
    assert next(x for x in twice.trace["steps"] if x["cmd"] == "step")["result"] == "handed_off"
    assert twice.of("end")[-1]["guiding"] is False

    third = replay.run(snap, None, _same_step, continue_guide=True, do_it=True)  # Do it for me again
    assert len(overlay.asked) == 2 and not third.calls  # no third click, no new guess
    assert third.first("line")["text"] == loop.NOTHING_TO_CLICK


def test_a_step_shown_again_once_is_not_handed_off(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, _same_step, continue_guide=True, do_it=True)
    assert r.first("target") and not r.of("wait_user") and session.STATE.guide.target is not None
