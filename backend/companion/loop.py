"""The shared agent loop: observe -> decide -> act -> check
(docs/companion-architecture.md, section 1).

    observe  capture the screen, only if the profile looks at it
    decide   one model call; its answer streams as script commands.
             Drawing and speech (say, ring, target, plan, step, ...) are
             output: they stream to the overlay as they arrive. A decide
             step ends with at most one action.
    act      that one action, through act() (phase 1, step f)
    check    finish (speak, keep the turn in history, log it), or repeat

`run_loop` runs one request for one profile. The host (session.CompanionHost)
does everything that touches the OS or the companion's state, so a profile
never calls OS code.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import act as act_mod
from . import brain, context, context_windows, escalate, intent, profiles, prompt, script, snapshot, speech, tasks
from .platform import fingerprint
from .platform.shared import iou
from .profiles import Profile

HISTORY_TURNS = 6
MAX_MARKS = 4


@dataclass
class Turn:
    """One request's shared state: what the user asked, where things stand,
    and the turn's channels (events, trace, timings)."""
    turn_id: str
    mode: str
    voice: bool
    emit: Callable[[dict], None]
    on_voice: Callable[[str, str], None]
    mark_time: Callable[[str], None]
    timings: dict
    tr: Any                      # trace.Trace
    tinfo: dict
    meter: dict
    cancel: Any                  # threading.Event
    snap_rec: Any = None         # snapshot.Recorder | None
    reply_parts: list = field(default_factory=list)
    # The request.
    text: str | None = None
    continue_guide: bool = False
    clicked: dict | None = None
    present: bool = False
    prep: Any = None             # session.Prepared
    user_text: str = ""
    # A taught skill being replayed (Guide).
    skill_start: dict | None = None
    sg: Any = None               # session.Guide for the skill
    skill_script: str | None = None
    skill_ctx: str = ""
    find_path: str = ""              # phase 6 (b): a Guide step found without a model (fingerprint or name)
    away_note: str = ""              # phase 6 (d): "carry on from here" in another app, for the model
    skill_step: dict | None = None   # the replayed skill's next step
    fast_hit: dict | None = None     # its control, found without a screenshot
    see: bool = True                 # this request needs the screen (the router's capture decision)
    skill_auto: bool = False         # "Do it for me" on a replayed skill
    do_it: bool = False              # "Do it for me": click the current step's target first
    files_folder: str = ""           # phase 7: the folder a Files task works in
    files_folder_named: bool = False  # the user's own words named that folder: allowed once, no card
    files_refused: bool = False  # a folder card was refused or timed out: the engine ends the task
    files_journal: list | None = None  # phase 7: what this Files task changed (its undo, step e)
    files_texts: dict = field(default_factory=dict)  # phase 7: file text read this task (name -> text)
    files_now: str | None = None     # phase 8: Query/Look's need_files("what"): the turn goes on in Files
    files_selection: list = field(default_factory=list)  # phase 8: Finder/Explorer's selection ("open this file")
    files_open_doc: str = ""  # the document in the Excel or Word window the user is looking at
    front: Any = None  # Part B: the front app read this turn (platform/front.py; memory only, never traced)
    code_lines: int = 0
    done: list = field(default_factory=list)  # follow-ups PR 1: what act() ran this turn (convlog.Done), memory only
    done_more: int = 0                        # actions past convlog.DONE_MAX
    lists_before: int = 0                     # the task's lists when this turn began (the log keeps the new ones)
    intent: Any = None       # Part C: the intent call's Result (intent_call.py), when it ran
    intent_shot: Any = None  # Part C: the screenshot taken for the intent call, reused by the lane
    front_read: bool = False       # Part C: the front app was read for the intent call (Part B reuses it)
    intent_capture: str = "none"   # Part C: why the intent call got a screenshot (or none)
    resolver_unsure: bool = False
    answer_lane: bool = False
    followup_open: bool = False    # follow-ups PR 2: the intent call decides this turn's task (continue/new/back)
    backup_decision: Any = None    # the word rules' decision, used only if the intent call fails
    interrupted: Any = None        # (task id, title) of an Autopilot run this turn interrupted
    just_ended: Any = None         # F269: the task that just ended, offered to the intent call
    asked_lane: str = ""           # guard (b): the acting lane this turn's own words asked for (added to its task)
    handover_from: Any = None      # follow-ups PR 2: the task a new task set aside (for its handover line)  # Part D: this turn runs intent mode's Answer lane (profiles.ANSWER)  # Part C: the resolver couldn't tell; the intent call's new_task hint decides  # lines said by code this turn (_say), numbered apart from the model's
    files_note: str = ""  # Part A (F262): a code-written note for the Files model (Autopilot is off), never user text
    files_rules: Any = None          # phase 8: the rules fast path's answer (terminal/rules.Rules; no model call)
    files_automation: str = ""       # F97: the automation the last request was about
    files_earlier: list = field(default_factory=list)  # T11: what the last Files request opened or changed ("it")
    files_offered: list = field(default_factory=list)  # step 10c: the other rows of its picker ("the other one")
    resolved: Any = None             # F105: the task resolver's Decision (resolve.py)
    task_new: bool = False           # F105: this turn started its task (a Stop or an error cancels only a new one)
    said_lines: list = field(default_factory=list)  # every line shown this turn (the task's turn record)
    own_words: bool = True           # typed, or heard clearly; not a suggestion pill the model wrote (scope widening)
    pill: str = ""                   # the suggestion pill's text this request holds, clicked now or brought back
    heard: str = ""                  # F117: the words as typed or heard, before any rewriting
    trashed: list = field(default_factory=list)  # bug 144: names of what this turn trashed, not yet told
    caption_more: str = ""           # bug 144: what the next code line's caption adds to its spoken words
    pointed: list | None = None      # bug 139: the rows those words point at, worked out once (session._settled)
    start_plan: bool = False         # F107: this turn starts the plan just shown, at step 1
    files_script: str = ""           # phase 7.2: the model's script as written (the plan card's "Show script")
    files_dialect: str = ""          # phase 7.2: bash or powershell; empty: the platform's
    grants_off: bool = False         # phase 7.2 (h): this request affects more files than a grant covers
    files_granted_run: bool = False  # phase 7.2 (h): "Always allow" covered the batch: no card, a toast
    files_plan: Any = None           # phase 7 (d): the plan the user confirmed (files_loop.Plan)
    files_cancelled: bool = False    # phase 7 (d): the plan card's Cancel (or no answer)
    # Filled in as the loop runs.
    tool: str = ""
    model: str = ""
    shot: Any = None             # capture.Shot | None
    controls: list = field(default_factory=list)
    speaker: Any = None
    spoken: list = field(default_factory=list)
    title: str = ""
    guiding_after: bool = False
    look_now: bool = False
    handed_off: bool = False  # F24: this answer handed the step to the user; the rest of it is dropped
    task: Any = None          # tasks.TaskRecord this turn belongs to (phase 3), or None
    profile: str = ""         # the profile (or shortcut) acting this turn: act() allows only its tools (F16)
    one_action: bool = False  # F16: "copy that address": Guide looks and acts once, no walkthrough
    routed_guide: bool = False  # the router chose Guide by its words ("reply to Priya", F16)
    instant: Any = None       # F120: guide_advance.Instant when this click takes the instant path
    verify: Any = None        # F120: the Instant whose step is checked, in check(), after its ring was drawn
    retry_line: str = ""      # F120: what to say when the same step comes back (guide_advance.TRY_AGAIN)
    look_again: bool = False  # F120 step e: the instant path found nothing; if the model is next, say so once
    say_first: str = ""        # F120 step e: the one line the model's speaker says before its own lines


@dataclass
class Observation:
    shot: Any = None
    controls: list = field(default_factory=list)


# -- the loop ------------------------------------------------------------------
async def run_loop(profile: Profile, turn: Turn, host) -> None:
    """One request, start to finish, for one profile."""
    if profile.name == "files":
        from .terminal import engine

        await engine.run(profile, turn, host)  # phase 8: the terminal (rounds of command lines; no screen)
        return
    if profile.name == "guide":
        from . import guide_advance

        turn.instant = guide_advance.plan_instant(turn, host.state.guide)  # F120
        if turn.continue_guide and not turn.do_it and "guide_click" not in turn.tr.rec:
            turn.tr.start_click_timing(turn.clicked)
    while True:
        obs = await observe(profile, turn, host)
        if obs is None:
            return  # observing failed; the user was told
        if profile.name == "guide" and turn.clicked and turn.clicked.get("away"):
            if await away(turn, host, obs):
                return  # went back, closed, or they were already back
        if profile.name == "guide":
            await skill_step_script(turn, host, obs)
            await guide_step_script(turn, host, obs)
            if turn.instant is not None:
                if turn.skill_script is not None:
                    turn.tr.click_timing(path="instant")
                    turn.verify = turn.instant
                    g_ = host.state.guide
                    turn.instant.check, g_.step_check = g_.step_check, None  # detached: the next step's start() leaves it
                elif turn.instant.cached:
                    turn.instant = None
                    turn.look_again = True
                    continue  # the remembered screen didn't give the next step: take the full path (a fresh look)
                elif turn.instant.waited == "cap" and not turn.instant.retried and turn.instant.structured:
                    # No change seen yet and the look found nothing: give a slow screen the rest of the wait, once.
                    # Only for a plan that named its controls (object form); a plain-sentence plan goes to the model
                    # after today's 0.45 s, so it is never slower than before.
                    from . import guide_advance as _ga

                    turn.instant.retried = True
                    turn.instant.cap = max(0.0, _ga.CAP_LONG_S - turn.instant.cap)
                    continue
                else:
                    turn.instant = None  # looked afresh already: the model decides, as before
                    turn.look_again = True
            if turn.look_again and turn.skill_script is None and not turn.cancel.is_set():
                # F120 step e: the model is the last resort, and it is slower: say so in one line, once.
                from . import guide_advance as _ga2

                turn.look_again = False
                turn.say_first = _ga2.LOOK_AGAIN  # spoken first by the model's own speaker, so it never waits for it
        if not await decide(profile, turn, host, obs):
            return
        # act: the decide step's one action runs through act() (step f).
        if await check(profile, turn, host):
            return


async def observe(profile: Profile, turn: Turn, host) -> Observation | None:
    """What the loop sees before deciding. Query never captures; Look and
    Guide capture the display and read its controls (a replayed skill first
    tries the taught app's controls alone, with no screenshot). None when the
    capture failed (the user was told)."""
    prep, st, emit, tinfo = turn.prep, host.state, turn.emit, turn.tinfo
    shot, controls = None, []
    if profile.looks_at_screen and turn.see:
        if turn.instant is not None and turn.instant.same_window and st.guide is not None and st.guide.look is not None:
            # F120: a click that leaves the screen as it is: the next ring comes from the controls kept when this
            # step was drawn, with no settle, screenshot or new look. (Nothing about the screen is re-read here.)
            look = st.guide.look
            turn.instant.cached = True
            turn.mark_time("controls")
            emit({"type": "shot", **look.shot.meta(), "window": host.focus_window(prep)})
            tinfo["saw"] = False
            return Observation(shot=look.shot, controls=[dict(c) for c in look.controls])
        if turn.continue_guide:
            if turn.instant is None:
                await asyncio.sleep(host.SETTLE_AFTER_CLICK_S)
            else:
                from . import guide_advance

                turn.instant.waited = await guide_advance.wait_for_change(st.guide, turn.instant.cap)  # F120
                turn.tr.step("wait", {}, turn.instant.waited)  # event, cap or none
        emit({"type": "status", "state": "looking"})
        if turn.skill_step is not None:
            # Fast path: just the taught app's windows, no screenshot.
            fast = await asyncio.to_thread(host.skill_fast, prep, turn.skill_step)
            if fast is not None:
                shot, controls, turn.fast_hit = fast
                turn.mark_time("controls")
                emit({"type": "shot", **shot.meta(), "window": host.focus_window(prep)})
        if shot is None and turn.continue_guide and st.guide is not None and getattr(st.guide, "app", ""):
            # F18: the walkthrough follows its app's window to whichever display it opened on.
            where = await asyncio.to_thread(host.follow_guided, prep, st.guide)
            if where == "space":
                turn.tr.step("follow", {}, "other_space")
                turn.guiding_after = True
                await _say(turn, host, OTHER_SPACE)
                return None
            if where is not None:
                turn.tr.step("follow", {"display": where.index}, "moved")
                prep.monitor = where
                prep.under = None
        if shot is None:
            if turn.continue_guide or prep.under is None:
                try:
                    prep.under = await asyncio.to_thread(host.window_under, prep)
                except Exception:
                    prep.under = None
            raw_task = (asyncio.create_task(asyncio.to_thread(host.raw_controls, prep, _controls_query(turn, st),
                                                              turn.snap_rec))
                        if not turn.present else None)
            # Part C: the intent call's screenshot, when it took one, is this turn's (never two captures)
            shot = turn.intent_shot if turn.intent_shot is not None else await asyncio.to_thread(host.capture,
                                                                                                 prep.monitor)
            turn.mark_time("captured")
            if shot is not None:
                st.last_look_at = time.time()
            raw = await raw_task if raw_task is not None else []
            if shot is None:
                tinfo["outcome"] = "error"
                tinfo["error"] = "capture failed"
                emit({"type": "error", "message": "I couldn't see your screen just now. Try again in a moment."})
                return None
            controls = host.controls_for(prep, shot, raw)
            turn.mark_time("controls")
            emit({"type": "shot", **shot.meta(), "window": host.focus_window(prep)})
            if turn.present:
                lib_id = await asyncio.to_thread(host.keep_present_shot, shot, turn.user_text)
                if lib_id:
                    emit({"type": "screen", "lib_id": lib_id})
    prep.shot = None  # never keep a screenshot longer than the turn that needed it
    tinfo["saw"] = shot is not None
    return Observation(shot=shot, controls=controls)


def _controls_query(turn: Turn, st) -> str:
    """What the controls are prioritised by: the question, or where a
    walkthrough or a replayed skill is."""
    if turn.skill_start is not None:
        return " ".join(x["target"].get("name", "") for x in turn.skill_start["steps"][:2])
    if turn.continue_guide and st.guide is not None and st.guide.skill:
        sk_steps = st.guide.skill["steps"]
        return " ".join(x["target"].get("name", "") for x in sk_steps[st.guide.skill_i:st.guide.skill_i + 2])
    if turn.continue_guide and st.guide is not None:
        g = st.guide
        near = g.plan[max(0, g.current - 1):g.current + 1] if g.plan else []
        return " ".join([g.task, *near, *(g.steps[-1:] if g.steps else [])])
    return turn.user_text


# -- decide ----------------------------------------------------------------------
# -- Guide: "Do it for me" -----------------------------------------------------------
UNSURE_CLICK = ("I'm not sure that click went through. Have a look: press Done if it worked, "
                "or Do it for me to try again.")
FAILED_CLICK = "That click didn't go through. Click it yourself, then press Done."
# Phase 5 (c): every way failed, so the step goes to the user, ringed.
HANDOFF_STEP = "I couldn't do this one. Click here and I'll carry on."
NOTHING_TO_CLICK = "There's nothing for me to click on this step. Do it yourself, then press Done."
NOT_SNAPPED = "I can't find that exact button. Please click it yourself and I'll carry on."
OTHER_SPACE = "It opened on another desktop. Switch to it, then press Done and I'll carry on."
# F24: the same step came back twice in a row after a click: stop guessing.
STEP_REPEATS_HANDOFF = 2
HANDOFF_LINE = ("I keep landing on the same step, so I'll stop guessing. Please do this one yourself; "
                "the walkthrough ends here.")


def _target_control(args: dict, ctl: dict | None, controls: list[dict]) -> dict | None:
    """The control a target is on: the numbered control it names, else the
    listed control its snapped box matches. None for a box the model drew
    that matches no listed control."""
    if ctl is None and args.get("snapped") and all(k in args for k in ("x", "y", "w", "h")):
        box = (args["x"], args["y"], args["w"], args["h"])
        best = max(controls, key=lambda c: iou(box, tuple(c["rect"])), default=None)
        if best is not None and iou(box, tuple(best["rect"])) >= 0.8:
            ctl = best
    return ctl


def _repeats_a_finished_step(g, clicked: dict | None, ctl: dict | None) -> bool:
    """The plan's last step was clicked and the model points at that same control again: the task is done, and
    ringing it once more sends the user round in a circle (unless the plan really names it twice)."""
    if g is None or g.skill or not g.plan or g.current < len(g.plan) or not (clicked or {}).get("on_target"):
        return False
    was = g.target_fp or {}
    name = str((ctl or {}).get("name") or "").strip().lower()
    if not name or name != str(was.get("name") or "").strip().lower():
        return False
    return sum(name in str(step).lower() for step in g.plan) < 2


def _target_fingerprint(args: dict, ctl: dict | None, controls: list[dict]) -> dict | None:
    """The fingerprint of the control a target is on (C2)."""
    ctl = _target_control(args, ctl, controls)
    return fingerprint.fingerprint(ctl) if ctl is not None else None


async def do_it_for_me(turn: Turn, host) -> bool:
    """The act step of the walkthrough's last decide: find the step's target
    again on a fresh snapshot, by fingerprint (C2), and click the box find()
    returns, through act(). True when the click is confirmed and the turn
    carries on as the user's click would; otherwise the turn stops and asks
    the user. A click is never repeated here, and never aimed at a saved
    rectangle. Only a target snapped to a real control is clicked (F23); when
    find() returns nothing the step goes to the user the same way."""
    st, tr = host.state, turn.tr
    tr.set_path("do_it")
    g = st.guide
    if g is not None:
        from . import guide_check

        guide_check.stop(g)
        g.step_check = None  # escalation checks this step itself (phase 5)
    target = g.target if g is not None else None
    if not target or not target.get("screen"):
        await _say(turn, host, NOTHING_TO_CLICK)
        turn.guiding_after = g is not None
        return False
    label = str(target.get("label") or "")
    tier = act_mod.tier_of(act_mod.Action("click", {}, label=label))
    if not target.get("snapped") or not g.target_fp:
        tr.step("click", {}, "refused:not_snapped", tier=tier)
        handed_over(g, "not_snapped", turn, host, source="model")  # F23: the user does this one
        turn.emit({"type": "input_unsure", "status": "not_snapped"})  # the overlay keeps the step for the user
        turn.guiding_after = True
        await _say(turn, host, NOT_SNAPPED)
        await maybe_offer_guide(turn, host)
        return False
    # Phase 5: each way finds the control again on a fresh snapshot (C2: every
    # find records its score), goes through the gate (an irreversible control
    # still asks first: row 3, F19), runs, and is checked (escalate.py).
    out = await escalate.run_step(turn, host, g.target_fp, "click", label=label, user_asked=True, profile="guide",
                                  ours=g.ours_dialogs)
    g.ours_dialogs = out.ours  # what this action opened: the next step's dialog is ours, not unexpected
    if out.result == "sensitive":
        # (e) sign-in, codes, payment, CAPTCHA, an unexpected dialog: straight to the user.
        from . import sensitive

        handed_over(g, out.reason, turn, host, kind="sensitive")
        turn.tinfo["outcome"] = "unconfirmed"
        turn.emit({"type": "input_unsure", "status": "sensitive", "handoff": "user", "kind": out.reason,
                   "resume_auto": bool(g.skill and g.skill_auto)})
        turn.guiding_after = True
        await _say(turn, host, sensitive.LINES.get(out.reason, sensitive.LINES["dialog"]))
        await maybe_offer_guide(turn, host)
        return False
    if out.result == "not_found":
        tr.step("click", {}, "refused:not_found", tier=tier)
        handed_over(g, "not_found", turn, host, source="model")
        turn.emit({"type": "input_unsure", "status": "not_found"})
        turn.guiding_after = True
        await _say(turn, host, NOT_SNAPPED)
        await maybe_offer_guide(turn, host)
        return False
    if out.result in ("declined", "refused"):
        turn.guiding_after = True  # Cancel or no answer: the step stays for the user's own click
        return False
    if out.result == "done":
        clicked: dict = {"on_target": True}
        if all(k in target for k in ("x", "y", "w", "h")):
            clicked.update(x=target["x"] + target["w"] / 2, y=target["y"] + target["h"] / 2)
        turn.clicked = clicked
        tr.set_path("guide_continue")
        return True
    if out.result == "cancelled":
        return False  # Esc: the user ended it; say nothing
    if out.result == "unsure" and out.reason == "target_gone":
        return await stuck(turn, host, "target_gone")  # (d) nothing left to ring: the hand-off can't work
    turn.tinfo["outcome"] = "unconfirmed"
    # (c) Hand the step to Guide: the step stays ringed on screen; the user's
    # click is checked the usual way and the task carries on at the next step
    # (a skill's auto-run too: the overlay pauses it for this step only).
    handed_over(g, out.reason, turn, host)
    turn.emit({"type": "input_unsure", "status": out.status, "handoff": "guide",
               "resume_auto": bool(g.skill and g.skill_auto)})
    turn.guiding_after = True  # keep the step on screen with Done and Do it for me
    await _say(turn, host, HANDOFF_STEP if out.status == "failed" else UNSURE_CLICK)
    await maybe_offer_guide(turn, host)
    return False


# -- (d) the stuck card --------------------------------------------------------------
# Why a step is stuck, in words written here (never screen text).
STUCK_REASONS = {
    "target_gone": "I can't find that control any more",
    "off_target": "that click didn't land on it",
    "no_change": "nothing happened when I tried",
    "irreversible": "I won't try that one twice",
    "other_change": "something else changed on screen",
    "unreadable": "I can't read the screen there",
    "alert": "a message popped up",
}
STUCK_CHOICES = [{"answer": "did_it", "label": "I did it"}, {"answer": "skip", "label": "Skip"},
                 {"answer": "stop", "label": "Stop"}]
STOPPED_TASK = "Okay, I've stopped that task."


def handoff_failed(clicked: dict | None) -> bool:
    """After a handover, the user's click landed off the ringed control."""
    return bool(clicked) and not clicked.get("on_target") and not clicked.get("scrolled")


def _step_label(g) -> str:
    if g is None:
        return "this step"
    if g.skill:
        steps = g.skill.get("steps") or []
        return str(steps[g.skill_i]["say"]) if g.skill_i < len(steps) else "this step"
    plan = g.plan
    return str(plan[g.current - 1]) if 0 < g.current <= len(plan) else "this step"


async def ask_stuck(turn: Turn, host, reason: str) -> str:
    """The stuck card: "I'm stuck on <step>: <reason>" with I did it, Skip and
    Stop, over the confirm mechanism (card id, Enter/Esc, voice). The answer,
    "timeout" (act.CONFIRM_TIMEOUT_S) or "stopped"."""
    g = host.state.guide
    cid, fut = act_mod.CONFIRMS.open(act_mod.STUCK_ANSWERS)
    s = turn.tr.step("stuck", {}, f"asked:{reason}")
    answer = "timeout"
    try:
        turn.emit({"type": "confirm", "id": cid, "kind": "stuck",
                   "summary": f"I'm stuck on {_step_label(g)[:120]}: {STUCK_REASONS.get(reason, 'I could not do it')}",
                   "choices": STUCK_CHOICES, "timeout_s": act_mod.CONFIRM_TIMEOUT_S})
        answer = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
    s["answer"] = answer
    turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    return answer


async def stuck(turn: Turn, host, reason: str) -> bool:
    """Ask, then act on the answer. True: the step counts as done or skipped,
    and the turn carries on to the next step; False: the turn ends here.
    I did it: check once, then resume. Skip: the step is marked skipped.
    Stop: the task ends as cancelled. Esc or no answer: the step stays with
    the user, nothing skipped or stopped."""
    st = host.state
    g = st.guide
    handed_over(g, reason, kind="")  # counted here, recorded with its answer below
    answer = await ask_stuck(turn, host, reason)
    escalate.record(turn, host, "stuck", reason, "screen", answer=answer)
    tr = turn.tr
    if answer == "did_it" and g is not None:
        look = await asyncio.to_thread(host.look, turn.prep)
        hit = fingerprint.find(g.target_fp, look.controls) if g.target_fp and look.ok else None
        tr.step("check", {}, "target_there" if hit else "target_gone")  # checked once; the user's word stands
        g.handed_step = None
        turn.clicked = {"on_target": True}
        tr.set_path("guide_continue")
        return True
    if answer == "skip" and g is not None:
        n = g.skill_i + 1 if g.skill else g.current
        if 0 < n <= len(g.rec.steps):
            g.rec.set_status(n, "skipped", by=g.rec.lead)
        if g.skill:
            g.skill_i += 1
            g.skill_on_step, g.skill_misses = False, 0
        g.target, g.target_fp, g.handed_step = None, None, None
        turn.clicked = None  # "the user did the manual step": on to the next one
        tr.set_path("guide_continue")
        return True
    if answer == "stop":
        st.end_guide("cancelled", "stopped")
        turn.emit({"type": "guide_end"})
        turn.emit({"type": "notice", "message": STOPPED_TASK})
        turn.guiding_after = False
        return False
    if answer != "stopped":
        turn.tinfo["outcome"] = "unconfirmed"
        turn.guiding_after = True  # Esc or no answer: the step stays with the user
        await maybe_offer_guide(turn, host)
    return False


# -- (f) the Guide-mode offer ---------------------------------------------------------
OFFER_AFTER = 2  # handovers in one task
OFFER_GUIDE = "Want me to just guide you through the rest?"
OFFER_CHOICES = [{"answer": "yes", "label": "Yes"}, {"answer": "no", "label": "No"}]
GUIDE_ONLY_LINE = "Okay, I'll point and you click from here."


async def maybe_offer_guide(turn: Turn, host) -> None:
    """After OFFER_AFTER handovers in one task, offer once to guide through
    the rest. Yes: the rest are walkthrough steps (no "Do it for me", no
    auto-run). No, Esc, no answer: carry on as before; never asked again."""
    g = host.state.guide
    if g is None or g.guide_only or g.offered_guide_only or g.handovers < OFFER_AFTER or turn.cancel.is_set():
        return
    g.offered_guide_only = True
    cid, fut = act_mod.CONFIRMS.open(act_mod.OFFER_ANSWERS)
    s = turn.tr.step("offer_guide", {"handovers": g.handovers}, "asked")
    answer = "timeout"
    try:
        turn.emit({"type": "confirm", "id": cid, "kind": "offer", "summary": OFFER_GUIDE, "choices": OFFER_CHOICES,
                   "timeout_s": act_mod.CONFIRM_TIMEOUT_S})
        answer = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
    s["answer"] = answer
    turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    escalate.record(turn, host, "offer", "handovers", "model", answer=answer, n=g.handovers)
    if answer == "yes" and host.state.guide is g:
        g.guide_only = True
        g.skill_auto = False
        turn.emit({"type": "guide_only"})
        turn.emit({"type": "notice", "message": GUIDE_ONLY_LINE})


def handed_over(g, reason: str = "", turn: Turn | None = None, host=None, kind: str = "handoff",
                source: str = "screen") -> None:
    """One step handed to the user in this task (phase 5: counted for the
    Guide-mode offer), and recorded (g) unless the caller records it itself."""
    if g is None:
        return
    g.handovers = getattr(g, "handovers", 0) + 1
    g.handed_step = g.skill_i if g.skill else g.current
    if turn is not None and kind:
        escalate.record(turn, host, kind, reason, source, n=g.handed_step + 1 if g.skill else g.handed_step)


async def _say(turn: Turn, host, msg: str, wait_s: float = 30) -> None:
    """One spoken line, outside a model's answer. turn.caption_more is shown after it and not spoken (bug 144)."""
    more, turn.caption_more = getattr(turn, "caption_more", ""), ""
    sp = speech.LineSpeaker(turn.on_voice)
    host.state.speaker = turn.speaker = sp
    # Part A: a code line can come before a model's answer in the same turn (the "Autopilot is off" line, then Files),
    # whose lines number from 1: code lines take their own sequence so no two lines share an id in the overlay.
    turn.code_lines += 1
    lid = f"{turn.turn_id}-c{turn.code_lines}"
    turn.emit({"type": "line", "id": lid, "text": f"{msg} {more}".strip()})
    turn.tr.step("say", {"text": msg}, "spoken")
    sp.say(lid, msg)
    sp.finish()
    await asyncio.to_thread(sp.wait, wait_s)


# -- Guide: a replayed skill ---------------------------------------------------------
async def advance_skill(turn: Turn, host):
    """Where a replayed skill stands now that the user (or "Do it for me") has
    done the last step: the Guide state for it, and the step to point at next
    (None when the skill is finished or none is running)."""
    from .. import skills as skills_mod

    st, clicked, sg = host.state, turn.clicked, None
    if turn.skill_start is not None:
        sk = turn.skill_start
        sg = host.Guide(task=sk["title"], plan=[x["say"] for x in sk["steps"]][:40], current=1,
                        skill=sk, skill_auto=turn.skill_auto, skill_started=time.time())
        turn.emit({"type": "skill", "id": sk["id"], "title": sk["title"], "auto": turn.skill_auto,
                   "steps": len(sk["steps"])})
    elif turn.continue_guide and st.guide is not None and st.guide.skill and not turn.present:
        sg = st.guide
        cur = sg.skill["steps"][sg.skill_i] if sg.skill_i < len(sg.skill["steps"]) else None
        did = (clicked is None or bool(clicked.get("on_target"))) and not (clicked and clicked.get("scrolled"))
        if did and cur is not None and not sg.skill_on_step and sg.target:
            # The AI pointed somewhere: was it the step's own control after all?
            sg.skill_on_step = skills_mod.names_match(sg.target.get("label", ""), cur["target"].get("name", ""))
        if did and cur is not None and sg.skill_on_step:
            if sg.skill_auto and cur["action"] == "type" and sg.target and sg.target.get("screen"):
                # F45: typing goes through the same ladder as a click (escalate.run_step):
                # set_value, then click and type, then focus and type; each checked, the
                # gate before each, never into a secure field. The value never reaches the trace.
                fp = sg.target_fp or fingerprint.fingerprint(cur["target"])
                out = await escalate.run_step(turn, host, fp, "set_value", label=cur["target"].get("name", ""),
                                              value=cur.get("value", ""), user_asked=True, source="screen",
                                              profile="guide", ours=sg.ours_dialogs)
                sg.ours_dialogs = out.ours
                turn.tr.step("type", {}, out.result)  # the outcome only: no value, no text
            sg.skill_i += 1
            sg.skill_misses = 0
    step = sg.skill["steps"][sg.skill_i] if sg is not None and sg.skill_i < len(sg.skill["steps"]) else None
    turn.sg = sg
    return sg, step


async def skill_step_script(turn: Turn, host, obs: Observation) -> None:
    """Point at the replayed skill's step from the screen's real controls, so
    no model and no wait; the AI only steps in when the control isn't there
    (a menu to open first, another window in front), and as a last resort the
    user does that one step. Sets turn.skill_script or turn.skill_ctx."""
    from .. import skills as skills_mod

    sg = turn.sg
    if sg is None:
        return
    sk, controls = sg.skill, obs.controls
    steps_ = sk["steps"]
    script_, ctx = None, ""
    if sg.skill_i >= len(steps_):
        script_ = skills_mod.done_script(sk)
        await asyncio.to_thread(host.record_skill_run, sk["id"], sg.skill_auto, True, time.time() - sg.skill_started)
    else:
        c = turn.fast_hit or (skills_mod.match_control(steps_[sg.skill_i], controls) if controls else None)
        if c is not None:
            script_ = skills_mod.step_script(sk, sg.skill_i, c, first=turn.skill_start is not None)
            sg.skill_on_step = True
        elif sg.skill_misses >= 3:
            # Still can't find it: the user does this one by hand, then presses Done.
            st_ = steps_[sg.skill_i]
            name = st_["target"].get("name") or "this step"
            script_ = (f"step({sg.skill_i + 1}, {len(steps_)})\n"
                       f"say({_json_str(st_['say'] + '. I can’t spot ' + name + ' right now, so do this one yourself and press Done.')})\n"
                       f"wait_for_user({_json_str(st_['say'][:40])})\n")
            sg.skill_on_step = True
        else:
            sg.skill_misses += 1
            sg.skill_on_step = False
            ctx = skills_mod.fallback_context(sk, sg.skill_i)
    sg.current = min(sg.skill_i + 1, len(steps_))
    turn.skill_script, turn.skill_ctx = script_, ctx


async def guide_step_script(turn: Turn, host, obs: Observation) -> None:
    """Phase 6 (b, c): check the step the user just did (F24), then find the
    next step (or the same one again) on the fresh look without a model call
    when it can. Sets turn.skill_script and turn.find_path."""
    from . import guide_check, guide_find

    st = host.state
    if (turn.skill_script is not None or turn.sg is not None or not turn.continue_guide or turn.present
            or st.guide is None or obs.shot is None or turn.do_it):
        return
    g = st.guide
    v = (await asyncio.to_thread(guide_check.verdict, g, host, turn.prep, turn.clicked)
         if turn.instant is None else None)  # F120: the instant path checks in the background (step d)
    if v is not None:
        turn.tr.click_timing(verify_ms=v.ms)  # F120
        s = turn.tr.step("check", {"ms": v.ms}, v.result)
        s["reason"] = v.reason
        if turn.clicked and not turn.clicked.get("on_target") and v.result == escalate.DONE:
            # Phase 6 (d): a click elsewhere, but the step was done another way: move on.
            s["another_way"] = True
            turn.clicked = {"on_target": True, "another_way": True}
        if v.result == escalate.FAILED:
            hit = guide_find.same_step(g.target_fp, obs.controls)
            if hit is not None:
                c, score = hit
                n = max(1, g.current)
                say = (f"{turn.retry_line or guide_check.NOT_TAKEN} "
                       f"{guide_find._step_text(g, n) or 'Click ' + guide_find._label(c) + '.'}")
                turn.skill_script = guide_find.step_script(n, len(g.plan or []) or n, say, c)
                turn.find_path = "fingerprint"
                turn.tr.step("find", {"score": score, "threshold": fingerprint.THRESHOLD}, "found", control=c)
                return
    hit = guide_find.local_step(g, turn.clicked, obs.controls)
    if hit is None:
        return
    script_, path, c, score = hit
    turn.skill_script, turn.find_path = script_, path
    turn.tr.step("find", {"score": score, "threshold": fingerprint.THRESHOLD}, "found", control=c)


# -- phase 6 (d): the user went somewhere else ---------------------------------------------
AWAY_CHOICES = [{"answer": "carry_on", "label": "Carry on from here"}, {"answer": "go_back", "label": "Go back"}]
GO_BACK_LINE = "Switch back to {app}. Your step is waiting there."
AWAY_NOTE = ("The user switched to {app} in the middle of this walkthrough and chose to carry on from here: "
             "guide them toward the same goal from what's on this screen.")


def _app_of(w: dict) -> str:
    from .. import apps as apps_mod

    return apps_mod.canonical(str(w.get("process") or w.get("app") or "")) if w else ""


def _app_label(app: str) -> str:
    from .. import apps as apps_mod

    return apps_mod.name(app) or app or "the app"


async def away(turn: Turn, host, obs: Observation) -> bool:
    """The overlay saw the user in another window for 3 s. Check that the
    front app really changed, then ask: Carry on from here / Go back.
    Carry on: the model guides from this screen (False: go on to decide).
    Go back, closed, no answer, or they were already back: the same step is
    shown again (the new turn cleared it from the overlay), found by
    fingerprint with no model call; True when there's nothing to show.
    Oculiz never switches apps itself."""
    from .. import apps as apps_mod
    from . import guide_find

    st, tr = host.state, turn.tr
    g = st.guide
    turn.guiding_after = g is not None
    if g is None:
        return True
    front = await asyncio.to_thread(host.front_window)
    guided = apps_mod.canonical(g.app) if g.app else ""
    now = _app_of(front)
    answer = "not_away"
    if guided and now and now != guided:
        cid, fut = act_mod.CONFIRMS.open(act_mod.AWAY_ANSWERS)
        s = tr.step("away", {}, "asked")
        answer = "timeout"
        try:
            turn.emit({"type": "confirm", "id": cid, "kind": "away",
                       "summary": f"You're in {_app_label(now)[:60]} now. Carry on from here, or go back to "
                                  f"{_app_label(guided)[:60]}?",
                       "choices": AWAY_CHOICES, "timeout_s": act_mod.CONFIRM_TIMEOUT_S})
            answer = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
        finally:
            act_mod.CONFIRMS.close(cid)
        s["answer"] = answer
        turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    else:
        tr.step("away", {}, "not_away")  # they came back, or it can't be told
    if answer == "carry_on":
        guide_check_stop(g)
        g.app = str(front.get("process") or front.get("app") or "")
        g.target, g.target_fp = None, None
        turn.clicked = None
        turn.away_note = AWAY_NOTE.format(app=_app_label(now))
        return False
    if answer == "stopped":
        return True
    # The step again, as it was (no step() line: this isn't a repeat for F24).
    n = max(1, g.current)
    text = guide_find._step_text(g, n)
    back = GO_BACK_LINE.format(app=_app_label(guided)) if answer == "go_back" else ""
    hit = guide_find.same_step(g.target_fp, obs.controls) if g.target_fp else None
    if hit is not None:
        c, score = hit
        say = " ".join(x for x in (back.split(".")[0] + "." if back else "", text) if x) or f"Click {guide_find._label(c)}."
        turn.skill_script = f"say({_json_str(say)})\ntarget(#{c['id']}, {_json_str(guide_find._label(c))})\n"
        turn.find_path = "fingerprint"
        tr.step("find", {"score": score, "threshold": fingerprint.THRESHOLD}, "found", control=c)
        turn.clicked = {"away": True}
        return False
    if back:
        await _say(turn, host, back)
    turn.tinfo["outcome"] = "away"
    return True


def guide_check_stop(g) -> None:
    from . import guide_check

    guide_check.stop(g)
    g.step_check = None


def _json_str(text: str) -> str:
    import json

    return json.dumps(text, ensure_ascii=False)


async def decide(profile: Profile, turn: Turn, host, obs: Observation) -> bool:
    """Pick the model, build the prompt, stream the answer and handle each
    command as it arrives. False when the turn ended early (no model)."""
    st = host.state
    emit, tr, tinfo = turn.emit, turn.tr, turn.tinfo
    turn.shot, turn.controls = obs.shot, obs.controls
    shot, controls, user_text, mode = turn.shot, turn.controls, turn.user_text, turn.mode
    continue_guide, present, sg = turn.continue_guide, turn.present, turn.sg

    if turn.skill_script is not None:
        tool, model = ("local" if turn.find_path else "skill"), ""
    else:
        try:
            work = bool(getattr(turn, "work", False))
            tool, model = await (brain.for_work if work else brain.resolve)(st.choice.get(mode, "auto"))
            if shot is not None and tool in brain.LOCAL_ONLY:
                tool, model = await brain.resolve_screen(st.choice.get(mode, "auto"))  # never Ollama with a screenshot
        except brain.NoScreenModel as e:
            tinfo["outcome"], tinfo["error"] = "error", "no screen model"
            emit({"type": "error", "no_model": True, "message": str(e)})
            return False
        except brain.NoModel:
            tinfo["outcome"] = "error"
            tinfo["error"] = "no model"
            emit({"type": "error", "no_model": True, "message": brain.no_model_message()})
            return False
    if tool == "oculiz_ai":
        from .. import ai_models

        guiding = continue_guide or st.guide is not None or (turn.routed_guide or intent.wants_guide(user_text))
        if not ai_models.is_model(model):
            # Auto: a strong screen reader for guidance, a quick one for questions, text models otherwise.
            await asyncio.to_thread(ai_models.refresh_status)
            # With a screenshot, Gemini when the server has it; otherwise let
            # the server choose ("oculiz-ai"): its free OpenRouter vision
            # models come first. Pinning Cloudflare's Llama 4 Scout made
            # every screen question wait 10 s and then time out.
            from .. import model_config  # PR E2: which picker keys a screen turn asks the worker for

            gem = ai_models.first_available(*model_config.get("screen_guide_picks" if guiding
                                                               else "screen_question_picks"))
            model = ((gem if ai_models.available(gem) else "oculiz-ai")
                     if shot is not None else ai_models.auto_pick(user_text)[0])
            if getattr(turn, "work", False):
                # `make`: Oculiz AI's strongest model writes the finished thing (never the quick one meant for chores)
                strong = ai_models.first_available(*model_config.get("work_picks"))
                if ai_models.available(strong):
                    model = strong
            if ai_models.server_auto():
                model = "oculiz-ai"
        elif shot is not None and not ai_models.MODELS[model]["vision"]:
            picked = model
            model = ai_models.for_image(model)
            emit({"type": "notice", "message": f"{ai_models.label(picked)} can't see screens, so {ai_models.label(model)} looked for you."})
    turn.tool, turn.model = tool, model
    if tool not in ("skill", "local"):
        emit({"type": "status", "state": "thinking", "model": model})
        emit({"type": "model", "choice": st.choice.get(mode, "auto"), "tool": tool, "model": model,
              "label": brain.label(tool, model)})

    # A question in the middle of a walkthrough ("suggest a developer
    # name", "what does this field mean") is an aside: answer it and
    # keep the walkthrough on the same step, instead of dropping it.
    aside = (not continue_guide and sg is None and not present and st.guide is not None
             and not st.guide.skill and bool(user_text))
    guide = st.guide if (continue_guide or aside) else None
    if not continue_guide and not aside:
        st.guide = None
    if sg is not None:
        st.guide = guide = sg
    if present:
        guide = None
    # Which of today's branches this is (the trace's path/profile).
    tr.set_path("present" if present else "skill" if sg is not None else "guide_continue" if continue_guide
                else "guide" if turn.start_plan else "guide_aside" if aside
                else ("intent:answer" if turn.intent is not None and turn.intent.outcome == "label" else "answer")
                if turn.answer_lane  # Part D: intent mode's Answer replaces Look and Query
                else "query" if shot is None
                else "screen_action" if turn.one_action
                else "guide" if (turn.routed_guide or intent.wants_guide(user_text)) else "look")
    tr.set_model(tool, model)
    if tr.rec["path"] in ("guide", "guide_continue"):
        tr.rec["find_path"] = turn.find_path or "model"
    if tr.rec["path"] == "guide_continue" and "guide_click" not in tr.rec:
        tr.start_click_timing(turn.clicked)  # F120

    # The prompt, through the one context builder (K1): five sections,
    # each within the profile's cap, the total under its ceiling.
    prof = profiles.GUIDE_ONE_ACTION if tr.rec["path"] == "screen_action" else profiles.PROFILES[_profile_name(tr)]
    turn.profile = prof.name
    if present:
        prof = prof.with_instructions(prompt.SYSTEM_PRESENT)
    elif prof.name == "answer" and shot is None:
        # Part D: Answer without a screenshot: the blind prompt, no marks; it may ask for a look (need_screen)
        from dataclasses import replace as _replace

        prof = _replace(prof.with_instructions(prompt.SYSTEM_BLIND), tools=profiles.ANSWER_BLIND_TOOLS)
    hints = []
    if (shot is not None and not present and not continue_guide and st.guide is None
            and turn.skill_script is None and (turn.routed_guide or intent.wants_guide(user_text))):
        hints.append(prompt.GUIDE_HINT)
    if tool == "oculiz_ai" and st.choice.get(mode, "auto") == "auto":
        hints.append(prompt.ROUTE_HINT)
    if turn.away_note:
        hints.append(turn.away_note)
    entries: list[tuple[str, str]] = []
    if turn.skill_ctx:
        entries.append(("skill", turn.skill_ctx))
    try:
        from .. import memory

        if user_text and not continue_guide and turn.skill_start is None:
            memory.learn_from(user_text)
        mem = memory.prompt_block(limit=12)
    except Exception:
        mem = ""
    ask = user_text if user_text else "(continue)"
    turn.tinfo["ask"] = ask
    # The task's slice: the goal, its step, and only the entries this profile needs (phase 3).
    sl = tasks.slice(turn.task, prof.needs) if turn.task is not None else None
    if sl is not None:
        entries += [(e.source, e.text) for e in sl.entries if e.text != user_text]  # not the words just said
    task_ctx = context.Task(
        goal=sl.goal if sl is not None else (guide.task if guide else ask), step=sl.step if sl is not None else "",
        guide=prompt.guide_lines(
            {"task": guide.task, "steps": guide.steps, "plan": guide.plan, "current": guide.current} if guide else None,
            turn.clicked if guide else None, user_text if aside else "") if shot is not None else [],
        facts=prompt.facts_lines(screen_shared=shot is not None), hints=hints, entries=entries)
    # F105/F106: the task's packet: its state, its lists, its own turns (older ones summarised), other tasks as
    # titles only, remembered facts as their own section. Turns from other tasks never reach the prompt.
    from . import packet as packet_mod
    from . import terminal as terminal_mod

    from . import refs as refs_mod

    pk = packet_mod.build(turn.task, st.tasks, profile.name, home=terminal_mod.home(), memory=mem)
    pk.resolved = refs_mod.lines(user_text, turn.task, lambda p: packet_mod._display(p, terminal_mod.home()))
    task_ctx.state, task_ctx.lists, task_ctx.older = pk.state_text(), pk.lists_text(), pk.older_text()
    task_ctx.others, task_ctx.memory = pk.others_text(), pk.memory_text()
    task_ctx.screen = pk.screen_text()  # Part B: the task's screen note (empty until the intent call writes one)
    task_ctx.working, task_ctx.done = pk.working_text(), pk.done_text()  # follow-ups PR 1 (memory only)
    task_ctx.earlier = pk.earlier_text()  # PR 2: a new task's handover
    if turn.task is not None:
        past = [m for x in pk.turns for m in ({"role": "user", "content": x["user"]},
                                               {"role": "assistant", "content": x["assistant"]})]
    else:
        past = [m for m in st.history[-HISTORY_TURNS * 2:] if m.get("task") is None]  # Present: its own turns
    screen_ctx = None
    prep = turn.prep
    if shot is not None:
        cur_shot = shot.to_shot(*prep.cursor) if prep.cursor and shot.monitor.contains(*prep.cursor) else None
        screen_ctx = context.Screen(shot_w=shot.w, shot_h=shot.h, monitor_count=host.monitor_count(),
                                    cursor=cur_shot, controls=controls, query=user_text,
                                    image_tokens=context_windows.image_cost(tool, model, shot.w, shot.h))
    built = context.build(prof, task=task_ctx, ask=ask, turns=past,
                          screen=screen_ctx, data=[prompt.window_line(prep.under or prep.window)])
    tr.context(built.trace())

    turn.speaker = speaker = speech.LineSpeaker(turn.on_voice)
    st.speaker = speaker
    if turn.say_first:  # F120 step e: queued ahead of the model's lines on the same speaker, so nothing overlaps or waits
        line, turn.say_first = turn.say_first, ""
        turn.emit({"type": "line", "id": f"{turn.turn_id}-0", "text": line})
        tr.step("say", {"text": line}, "spoken")
        speaker.say(f"{turn.turn_id}-0", line)
    parser = script.ScriptParser(shot.w, shot.h, controls) if shot is not None else script.ScriptParser(1, 1)
    if shot is not None:
        from . import ocr

        ocr.for_shot(shot)  # read the screen's text while the model is answering, so a lookup costs no wait
    out = Output(turn, host, guide, parser, prof if prof is profiles.GUIDE_ONE_ACTION else profile)
    await _stream(turn, host, built.system, built.messages, parser, out)
    turn.tinfo["parser"], turn.tinfo["out"] = parser, out
    return True


def _kind(tr) -> str:
    """The worker's route for this call (x-oculiz-kind): Answer (Part D) takes Look's."""
    name = _profile_name(tr)
    return "look" if name == "answer" else name


def _profile_name(tr) -> str:
    from . import trace

    return trace.PROFILE_OF.get(tr.rec["path"], "look")


async def _stream(turn: Turn, host, system: str, messages: list[dict], parser, out: "Output") -> None:
    """The model call, with a quiet switch to the next model if the first is
    busy before it says anything."""
    st, emit, tr, tinfo, meter = host.state, turn.emit, turn.tr, turn.tinfo, turn.meter
    tool, model = turn.tool, turn.model
    first_token = True
    attempts = [(tool, model)]
    tried = 0
    if turn.skill_script is None:
        tinfo["called"] = True
        tr.click_timing(model_called=True)  # F120
        tinfo["prompt_chars"] = len(system) + sum(len(str(m.get("content", ""))) for m in messages)
    while True:
        try:
            meter.clear()
            source = (host.script_stream(turn.skill_script) if turn.skill_script is not None
                      else brain.stream(tool, model, system, messages, turn.shot.b64 if turn.shot is not None else None,
                                        meter=meter, kind=_kind(tr)))
            async for chunk in source:
                if turn.cancel.is_set():
                    break
                tinfo["output_chars"] += len(chunk)
                if turn.snap_rec is not None:
                    turn.reply_parts.append(chunk)
                if first_token:
                    first_token = False
                    turn.mark_time("first_token")
                    if tool == "oculiz_ai":
                        from .. import ai_models

                        actual = brain.LAST_ANSWERED_BY
                        if actual != model:
                            model = actual if ai_models.is_model(actual) else "oculiz-ai"
                            turn.model = model
                            tr.set_model(tool, model)
                            emit({"type": "model", "choice": st.choice.get(turn.mode, "auto"), "tool": tool,
                                  "model": model, "label": brain.label(tool, model)})
                for cmd in parser.feed(chunk):
                    await out.handle(cmd)
                    if turn.look_now or turn.handed_off:
                        break
                if turn.look_now or turn.handed_off:
                    break
            break
        except Exception as e:
            if not first_token or turn.cancel.is_set() or not brain.is_busy_error(e):
                raise
            tr.cooldown(brain.note_busy(tool, model, e))
            tr.attempt_failed(tool, model, str(getattr(e, "detail", "") or e), getattr(e, "waited_s", None))
            if tried == 0:
                alts = await brain.alternatives(tool, model)
                if turn.shot is not None:
                    alts = [a for a in alts if a[0] not in brain.LOCAL_ONLY]  # never Ollama with a screenshot
                attempts += alts
            tried += 1
            if tried >= len(attempts) or tried > 3:
                raise
            host.log(f"turn {turn.turn_id}: {tool}:{model} busy ({str(e)[:80]}), trying {attempts[tried][0]}:{attempts[tried][1]}")
            tool, model = attempts[tried]
            turn.tool, turn.model = tool, model
            tr.set_model(tool, model)
            tinfo["output_chars"] = 0
            emit({"type": "model", "choice": st.choice.get(turn.mode, "auto"), "tool": tool, "model": model,
                  "label": brain.label(tool, model)})


# -- F107: one line by code for each way a turn can fail -----------------------------------
FAIL_LINES = {
    "busy": "The AI is busy right now. Try again in a moment.",   # v1 says edition.BUSY (or the server's limit)
    "timeout": "The AI took too long to answer, so nothing was done. Try again.",
    "unreadable": "I couldn't read the AI's reply, so nothing was done. Please ask again.",
    "no_plan": "There's no plan to start from yet. Tell me what you want to do, and I'll make one.",
}
PLAN_KEPT = "Your plan is still here, not started: say \"start\" to try again."


def plan_waiting(g) -> bool:
    """A plan shown and not started (the panel shows the plan, no step)."""
    return g is not None and not getattr(g, "skill", None) and bool(g.plan) and not g.current


def silent_line(turn, g, dropped: bool) -> str:
    """What to say when the model's reply said nothing (F107): what the panel shows, else why."""
    n = turn.tinfo.get("step_shown")
    if n and g is not None and 0 < n <= len(g.plan or []):
        return f"Step {n} of {len(g.plan)}: {guide_text(g.plan[n - 1])}"
    if turn.start_plan and plan_waiting(g):
        turn.emit({"type": "plan", "steps": g.plan, "current": 0})
        return f"{FAIL_LINES['unreadable']} {PLAN_KEPT}"
    if turn.tinfo.get("plan_shown") and g is not None and g.plan:
        k = len(g.plan)
        return f"Here's the plan: {k} step{'s' if k != 1 else ''}. Say \"start\" when you're ready."
    return FAIL_LINES["unreadable"]


def guide_text(text: str) -> str:
    t = " ".join(str(text).split())
    return t if not t or t[-1] in ".!?" else t + "."


# -- check -------------------------------------------------------------------------
async def check(profile: Profile, turn: Turn, host) -> bool:
    """Finish the turn (True), or go round again (False; "Do it for me", step f)."""
    st, emit, tr, tinfo = host.state, turn.emit, turn.tr, turn.tinfo
    parser, out = tinfo.pop("parser"), tinfo.pop("out")
    speaker = turn.speaker
    if turn.look_now and not turn.cancel.is_set():
        speaker.stop()  # anything it began saying was said blind
        host.log(f"turn {turn.turn_id}: {turn.tool}:{turn.model} asked to see the screen; looking and asking again")
        emit({"type": "look_now", "question": turn.user_text})
        tr.set_path("look_now")
        tr.router(stage=2, profile="look", capture=True, rule="model:need_screen")
        tinfo["outcome"] = "look_now"
        return True
    if turn.files_now is not None and not turn.cancel.is_set():
        speaker.stop()  # anything it began saying, Files says better
        host.log(f"turn {turn.turn_id}: {turn.tool}:{turn.model} handed the request to Files")
        tr.router(stage=2, profile="files", capture=False, rule="model:need_files")
        tinfo["outcome"] = "files_now"
        return True
    if turn.handed_off and not turn.cancel.is_set():
        out.new_line(HANDOFF_LINE)
    elif not turn.cancel.is_set():
        for cmd in parser.close():
            await out.handle(cmd)
        out.auto_mark(out.line_id)
    tinfo["dropped"] = len(parser.dropped)
    if parser.dropped:
        host.log(f"turn {turn.turn_id}: dropped {len(parser.dropped)} unparsable line(s)")
    if not turn.spoken and not turn.cancel.is_set():
        # F107: nothing was said. The line comes from code and agrees with the panel; never a stock line.
        out.new_line(silent_line(turn, st.guide, bool(parser.dropped)))
    if out.pending_marks and not turn.cancel.is_set():
        out.new_line(" ")
    if st.guide is not None and getattr(st.guide, "step_check", None) is not None:
        from . import guide_check

        await asyncio.to_thread(guide_check.ready, st.guide)  # the shown step's before-look is in
    if turn.verify is not None and not turn.cancel.is_set():
        # F120: the step the user did is checked now, by rule, while the next line is being spoken.
        from . import guide_advance

        inst, turn.verify = turn.verify, None
        outcome = await guide_advance.verify(turn, host, inst)
        if outcome != guide_advance.MATCHED and not turn.cancel.is_set():
            speaker.stop()  # what it began saying was about the next step
            guide_advance.revert(st.guide, inst)
            turn.instant = None
            turn.skill_script = None
            turn.find_path = ""
            turn.tr.click_timing(path="turn")
            if outcome == guide_advance.AWAY:
                turn.clicked = {"away": True}
            else:
                turn.clicked = {"on_target": True}
                turn.retry_line = guide_advance.TRY_AGAIN
            return False  # round again: the ordinary turn finds the step again, with no model call
    elif turn.verify is not None:
        stop_ = getattr(turn.verify.check, "stop", None)  # cancelled before the check: the watch still stops
        if stop_ is not None:
            stop_()
        turn.verify = None
    speaker.finish()
    emit({"type": "status", "state": "speaking"})
    await asyncio.to_thread(speaker.wait, 180)
    turn.mark_time("spoken")

    assistant_text = " ".join(turn.spoken)
    if profile.name in ("look", "answer") and not turn.present and prompt.WALK_OFFER.lower() in assistant_text.lower():
        # F16: Look offered a walkthrough; a "yes" next turn starts Guide on this question.
        st.tasks.ask("guide", turn.user_text)
    task_id = turn.task.id if turn.task is not None else None
    st.history.extend([
        {"role": "user", "content": tinfo.get("ask", "(continue)") if not turn.continue_guide
         else "(I did that step — continue)", "task": task_id},
        {"role": "assistant", "content": assistant_text or "(no answer)", "task": task_id},
    ])
    st.history = st.history[-HISTORY_TURNS * 2:]
    st.last_turn_at = time.time()
    rec = turn.task
    if rec is not None and rec.state == "active":
        # F105: a task lasts many turns; this one's words and answer belong to it (memory only).
        rec.add_turn(tinfo.get("ask", "") if not turn.continue_guide else "(I did that step — continue)",
                     assistant_text, profile.name)
        rec.ended_on = "answer"
        if turn.one_action and not (st.guide is not None and st.guide.rec is rec):
            st.tasks.end(rec, "done", "answered")  # F16: look, act once, done
    if turn.tool not in ("skill", "local"):
        brain.note_ok(turn.tool, turn.model)
    host.log(f"turn {turn.turn_id} via {turn.tool}:{turn.model} timings(ms)={_json(turn.timings)} lines={len(turn.spoken)}")
    host.activity(turn.user_text, turn.tool, turn.model, "answered", turn.timings, turn.shot is not None, turn.voice,
                  turn.continue_guide, mode=turn.mode)
    tinfo["outcome"] = tinfo["outcome"] or "answered"
    if turn.snap_rec is not None and turn.shot is not None and not turn.present:
        snapshot.save_in_background(snapshot.build(turn.prep, turn.snap_rec, turn.shot, path=tr.rec["path"]),
                                    "".join(turn.reply_parts), log=host.log)
    return True


def _json(d: dict) -> str:
    import json

    return json.dumps(d)


# -- output: what the model's commands do -------------------------------------------
class Output:
    """Each parsed command, as it arrives: speech and marks stream to the
    overlay; Guide state follows plan/step/target; copy, open_url and
    handoff are actions (through act() from step f)."""

    def __init__(self, turn: Turn, host, guide, parser, profile: Profile | None = None) -> None:
        self.turn, self.host, self.guide, self.profile = turn, host, guide, profile
        self.marks_drawn = 0
        self.line_id = ""
        self.line_no = 0
        self.pending_marks: list[dict] = []
        self.got_target = False
        self.acted = False  # a decide step ends with at most one action
        self.marked_lines: set[str] = set()
        self.line_texts: dict[str, str] = {}

    def auto_mark(self, lid: str) -> None:
        """A line that names something on screen but drew nothing: ring
        that control, so what's said is always shown."""
        t = self.turn
        if not lid or lid in self.marked_lines or t.shot is None or not t.controls or self.got_target:
            return
        c = self.host.control_named_in(self.line_texts.get(lid, ""), t.controls)
        if c is None or self.marks_drawn >= MAX_MARKS + 2:
            return
        x, y, w, h = c["rect"]
        self.marks_drawn += 1
        self.marked_lines.add(lid)
        t.tr.line_control(lid, c)
        t.emit({"type": "mark", "kind": "ring", "x": float(x), "y": float(y), "w": float(w), "h": float(h),
                "label": "", "control": c.get("id"), "snapped": True, "source": "control", "auto": True, "line": lid})

    def new_line(self, say_text: str) -> None:
        t = self.turn
        self.auto_mark(self.line_id)
        self.line_no += 1
        self.line_id = f"{t.turn_id}-{self.line_no}"
        self.line_texts[self.line_id] = say_text
        t.emit({"type": "line", "id": self.line_id, "text": say_text})
        if self.pending_marks:
            self.marked_lines.add(self.line_id)
        for m in self.pending_marks:
            t.emit({**m, "line": self.line_id})
        self.pending_marks.clear()
        if say_text.strip():
            t.speaker.say(self.line_id, say_text)
            t.spoken.append(say_text)
        else:
            # Marks with nothing to say: show them right away.
            t.emit({"type": "line_start", "id": self.line_id})

    def _hand_off(self, g, n: int) -> None:
        """F24: give the step to the user instead of a third guess. The
        walkthrough ends here (F26): the step stays on screen for the user to
        finish, and its Done / Stop just close it. Nothing is left to click."""
        t = self.turn
        label = g.plan[n - 1] if 0 < n <= len(g.plan) else "Do this step"
        handed_over(g, "repeats", self.turn, self.host, source="model")  # F24
        self.host.state.end_guide("done", "handed_off")
        t.guiding_after = False
        t.handed_off = True
        t.emit({"type": "wait_user", "label": label, "handoff": True})

    def _guide(self):
        st, guide, t = self.host.state, self.guide, self.turn
        if st.guide is not None:
            return st.guide
        rec = t.task if t.task is not None and t.task.state == "active" and t.task.lead == "guide" else None
        return self.host.Guide(task=guide.task if guide else (t.user_text or "the task"), rec=rec)

    async def handle(self, cmd: script.Command) -> None:
        t, host, st = self.turn, self.host, self.host.state
        tr, emit, shot, controls, present = t.tr, t.emit, t.shot, t.controls, t.present
        if cmd.cmd == "say":
            if self.got_target:
                tr.step("say", cmd.args, "ignored:after_target")
                return  # a guided step stops at its target
            self.new_line(cmd.args["text"])
            tr.step("say", cmd.args, "spoken", line=self.line_id)
            if self.line_no == 1:
                t.mark_time("first_line")
        elif cmd.cmd == "need_screen":
            if shot is None and not self.got_target and not present:
                # The word patterns (intent.needs_screen) missed it; the
                # model knows better. Holding the talk key is already the
                # user's go-ahead, so look straight away and ask again with
                # the screenshot instead of asking "can I look?".
                t.look_now = True
            tr.step("need_screen", cmd.args, "look_now" if t.look_now else "ignored")
        elif cmd.cmd == "need_files":
            # Phase 8 (F79): Query or Look found it's something to do on the computer: Files takes the turn.
            ok = (self.profile is not None and "need_files" in self.profile.tools and not present
                  and not self.got_target and t.files_now is None)
            if ok:
                t.files_now = cmd.args.get("what") or ""
            tr.step("need_files", {"what_chars": len(cmd.args.get("what") or "")}, "files_now" if ok else "ignored")
        elif (cmd.cmd in profiles.GUIDING and self.profile is not None
              and cmd.cmd not in self.profile.tools and not present):
            # F16: only Guide walks through steps; Look (and Query) never start a walkthrough.
            tr.step(cmd.cmd, cmd.args, "dropped:guiding")
            return
        elif present and cmd.cmd in ("plan", "step", "wait_for_user", "done", "need_screen", "handoff"):
            tr.step(cmd.cmd, cmd.args, "ignored:present")
            return  # Present mode answers; guiding is the companion's job
        elif cmd.cmd in script.MARKS:
            if cmd.cmd == "target" and self.profile is not None and "plan" not in self.profile.tools:
                cmd = script.Command("ring", dict(cmd.args))  # F16: Look points; a target would start a walkthrough
            if (shot is None or present) and cmd.cmd != "card":
                tr.step(cmd.cmd, cmd.args, "ignored:no_screen")
                return  # nothing to draw on (or Present mode, which never draws)
            if cmd.cmd == "target" and self.got_target:
                tr.step(cmd.cmd, cmd.args, "ignored:after_target")
                return
            if cmd.cmd != "target" and cmd.cmd != "card":
                if self.marks_drawn >= MAX_MARKS:
                    tr.step(cmd.cmd, cmd.args, "ignored:max_marks")
                    return  # keep the screen clean
                self.marks_drawn += 1
            args = await asyncio.to_thread(host.snap, cmd, shot, controls)
            cid = args.get("control")
            ctl = next((x for x in controls if x.get("id") == cid), None) if cid else None
            if cmd.cmd == "target" and _repeats_a_finished_step(st.guide, t.clicked, _target_control(args, ctl, controls)):
                tr.step(cmd.cmd, args, "ignored:already_done", control=ctl)
                await self.handle(script.Command("done", {}))
                return
            step = tr.step(cmd.cmd, args, "snapped" if args.get("snapped") else "drawn", control=ctl)
            if args.get("source"):
                step["source"] = args["source"]  # one of control, choice, text, guess, none
            if cmd.raw and all(isinstance(v, (int, float)) for v in cmd.raw):
                step["raw"] = [round(float(v), 1) for v in cmd.raw]  # the model's own numbers: no screen content
            if ctl is not None and self.line_id:
                tr.line_control(self.line_id, ctl)  # the spoken line this mark belongs to
            if cmd.cmd in ("target",) and tr.rec["path"] == "look":
                tr.set_path("guide")  # the model started guiding on its own
            ev = {"type": "mark", "kind": cmd.cmd, **args}
            if cmd.cmd == "target":
                self.got_target = True
                t.guiding_after = True
                if args.get("source") == "choice":
                    # Several controls could be meant: any of them counts as the step's click, none is clicked for them.
                    ev["screens"] = [host.screen_rect(c, shot) for c in args["choices"]]
                elif args.get("source") != "none":
                    ev["screen"] = host.screen_rect(args, shot)
                    follow = getattr(host, "anchor", None)
                    if follow is not None:
                        anchored = await asyncio.to_thread(follow, ev["screen"], args.get("source"),
                                                           _target_control(args, ctl, controls), controls)
                        if anchored:
                            ev["anchor"] = anchored
                g = self._guide()
                g.steps.append(args.get("label") or "click")
                g.target = ev
                g.target_fp = _target_fingerprint(args, ctl, controls)
                from . import guide_advance

                guide_advance.remember_target(g, g.current, g.target_fp, args.get("label") or "", ev.get("screen"))  # F120
                guide_advance.derive_expected(g, g.current, ctl)
                if not (t.instant is not None and t.instant.cached):
                    guide_advance.remember_look(g, shot, controls)  # a cached draw keeps the look it came from
                from . import guide_find

                g.items_at_target = guide_find.menu_item_names(controls)  # what a click on it opens is new
                if not g.skill and not t.do_it and g.target_fp is not None:
                    from . import guide_check

                    guide_check.start(g, host, t.prep, ctl)  # F24: checked when the user acts
                # F38: the walkthrough's app is the app of the control it guides to (the
                # window that control was read from), not whatever window is under the mouse.
                on = _target_control(args, ctl, controls) or {}
                win_ = t.prep.under or t.prep.window or {}
                g.app = g.app or str(on.get("app") or win_.get("process") or win_.get("app") or "")
                if g.app and not g.rec.app:
                    from .. import apps as apps_mod

                    g.rec.app = apps_mod.name(g.app) or g.app
                st.guide = g
                if not g.skill:
                    c = next((x for x in controls if x.get("id") == cid), None) if cid else None
                    if c is not None and c.get("name"):
                        win = t.prep.under or t.prep.window or {}
                        g.add_trail({"action": "click", "target": {"name": c["name"], "kind": c.get("kind", "")},
                                     "window": {"title": win.get("title", ""), "process": win.get("process", "")}})
                emit({"type": "target", **{k: v for k, v in ev.items() if k != "type"}, "line": self.line_id})
                tr.ring_drawn()  # F120
            if self.line_id:
                self.marked_lines.add(self.line_id)
                emit({**ev, "line": self.line_id})
            else:
                self.pending_marks.append(ev)
        elif cmd.cmd == "plan":
            g = self._guide()
            from . import guide_find

            # F76: no closing/quitting step after the goal unless the request asked for it.
            g.plan = guide_find.drop_closing_step(cmd.args["steps"], t.user_text or g.task or "")
            g.plan_meta = list(cmd.args.get("meta") or [])[:len(g.plan)]  # F120 (same length as the plan, or empty)
            g.plan_structured = any(g.plan_meta)  # F120: plain-sentence plans keep today's 0.45 s wait before the model
            st.guide = g
            st.tasks.step_changed(g.rec)
            t.guiding_after = True
            emit({"type": "plan", "steps": g.plan, "current": g.current})  # F107: the panel shows where it is
            t.tinfo["plan_shown"] = True
            tr.step("plan", cmd.args, "planned")
            if tr.rec["path"] == "look":
                tr.set_path("guide")
        elif cmd.cmd == "step":
            g = self._guide()
            n = cmd.args["n"]
            if not g.skill:  # a taught skill's replay has its own rule (3 misses)
                if t.continue_guide and n == g.current:
                    g.repeats += 1  # the user acted, and the same step came back
                elif n != g.current:
                    g.repeats = 0
            g.current = n
            st.guide = g
            st.tasks.step_changed(g.rec)
            total = cmd.args.get("total") or (len(g.plan) or None)
            if g.plan and total and total > len(g.plan):
                total = max(n, len(g.plan))  # F76: the plan lost its closing step
            emit({"type": "step", "n": n, "total": total})
            t.tinfo["step_shown"] = n
            if not g.skill and g.repeats >= STEP_REPEATS_HANDOFF:
                self._hand_off(g, n)
                tr.step("step", cmd.args, "handed_off")
                return
            tr.step("step", cmd.args, "shown")
        elif cmd.cmd == "wait_for_user":
            t.guiding_after = True
            g = self._guide()
            g.steps.append(cmd.args.get("label") or "manual step")
            if not self.got_target:
                # F65: only a stale target goes. "Click the field, then type" (a
                # target in this same reply) keeps it and its fingerprint, so "Do
                # it for me" and the step check still have the field.
                g.target, g.target_fp = None, None
            st.guide = g
            emit({"type": "wait_user", **cmd.args})
            tr.step("wait_for_user", cmd.args, "waiting")
        elif cmd.cmd == "next":
            from .. import edition

            items = edition.followups(cmd.args.get("items"))  # F74: no routing or model choices in v1
            if not self.got_target and items:
                emit({"type": "next", **cmd.args, "items": items})
            tr.step("next", cmd.args, "ignored:after_target" if self.got_target else "shown")
        elif cmd.cmd == "done":
            finished = st.guide
            st.end_guide("done", "skill_done" if finished is not None and finished.skill else "guide_done")
            t.guiding_after = False
            emit({"type": "guide_done"})
            tr.step("done", cmd.args, "guide_done")
            from .. import skills as _skills

            if _skills.ENABLED and finished is not None and not finished.skill and len(finished.trail) >= 2:
                # A walkthrough that worked: offer to keep it (replays instantly, no AI).
                # STATE.last_trail reads it from the finished task's step entries.
                st.keep_trail(finished.rec)
                emit({"type": "offer_skill", "task": finished.task, "steps": len(finished.trail)})
        elif cmd.cmd == "title":
            t.title = cmd.args["text"]
            tr.step("title", cmd.args, "set")
        elif cmd.cmd in ("copy", "open_url", "handoff"):
            # An action: through act(), and at most one per decide step.
            if self.acted:
                tr.step(cmd.cmd, cmd.args, "ignored:one_action")
                return
            self.acted = True
            await act_mod.act(t, host, act_mod.Action(cmd.cmd, dict(cmd.args)),
                              profile=self.profile.name if self.profile is not None else t.profile)
