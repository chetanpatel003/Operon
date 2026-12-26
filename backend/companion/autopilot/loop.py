"""The loop: observe, decide, check, act, verify (UIX-A step 4; docs/ui-executor-design.md, "The loop").

Only Decide calls a model (decide.py); everything else is code. One `Autopilot` does one task against one Driver:

    observe   Driver.observe(). A screen that goes to the user (detect.py: sign-in, two-factor, CAPTCHA, payment, an
              unexpected dialog) is handed over before anything is decided, tried or retried.
    decide    a recipe's next step (no model), or one model call; the reply goes through translator.translate.
    check     tiers.check (role, action, scope, source; a recipe's min_tier can only raise it). Tier 3 asks on a card
              written by code; Tier 4 never runs. The gate's tool list is checked too (profiles.tools_of).
    act       Driver.act under the step's time limit.
    verify    `verify` (F120's check plus per-action checks, verify.py). Nothing changed: a click on a plain button or
              link gets one other route to the same control (F231); anything else, and a second failure, goes to the
              user (Guide rings the control) with a line written by code. Keys and typed text are never repeated.

Limits (types.TaskLimits): 40 steps, 5 minutes (paused time doesn't count), 3 sites, 60 s a step. Stop (Esc, the bar's
Stop, "stop": Driver.stop_requested or Autopilot.stop()) is final within the task. A pause (the user is in the window)
acts on nothing and retries nothing until the Host says carry on. The step count carries across a resume.

Nothing here touches the OS, a browser or a model: the seams are the Driver, the Decider and the Host, and the trace,
"What Oculiz did" and the task record are given in. No live calls in the suite.
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol, Sequence

from .. import losses, profiles
from .. import scope as gate_scope
from .. import tasks as tasks_mod
from ..engine import refind
from . import detect, errors, scope as scope_mod, tiers, translator
from . import verify as verify_mod
from .decide import DecideError, DecideReply, DecideRequest, Decider, history_line, redacted
from .translator import translate
from .types import (ActResult, Command, CommandKind, Control, DRIVER_KINDS, Lane, Observation, Source, TaskLimits,
                    Tier, Verdict)

log = logging.getLogger("oculiz.autopilot.loop")

# The model couldn't be reached (none connected, busy, timed out), so Decide gave nothing. A contract code since UIX-Z
# Z2 (errors.DECIDE_FAILED); in the trace's `reason` and TaskResult.reason.
DECIDE_FAILED = errors.DECIDE_FAILED
DECIDE_FAILED_LINE = errors.line(errors.DECIDE_FAILED)
# F225: a loop-level reason too. The action ran, but Verify couldn't say it took, even after one more look.
VERIFY_UNKNOWN = "verify_unknown"
MAX_BAD_REPLIES = 3  # translator refusals or refused commands in a row before the task stops
REUSE_S = 1.0  # H3: a verify's look this fresh is the next step's look (no second read of the same screen)
# H3: what may follow the first command of one reply: steps that need no new reading by the model. Never ask, say or
# done (the model must see where the task stands first), never click_at (its pixels are one screenshot's), never open.
CHAIN_KINDS = frozenset({CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT, CommandKind.KEY, CommandKind.SCROLL,
                         CommandKind.WAIT_FOR, CommandKind.BACK})

# PR B (own browser): a page whose address can't be read is handed over, every time
UNREADABLE_URL_LINE = "I can't tell which site this is, so I've stopped here."

# F268: a website task that starts on a blank window
NO_PAGE_LINE = "No page is open: start with open url for the site the task names, or ask."


def _blank(obs: Observation) -> bool:
    w = (obs.where or "").strip().lower()
    return w in ("", "about:blank", "about:newtab", "chrome://newtab/") or w.startswith("about:")


def start_url(goal: str) -> str:
    """The site the user's words name: an address in them, else a known site (sites.py), else a bare domain. "" when
    none (the model then starts, or asks)."""
    import re as _re

    from .. import sites

    m = _re.search(r"https?://[^\s\"'<>]+", goal or "")
    if m:
        return m.group(0).rstrip(".,;:!?)")
    low = (goal or "").lower()
    for key, (_name, url) in sites.SITES.items():
        if len(key) >= 3 and _re.search(r"(?<![\w])" + _re.escape(key) + r"(?![\w])", low):
            return url
    doms = sorted(scope_mod.request_domains(goal or ""))
    return f"https://{doms[0]}" if doms else ""
# UIX-R R9.3: the model's own commands going round in circles. The same command REPEAT_SAME times in a row, or the
# same two commands alternating for REPEAT_CYCLE rounds (A,B,A,B,A,B), compared by kind and target (the control's
# name, a scroll's direction, a URL, a key): the loop doesn't run it and asks, by code (_repeat). A recipe's steps
# (code, not the model) aren't counted.
REPEAT_SAME = 4
REPEAT_CYCLE = 3


def _repeat_key(cmd: Command, obs: Observation) -> tuple:
    ctl = obs.control(cmd.ref) if cmd.ref is not None else None
    target = ctl.name if ctl is not None else (cmd.direction or cmd.url or cmd.key or cmd.text or "")
    return (cmd.kind.value, target)


def _repeating(keys: list) -> bool:
    if len(keys) >= REPEAT_SAME and len(set(keys[-REPEAT_SAME:])) == 1:
        return True
    last = keys[-REPEAT_CYCLE * 2:]
    return (len(last) == REPEAT_CYCLE * 2 and last[0] != last[1]
            and all(k == last[i % 2] for i, k in enumerate(last)))


# UIX-R R9.2: read-only moves. Verify that can't tell after one of these doesn't stop the task: the next round looks
# again (a fresh observation) and decides from what is there. Every other command still stops on "couldn't tell".
LOOK_KINDS = frozenset({CommandKind.SCROLL, CommandKind.WAIT_FOR})
VERIFY_KINDS = frozenset({CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT, CommandKind.KEY,
                          CommandKind.SCROLL, CommandKind.OPEN_URL, CommandKind.OPEN_APP, CommandKind.BACK})  # F228


# -- verify --------------------------------------------------------------------------------------------------------
DEFAULT_VERIFY: Callable = verify_mod.check  # F120's own check (autopilot/verify.py hands it the observations)


def _unverified_line(cmd: Command, ctl: Optional[Control]) -> str:
    """What happened, in words written by code (a control's name, never a typed value)."""
    name = tiers._control_name(ctl)
    what = {CommandKind.CLICK: f'clicked "{name}"' if name else "clicked a button",
            CommandKind.TYPE: f'typed in "{name}"' if name else "typed in a field",
            CommandKind.SELECT: f'chose an option in "{name}"' if name else "chose an option",
            CommandKind.KEY: f"pressed {cmd.key}", CommandKind.OPEN_URL: "opened a page",
            CommandKind.OPEN_APP: "opened an app", CommandKind.BACK: "went back",
            CommandKind.SCROLL: f"scrolled {cmd.direction}"}.get(cmd.kind, "did that step")
    return f"I {what}, but couldn't tell whether it worked, so I stopped. Check the screen before doing it again."


# F230: a click on one of these is never retried: Enter is the wrong key, can submit a web form, and a second try can
# undo a click that only landed late. A Windows switch that is on arrives as a button with state "on".
TOGGLE_ROLES = frozenset({"checkbox", "radio", "radiobutton", "switch", "toggle", "togglebutton"})


def _toggle_like(ctl: Optional[Control]) -> bool:
    if ctl is None:
        return False
    role = (ctl.role or "").lower()
    return role in TOGGLE_ROLES or (role == "button" and "on" in ctl.state)


def _toggle_line(ctl: Control, clicked: bool) -> str:
    name = tiers._control_name(ctl)
    what = f'"{name}"' if name else "that switch"
    if clicked:
        return f"I clicked {what}, but it didn't change, so I haven't tried again. Please check it and set it yourself."
    return f"I couldn't click {what}, and I haven't tried another way. Please set it yourself."


# F236: the gate's action kinds (act.py) a command reaches when a driver goes through act(), for the task-scope rule a
# yes on Check's card adds (gate.APPROVABLE).
GATE_KINDS = {CommandKind.CLICK: ("click",), CommandKind.TYPE: ("set_value",), CommandKind.SELECT: ("set_value",),
              CommandKind.OPEN_APP: ("open_app",)}

# F231: only a click on one of these is ever tried a second way, and only by a route that lands on the same control
# (found again at a new place, or Enter while it holds focus). A key the model chose, typed text, a choice in a list,
# back, opening a page or an app and waiting are never repeated: the step goes to the user with a plain line.
PLAIN_CLICK_ROLES = frozenset({"button", "link"})


def _plain_click_target(ctl: Optional[Control]) -> bool:
    return ctl is not None and (ctl.role or "").lower() in PLAIN_CLICK_ROLES and not _toggle_like(ctl)


def _no_retry_line(cmd: Command, ctl: Optional[Control], ran: bool) -> str:
    """What happened and that it won't be tried again, written by code: a control's name or a key, never a typed
    value or page text."""
    name = tiers._control_name(ctl)
    field = f'"{name}"' if name else "the field"
    k = cmd.kind
    if k == CommandKind.KEY:
        if ran:
            return (f"I pressed {cmd.key}, but nothing changed. I won't press it again: please check the screen and do "
                    "this step yourself.")
        return f"I couldn't press {cmd.key}, and I won't try it again. Please do this step yourself."
    if k == CommandKind.TYPE:
        if ran:
            return (f"I typed in {field}, but it didn't show what I typed. I won't type it again: please check "
                    f"{field} and fill it in yourself.")
        return f"I couldn't type in {field}, and I won't try again. Please fill it in yourself."
    if k == CommandKind.SELECT:
        if ran:
            return (f"I chose an option in {field}, but it didn't change. I won't choose it again: please set "
                    f"{field} yourself.")
        return f"I couldn't choose an option in {field}, and I won't try again. Please set it yourself."
    if k == CommandKind.CLICK:
        what = f'"{name}"' if name else "that"
        if ran:
            return (f"I clicked {what}, but nothing has changed yet, and I haven't tried again. Please check the "
                    "screen, and do this step yourself if it's still needed.")
        return f"I couldn't click {what}, and I haven't tried another way. Please do this step yourself."
    what = {CommandKind.BACK: "go back", CommandKind.OPEN_URL: "open that page", CommandKind.OPEN_APP: "open that app",
            CommandKind.WAIT_FOR: "see what I was waiting for", CommandKind.SCROLL: "scroll"}.get(k, "do that step")
    return f"I couldn't {what}, and I haven't tried again. Please do this step yourself."


# -- the seams ---------------------------------------------------------------------------------------------------
class Host(Protocol):
    """What the loop needs from the user's side (the overlay, the cards, speech). A fake in tests."""

    async def confirm(self, card_text: str, *, source: str) -> bool:
        """A Tier 3 card. True on Confirm; False on Cancel, Esc or 60 s without an answer."""

    async def plan_card(self, lines: Sequence[str], fields: Sequence[str]) -> bool:
        """The plan card: steps and every saved-profile field to be typed. True on Confirm."""

    async def say(self, text: str) -> None: ...

    async def ask(self, question: str, choices: Sequence[str]) -> Optional[str]:
        """The user's answer, or None (no answer)."""

    async def hand_to_user(self, code: str, line: str) -> str:
        """Sign-in, two-factor, CAPTCHA, payment, an unexpected dialog, a private field: waits until the user has done
        it. "done" or "stop"."""

    async def hand_to_guide(self, control: Optional[Control], line: str) -> None:
        """Guide rings the control: "I couldn't do this one…"."""

    async def wait_carry_on(self) -> str:
        """The user is in the window: waits. "carry_on", "stop" or "took_over"."""


class TraceSink(Protocol):
    def step(self, rec: dict) -> None: ...


class TurnTraceSink:
    """The real TraceSink: the turn's trace (companion/trace.py Trace.autopilot_step)."""

    def __init__(self, tr) -> None:
        self.tr = tr

    def step(self, rec: dict) -> None:
        self.tr.autopilot_step(rec)


class DidSink(Protocol):
    def add(self, line: str, *, verb: str, task_id: str) -> None: ...


class Recipe(Protocol):
    """UIX-C's recipes, as the loop sees them: a plan (for the plan card) and the next code-built step."""

    def plan(self) -> Sequence["PlanItem"]: ...

    def next(self, obs: Observation, history: Sequence[str]) -> Optional["RecipeStep"]: ...


@dataclass(frozen=True)
class RecipeStep:
    command: Command
    min_tier: Tier = Tier.READ  # a recipe can force a higher tier for a step, never a lower one


@dataclass(frozen=True)
class PlanItem:
    text: str
    tier: Tier = Tier.CHANGE


def needs_plan_card(items: Sequence[PlanItem], limits: TaskLimits, fields: Sequence[str] = ()) -> bool:
    """A plan card first for a task over limits.plan_card_over_steps steps, one with a Tier 3 step, or one that types
    saved details (they're approved once, on the card)."""
    return len(items) > limits.plan_card_over_steps or any(i.tier >= Tier.ASK for i in items) or bool(fields)


# -- results -----------------------------------------------------------------------------------------------------
DONE, STOPPED_STATE, CANCELLED, LIMIT, TO_GUIDE, TO_USER, FAILED, OFF = (
    "done", "stopped", "cancelled", "limit", "handed_to_guide", "handed_to_user", "failed", "off")


@dataclass(frozen=True)
class TaskResult:
    state: str
    reason: str = ""  # an errors code ("" for done)
    line: str = ""  # what the user is told, written by code
    steps: int = 0


@dataclass
class _Attempt:
    status: str  # done, unsure, failed, stop, paused, declined, user, refused, timeout, limit, fatal
    reason: str = ""
    control: Optional[Control] = None
    line: str = ""  # what to tell the user on a hand-off to Guide, when the usual line won't do


@dataclass
class _Undo:
    fingerprint: dict
    old_value: str
    label: str


def _same_control(ctl: Control, seen: Observation, now: Observation, same: Optional[Control]) -> bool:
    """`same`, with `ctl`'s number on a newer look, is `ctl`, and not the next row's (bug 18's rule, as the engine's)."""
    return same is not None and (same.role, same.name) == (ctl.role, ctl.name) and refind.still(ctl, seen, now, same)


def _meant(cmd: Command, ctl: Control, seen: Observation, now: Observation) -> Optional[Control]:
    """The control the model meant by `cmd` on the look `seen`, on the look `now`; None when that isn't certain."""
    same = now.control(ctl.ref)
    if _same_control(ctl, seen, now, same):
        return same
    cursor = refind.cursor_in(now, None) if cmd.kind == CommandKind.TYPE and refind.is_box(ctl) else None
    return refind.again(ctl, seen, now, cursor)


class Autopilot:
    def __init__(self, *, goal: str, driver, decider: Decider, host: Host, limits: TaskLimits = TaskLimits(),
                 scope: Optional[scope_mod.TaskScope] = None, clock: Callable[[], float] = time.monotonic,
                 trace: Optional[TraceSink] = None, did: Optional[DidSink] = None,
                 rec: Optional[tasks_mod.TaskRecord] = None, recipe: Optional[Recipe] = None,
                 verify: Optional[Callable] = None, enabled: Optional[Callable[[], bool]] = None,
                 profile_fields: Sequence[str] = (), profile=None, start_site: str = ""):
        self.goal, self.driver, self.decider, self.host = goal, driver, decider, host
        self.start_site = start_site  # PR E1: the intent call's site (a checked bare host); "" = the words' site
        self.limits, self.clock, self.trace, self.did, self.rec, self.recipe = limits, clock, trace, did, rec, recipe
        self.verify = verify or DEFAULT_VERIFY
        self.enabled = enabled or _setting_on
        # F239 (UIX-T): saved details (autopilot/profile_wire.Profile), only when the profile switch is on
        self.profile = profile
        self.offered_fields = tuple(profile_fields) or (tuple(profile.offered()) if profile is not None else ())
        self.scope = scope or scope_mod.build(goal)
        self.n = 0  # steps so far (carried across a resume)
        self.visited: set[str] = set()
        self.history: list[str] = []
        self.undo_stack: list[_Undo] = []
        self._typing = False  # the last thing done was typing in a box (Delete keys after it are part of it)
        self._stop = False
        self._ours: frozenset = frozenset()
        self._carded = False
        self._confirmed_now = False
        self._step_tier = Tier.READ
        self._desktop_seeded = False
        self._bad = 0
        self._unsupported_told = False  # F268: the first command this lane can't do goes back to the model once
        self._blank_handled = False     # F268: a blank window at the start: code opens the named site (once)
        self._fresh = None              # H3: (observation, when) of the last verify's look, for the next step
        self._phase: dict = {}          # H3: this step's ms per phase (observe, decide, verify) for the trace
        self._queue: list = []          # H3: the reply's later commands, each with its control and the look it was on
        self._recent: list[tuple] = []  # R9.3: the model's last commands, as (kind, target)
        self._paused_s = 0.0
        self._t0 = 0.0
        if rec is not None:
            self._restore(rec)

    # -- the user ----------------------------------------------------------------------------------------------
    def stop(self) -> None:
        """"stop", Esc or the bar's Stop, from outside the loop: final for this task."""
        self._stop = True

    def _stopped(self) -> bool:
        if self._stop:
            return True
        try:
            if self.driver.stop_requested():
                self._stop = True
        except Exception:
            pass
        return self._stop

    # -- the task record (resumable like Files tasks) -----------------------------------------------------------
    def _restore(self, rec: tasks_mod.TaskRecord) -> None:
        for e in rec.entries:
            if e.by != "autopilot":
                continue
            if e.kind == "step":
                self.n = max(self.n, int(e.ref.get("n", 0) or 0))
            elif e.kind == "note" and e.ref.get("site"):
                self.visited.add(str(e.ref["site"]))
            elif e.kind == "approval" and e.ref.get("site"):
                self.scope = self.scope.with_site(str(e.ref["site"]))

    def _note(self, kind: str, text: str, source: str = "model", **ref) -> None:
        if self.rec is not None:
            self.rec.add(tasks_mod.Entry(kind, text, source, "autopilot", ref=ref))

    # -- the run -------------------------------------------------------------------------------------------------
    async def run(self) -> TaskResult:
        if not self.enabled():
            return self._finish(OFF, errors.SETTING_OFF)  # nothing observed, decided or acted on
        clear = getattr(self.driver, "clear_stop", None)
        if callable(clear):
            clear()  # a new task starts with Stop cleared; a stop inside this task stays final
        self._t0 = self.clock()
        self._seed_gate_scope(self.scope.all_domains)
        try:
            early = await self._plan_card_first()
            if early:
                return early
            return await self._loop()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("autopilot loop failed")
            return self._finish(FAILED, "")

    async def _plan_card_first(self) -> Optional[TaskResult]:
        items = list(self.recipe.plan()) if self.recipe is not None else []
        fields = self.offered_fields
        if not needs_plan_card(items, self.limits, fields):
            return None
        lines = [i.text for i in items] or [self.goal.strip()[:200]]
        if fields and self.profile is not None:
            lines = lines + self.profile.card_lines(fields)  # F239: the values, shown once, for the user to approve
        self._carded = True
        if not await self.host.plan_card(lines, fields):
            self._trace(None, "plan", Tier.ASK, False, reason=errors.DECLINED, outcome="plan_declined")
            return self._finish(CANCELLED, errors.DECLINED)
        if fields:
            self.scope = self.scope.with_profile_fields(fields)
            if self.profile is not None:
                self.profile.approve(fields)
        self._note("approval", "Plan card confirmed", source="user", fields=len(fields))
        return None

    def _limit_hit(self) -> str:
        if self.n >= self.limits.max_steps:
            return errors.STEP_LIMIT
        if self.clock() - self._t0 - self._paused_s >= self.limits.max_seconds:
            return errors.TIME_LIMIT
        return ""

    async def _loop(self) -> TaskResult:
        while True:
            if self._stopped():
                return self._finish(STOPPED_STATE, errors.STOPPED)
            if self.driver.pause_requested():
                r = await self._paused()
                if r:
                    return r
                continue
            hit = self._limit_hit()
            if hit:
                self._trace(None, "limit", Tier.READ, False, reason=hit, outcome="limit")
                return self._finish(LIMIT, hit)

            before = self.clock()
            fresh, self._fresh = self._fresh, None
            if fresh is None or before - fresh[1] > REUSE_S:
                self._queue = []  # H3: the last step wasn't verified done a moment ago: the rest of its reply goes
            if fresh is not None and before - fresh[1] <= REUSE_S:
                obs = fresh[0]  # H3: the verify's look of a moment ago, which ran the driver's own checks
                self._phase = {"observe": 0, "reused": True}
            else:
                obs = await self._call(self.driver.observe())
                if obs is _TIMEOUT:
                    return self._finish(FAILED, errors.STEP_TIMEOUT)
                self._phase = {"observe": round((self.clock() - before) * 1000)}
            if self._stopped():
                return self._finish(STOPPED_STATE, errors.STOPPED)
            self._debug_obs = obs  # PR I: the look the step's command refers to (debug trace only)
            r = await self._bookkeeping(obs)
            if r:
                return r
            if obs.lane == Lane.WEB and getattr(self.driver, "url_unreadable", False):
                # PR B (own browser): the page's address can't be read, so its site can't be checked: hand over, every
                # time; no approval can cover an unknown site (UNEXPECTED_DIALOG: a TO_USER code; errors.py unchanged)
                r = await self._to_user(errors.UNEXPECTED_DIALOG, None, line=UNREADABLE_URL_LINE)
                if r:
                    return r
                continue
            code = detect.page_blocked(obs, ours=self._ours)  # F242: only what blocks the whole page
            if code:
                r = await self._to_user(code, None)
                if r:
                    return r
                continue

            cmd, min_tier, reply, refused = await self._next_command(obs)
            if isinstance(cmd, TaskResult):
                return cmd
            if self._limit_hit() == errors.TIME_LIMIT:  # Z3: the time ran out while the model was thinking
                self._trace(None, "limit", Tier.READ, reply is not None, reason=errors.TIME_LIMIT, outcome="limit")
                return self._finish(LIMIT, errors.TIME_LIMIT)
            if self._stopped():  # Stop while the model was thinking: nothing is acted on
                return self._finish(STOPPED_STATE, errors.STOPPED)
            self.n += 1
            if refused:
                self._bad += 1
                self._trace(before, "unparsed", Tier.NEVER, reply is not None, reply=reply, reason=refused,
                            outcome="refused")
                self.history.append(history_line(self.n, "unparsed reply", f"refused ({refused})"))
                if self._bad >= MAX_BAD_REPLIES:
                    return self._finish(FAILED, refused)
                continue
            if reply is not None and cmd.kind not in (CommandKind.ASK, CommandKind.DONE, CommandKind.SAY):
                self._recent = (self._recent + [_repeat_key(cmd, obs)])[-REPEAT_CYCLE * 2:]
                if _repeating(self._recent):
                    r = await self._repeat(cmd, reply, before, obs)
                    if r:
                        return r
                    continue
            r = await self._run_command(cmd, min_tier, obs, reply, before)
            if r:
                return r

    async def _repeat(self, cmd: Command, reply: Optional[DecideReply], t_start: float,
                      obs: Observation) -> Optional[TaskResult]:
        """R9.3: the model is going round in circles. The command isn't run; the code's hand-over ask (D1's choices)
        names where. "Done, carry on" goes on with a clean slate; anything else ends the task."""
        self._trace(t_start, cmd, Tier.READ, True, reply=reply, reason="repeat", outcome="repeat")
        self.history.append(history_line(self.n, redacted(cmd), "not run: the same steps again and again"))
        self._recent = []
        return await self._ask(Command(CommandKind.ASK, text=translator.BARE_ASK,
                                       choices=(translator.CARRY_ON, translator.STOP_CHOICE)), None, t_start, obs)

    # -- one command -----------------------------------------------------------------------------------------------
    async def _next_command(self, obs: Observation):
        """(Command, min_tier, reply, refusal code). A recipe's step first (no model); else one model call."""
        if not self._blank_handled and obs.lane == Lane.WEB and self.n == 0 and _blank(obs):
            # F268: a website task on a blank window. The words name a site (an address or one in sites.py): code
            # opens it as step 0, no model call. Otherwise Decide is told, by code, to start there or ask.
            self._blank_handled = True
            url = f"https://{self.start_site}" if self.start_site else start_url(self.goal)
            if url:
                return Command(CommandKind.OPEN_URL, url=url), Tier.READ, None, ""
            self.history.append(NO_PAGE_LINE)
        if self.recipe is not None:
            step = self.recipe.next(obs, tuple(self.history))
            if step is not None:
                return step.command, step.min_tier, None, ""
        if self._stopped():
            return TaskResult(STOPPED_STATE, errors.STOPPED, errors.line(errors.STOPPED), self.n), None, None, ""
        while self._queue:
            # H3: the reply's next command, on the look the last step's verify took. Its control is the one the model
            # meant, found there by what it is (bug 54); when that isn't certain the rest goes and the model looks again
            cmd, ctl, seen = self._queue.pop(0)
            if ctl is not None:
                now = _meant(cmd, ctl, seen, obs)
                if now is None:
                    self._queue = []
                    break
                cmd = dataclasses.replace(cmd, ref=now.ref)
            self._phase["chained"] = True
            return cmd, Tier.READ, None, ""
        t_dec = self.clock()
        try:
            req = DecideRequest(self.goal, obs, tuple(self.history[-8:]), self.offered_fields)
            try:
                reply = await asyncio.wait_for(self.decider.decide(req), timeout=self.limits.step_seconds)
            except DecideError:
                # once: a call that failed (no first word in time, busy) is asked again before the task gives up
                # (Chetan's 15 Dec run: one slow call ended "play the first video" with the first video on screen)
                if self._stopped() or self._limit_hit():
                    raise
                self._phase["decide_retry"] = True
                reply = await asyncio.wait_for(self.decider.decide(req), timeout=self.limits.step_seconds)
            self._phase["decide"] = round((self.clock() - t_dec) * 1000)
        except (asyncio.TimeoutError, DecideError) as e:
            log.warning("autopilot decide failed: %s", type(e).__name__)  # never the message: it may hold prompt text
            self.n += 1
            self._trace(None, "decide", Tier.READ, True, reason=DECIDE_FAILED, outcome="decide_failed")
            await self.host.say(DECIDE_FAILED_LINE)
            return self._finish(FAILED, DECIDE_FAILED, DECIDE_FAILED_LINE), None, None, ""
        many = translator.translate_many(reply.text)
        parsed = many[0]
        if not parsed.ok:
            return None, Tier.READ, reply, parsed.reason
        cmd = parsed.command
        self._queue = []
        for p in many[1:]:  # H3: the rest of the reply, while it stays within CHAIN_KINDS
            c = p.command
            if c.kind not in CHAIN_KINDS or cmd.kind == CommandKind.CLICK_AT:
                break
            ctl = obs.control(c.ref) if c.ref is not None else None
            if c.ref is not None and ctl is None:
                break
            self._queue.append((c, ctl, obs))
        if cmd.kind == CommandKind.CLICK_AT and obs.image is not None and cmd.x is not None and cmd.y is not None:
            # H2: the model answers in the screenshot's pixels; the contract's click_at is in logical points
            x, y = obs.image.to_logical(cmd.x, cmd.y)
            cmd = dataclasses.replace(cmd, x=x, y=y)
        return cmd, Tier.READ, reply, ""

    async def _run_command(self, cmd: Command, min_tier: Tier, obs: Observation, reply: Optional[DecideReply],
                           t_start: float) -> Optional[TaskResult]:
        kind = cmd.kind
        # The loop's own commands: no driver, no tier beyond reading.
        if kind == CommandKind.SAY:
            await self.host.say(cmd.text)
            self._trace(t_start, cmd, Tier.READ, reply is not None, reply=reply, outcome="said")
            self.history.append(history_line(self.n, redacted(cmd), "said"))
            return None
        if kind == CommandKind.ASK:
            return await self._ask(cmd, reply, t_start, obs)
        if kind == CommandKind.DONE:
            self._trace(t_start, cmd, Tier.READ, reply is not None, reply=reply, outcome="done")
            return self._finish(DONE, "", f"Done: {self.n} step{'s' if self.n != 1 else ''}.")
        self._bad = 0
        self._confirmed_now = False

        # Plan card for a task that runs on past the limit with no plan: one go-ahead.
        if not self._carded and self.n > self.limits.plan_card_over_steps:
            self._carded = True
            if not await self.host.plan_card(self.history[-8:] or [self.goal.strip()[:200]], ()):
                self._trace(t_start, "plan", Tier.ASK, False, reason=errors.DECLINED, outcome="plan_declined")
                return self._finish(CANCELLED, errors.DECLINED)

        if kind in DRIVER_KINDS:
            # F242: the step itself: a secure target, or an unexpected dialog in front of it, goes to the user
            target = obs.control(cmd.ref) if cmd.ref is not None else \
                (next((c for c in obs.controls if "focused" in c.state), None) if kind == CommandKind.KEY else None)
            code = detect.step_blocked(obs, target, ours=self._ours) if (target is not None or kind in (
                CommandKind.KEY, CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT)) else ""
            if code:
                return await self._to_user(code, target)
        if kind == CommandKind.OPEN_APP:
            # F268 (Chetan, 12 Dec 2026): opening an app is Files' job, never Autopilot's, in every lane
            return await self._after(self._unsupported(cmd, t_start, reply, None), cmd, obs)
        a = await self._attempt(cmd, min_tier, obs, t_start, reply, tag="")
        if a.reason in (errors.NO_SUCH_CONTROL, errors.NOTHING_CHANGED):  # refused by Check, or failed in the driver
            # H2: the tree may list controls while the target isn't one of them (a player's overlay, a canvas, a
            # custom-drawn app): the next look carries a screenshot, once (a driver that can)
            want = getattr(self.driver, "want_screenshot", None)
            if callable(want):
                want()
        if a.status == "failed" and kind in DRIVER_KINDS:
            a = await self._second_way(cmd, min_tier, obs, t_start, a)
        return await self._after(a, cmd, obs)

    async def _after(self, a: _Attempt, cmd: Command, obs: Observation) -> Optional[TaskResult]:
        s = a.status
        if s in ("done", "refused"):
            return None
        if s == "unverified":
            line = _unverified_line(cmd, a.control)
            await self.host.say(line)
            return self._finish(FAILED, VERIFY_UNKNOWN, line)
        if s == "stop":
            return self._finish(STOPPED_STATE, errors.STOPPED)
        if s == "paused":
            self.n -= 1  # the step didn't happen: no retry, no escalation
            r = await self._paused()
            return r
        if s == "declined":
            return self._finish(CANCELLED, errors.DECLINED)
        if s == "limit":
            return self._finish(LIMIT, a.reason)
        if s == "timeout":
            return self._finish(FAILED, errors.STEP_TIMEOUT)
        if s == "fatal":
            return self._finish(FAILED, a.reason)
        if s == "user":
            return await self._to_user(a.reason, a.control)
        # failed twice: Guide takes the step
        self._trace(None, cmd, Tier.READ, False, reason=errors.HANDED_TO_GUIDE, outcome="handed_to_guide")
        line = a.line or errors.line(errors.HANDED_TO_GUIDE)
        await self.host.hand_to_guide(a.control, line)
        return self._finish(TO_GUIDE, errors.HANDED_TO_GUIDE, a.line)

    # -- check, act, verify ------------------------------------------------------------------------------------------
    async def _attempt(self, cmd: Command, min_tier: Tier, obs: Observation, t_start: float,
                       reply: Optional[DecideReply], tag: str, confirmed: bool = False,
                       check_result: bool = True, target=None) -> _Attempt:
        ctl = obs.control(cmd.ref) if cmd.ref is not None else None
        verdict = tiers.check(cmd, obs, self.scope, min_tier=min_tier, visited=frozenset(self.visited),
                              in_box=await self._key_in_a_box(cmd, obs))
        tier = verdict.tier
        called = reply is not None
        if not tag:
            self._step_tier = tier  # the step's own tier (F235), not a second way's

        if tier == Tier.NEVER:
            self._trace(t_start, cmd, tier, called, reply=reply, reason=verdict.reason_code, outcome="refused")
            self.history.append(history_line(self.n, redacted(cmd), f"refused ({verdict.reason_code})"))
            if verdict.reason_code in errors.TO_USER:
                return _Attempt("user", verdict.reason_code, ctl)
            if verdict.reason_code == errors.DOMAIN_LIMIT:
                return _Attempt("limit", errors.DOMAIN_LIMIT)
            self._bad += 1
            if self._bad >= MAX_BAD_REPLIES:
                return _Attempt("fatal", verdict.reason_code, ctl)
            return _Attempt("refused", verdict.reason_code, ctl)

        if tier == Tier.ASK and not confirmed:
            ok = await self.host.confirm(verdict.card_text, source=verdict.source.value)
            if self._stopped():
                return _Attempt("stop")
            if not ok:
                self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.DECLINED, outcome="declined")
                return _Attempt("declined", errors.DECLINED, ctl)
            self._approve(cmd, verdict, ctl)
            self._confirmed_now = True

        if cmd.kind.value not in profiles.tools_of(profiles.AUTOPILOT.name):
            # the gate's first row (not_in_profile), as defence in depth: a kind outside the profile's tools never
            # reaches a driver. Tiers, scope and cards are Check's (tiers.py), above.
            return self._unsupported(cmd, t_start, reply, ctl, tier)

        if self._stopped():
            return _Attempt("stop")
        if self.driver.pause_requested():
            return _Attempt("paused", errors.PAUSED)
        old_value = ctl.value if (ctl is not None and cmd.kind in (CommandKind.TYPE, CommandKind.SELECT)
                                  and not ctl.secure) else None
        if self._confirmed_now and not tag:
            # F238: the user's yes on Check's card is the trust gate's confirmation for this one command
            hook = getattr(self.driver, "confirm_next", None) or getattr(getattr(self.driver, "gate", None),
                                                                         "confirm_next", None)
            if callable(hook):
                hook(cmd)
        t_act = self.clock()
        sent = cmd
        if cmd.kind == CommandKind.TYPE and self.scope.profile_field(cmd.text):
            # F239: the saved value goes in here, after Check allowed the field (approved on the plan card)
            fr = self.profile.fill(cmd, ctl) if self.profile is not None else None
            if fr is None or fr.command is None:
                code = fr.reason if fr is not None and fr.reason else errors.VALUE_NOT_ALLOWED
                self._trace(t_start, cmd, tier, called, reply=reply, reason=code, outcome="refused")
                self.history.append(history_line(self.n, redacted(cmd), f"refused ({code})"))
                if code in errors.TO_USER:
                    return _Attempt("user", code, ctl)
                return _Attempt("refused", code, ctl)
            sent = fr.command
            if self._confirmed_now and not tag:  # F238's one-step confirmation names the command actually sent
                hook = getattr(self.driver, "confirm_next", None) or getattr(getattr(self.driver, "gate", None),
                                                                             "confirm_next", None)
                if callable(hook):
                    hook(sent)
        res = await self._call(self.driver.act(sent))
        if res is _TIMEOUT:
            self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.STEP_TIMEOUT, outcome="timeout")
            return _Attempt("timeout", errors.STEP_TIMEOUT, ctl)
        ms = round((self.clock() - t_act) * 1000) if res.ms == 0 else res.ms

        if not res.ok:
            code = res.reason
            if code == errors.STOPPED:
                self._stop = True
                self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.STOPPED, outcome="stopped", ms=ms)
                return _Attempt("stop", errors.STOPPED)
            if code == errors.PAUSED:
                self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.PAUSED, outcome="paused", ms=ms)
                return _Attempt("paused", errors.PAUSED)
            if code == errors.STEP_TIMEOUT:  # Z3: the driver's own step ran out of time (a wait that never showed)
                self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.STEP_TIMEOUT, outcome="timeout",
                            ms=ms)
                return _Attempt("timeout", errors.STEP_TIMEOUT, ctl)
            if code == errors.DECLINED:  # F237: the user's no on the trust gate's own card (the lane's act())
                self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.DECLINED, outcome="declined", ms=ms)
                return _Attempt("declined", errors.DECLINED, ctl)
            if code in errors.TO_USER:
                self._trace(t_start, cmd, tier, called, reply=reply, reason=code, outcome="handed_to_user", ms=ms)
                return _Attempt("user", code, ctl)
            if code == errors.NOT_SUPPORTED and cmd.kind not in DRIVER_KINDS:
                # F268: the lane can't do this kind of command at all: back to the model once. A kind the driver does
                # (click, key, back …) that it couldn't do on this control keeps the no-retry hand-over (Z1).
                return self._unsupported(cmd, t_start, reply, ctl, tier)
            self._trace(t_start, cmd, tier, called, reply=reply, reason=code or errors.NOTHING_CHANGED,
                        outcome="failed", ms=ms)
            self.history.append(history_line(self.n, redacted(cmd), f"failed ({code or 'unknown'})"))
            return _Attempt("failed", code, ctl)

        outcome = "done"
        if cmd.kind in VERIFY_KINDS:
            # A focusing click (check_result False) may change nothing; anything else it can't explain still stops.
            fine = ("done",) if check_result else ("done", "failed")
            t_ver = self.clock()
            after = await self._call(self.driver.observe())
            if after is _TIMEOUT:
                return _Attempt("timeout", errors.STEP_TIMEOUT, ctl)
            # `target`: the control a key press is meant to press (it names none), so the check can still tell.
            outcome = await self._verified(sent, obs, after, res, ctl or target)  # F239: the filled value
            if outcome == "unsure":  # F225: one more look, never another action
                after = await self._call(self.driver.observe())
                if after is _TIMEOUT:
                    return _Attempt("timeout", errors.STEP_TIMEOUT, ctl)
                outcome = await self._verified(sent, obs, after, res, ctl or target)  # F239: the filled value
                if outcome not in fine:
                    outcome = "unsure"
            if outcome == "unsure" and cmd.kind in LOOK_KINDS:  # R9.2: tier 1, nothing to undo: carry on
                self._trace(t_start, cmd, tier, called, reply=reply, reason=VERIFY_UNKNOWN, outcome="unverified_go_on",
                            ms=ms)
                self.history.append(history_line(self.n, redacted(cmd), "couldn't tell whether it moved; look again"))
                return _Attempt("done", "", ctl or target)
            if outcome == "unsure":
                detail = verify_mod.typed_detail(sent, ctl or target, after) if cmd.kind == CommandKind.TYPE else ""
                self._trace(t_start, cmd, tier, called, reply=reply, reason=VERIFY_UNKNOWN, outcome="unverified", ms=ms,
                            detail=detail)
                self.history.append(history_line(self.n, redacted(cmd), "couldn't tell whether it worked"))
                self._record_done(cmd, ctl, obs, old_value)  # it was sent: listed, and a typed field can be undone
                return _Attempt("unverified", VERIFY_UNKNOWN, ctl or target)
            if not check_result:
                outcome = "done"
            self._ours = detect.dialog_keys(after) if outcome != "failed" else self._ours
            lands = tiers.check_where(after, self.scope, frozenset(self.visited)) if cmd.kind != CommandKind.OPEN_URL \
                else None
            if lands is not None and lands.tier == Tier.NEVER:
                self._trace(t_start, cmd, tier, called, reply=reply, reason=lands.reason_code, outcome="limit",
                            ms=ms)
                return _Attempt("limit", lands.reason_code)
        if outcome == "failed":
            self._trace(t_start, cmd, tier, called, reply=reply, reason=errors.NOTHING_CHANGED,
                        outcome=f"failed{tag}", ms=ms)
            self.history.append(history_line(self.n, redacted(cmd), "nothing changed"))
            return _Attempt("failed", errors.NOTHING_CHANGED, ctl)
        if cmd.kind in VERIFY_KINDS and outcome == "done":
            self._phase["verify"] = round((self.clock() - t_ver) * 1000)
            if not tag:
                self._fresh = (after, self.clock())  # H3: the next step starts from this look
        self._trace(t_start, cmd, tier, called, reply=reply, outcome=f"{outcome}{tag}", ms=ms)
        self.history.append(history_line(self.n, redacted(cmd), outcome))
        self._record_done(cmd, ctl, obs, old_value)
        return _Attempt(outcome, "", ctl)

    async def _verified(self, cmd: Command, before: Observation, after: Observation, res: ActResult, target) -> str:
        """"done", "failed" or "unsure". An error, or any other answer, is "unsure": never done."""
        try:
            outcome = self.verify(cmd, before, after, res, target=target, look_again=self.driver.observe)
            if inspect.isawaitable(outcome):
                outcome = await outcome
        except Exception as e:  # noqa: BLE001
            log.warning("autopilot verify failed: %s", type(e).__name__)
            return "unsure"
        return outcome if outcome in ("done", "failed", "unsure") else "unsure"

    def _approve(self, cmd: Command, verdict: Verdict, ctl: Optional[Control] = None) -> None:
        """The user's yes on a card grows the scope, for what the card asked about and nothing more: the loop's own
        scope, and (F236) the task's, so the gate in act() doesn't ask a second time for this same step."""
        self._approve_for_gate(cmd, ctl)
        if verdict.reason_code == errors.NEW_DOMAIN and cmd.url:
            self.scope = self.scope.with_site(cmd.url)
            self._seed_gate_scope({scope_mod.site_of(cmd.url)}, approved=True)
            self._note("approval", "A new site was confirmed", source="user", site=scope_mod.site_of(cmd.url))
        elif verdict.reason_code == errors.FROM_PAGE and cmd.kind in (CommandKind.TYPE, CommandKind.SELECT):
            self.scope = self.scope.with_value(cmd.text)

    def _seed_gate_scope(self, sites, approved: bool = False) -> None:
        """F237: the sites the user's words name (and the page the task starts on) are where this task clicks, types
        and opens pages. The task's scope says so for the trust gate in act(), so an ordinary step there passes the gate
        as it passes Check. Only rules about those sites, from the user (their words; or `approved`: their yes on a
        card naming a new site). The gate's other rows (irreversible always asks, traced, not in the profile) still
        come first."""
        seed_gate_scope(self.rec, sites, approved=approved)

    def _seed_gate_app(self, app: str) -> None:
        """Z3: the desktop twin of _seed_gate_scope. The app the task starts in (the window the driver drives) is where
        its clicks and typing happen: the task's scope says so for the gate (rules "click"/"type" on that app, and the
        task's app when it has none). Irreversible actions still ask (the gate's row 3)."""
        name = (app or "").strip()
        if not name or self.rec is None or not callable(getattr(self.rec, "add_user_rules", None)):
            return
        try:
            self.rec.add_user_rules([tasks_mod.ScopeRule("click", name), tasks_mod.ScopeRule("type", name)])
            if not getattr(self.rec, "app", ""):
                self.rec.app = name
        except Exception:
            log.exception("task scope seed failed")

    def _approve_for_gate(self, cmd: Command, ctl: Optional[Control]) -> None:
        """F236: one narrow rule in the task's scope (tasks.widen_scope, with the user's Approval): this gate action on
        this control's or app's name. Never user_asked (F85): the gate still decides every row before scope."""
        widen = getattr(self.rec, "widen_scope", None)
        label = (ctl.name if ctl is not None else "") or (cmd.app if cmd.kind == CommandKind.OPEN_APP else "")
        if not callable(widen) or not label:
            return
        for kind in GATE_KINDS.get(cmd.kind, ()):
            on = gate_scope.approved_on(kind, label)
            if on:
                try:
                    widen(tasks_mod.ScopeRule(gate_scope.APPROVED, on),
                          tasks_mod.Approval(kind, label, "user"))
                except Exception:
                    log.exception("task scope approval failed")

    async def _second_way(self, cmd: Command, min_tier: Tier, obs: Observation, t_start: float,
                          first: _Attempt) -> _Attempt:
        """At most one retry, and only for a click on a plain button or link (F231) that never went through, by another
        route to the same control: clicking it where find() by fingerprint finds it now, or Enter while that button
        holds focus (Enter goes to whatever has focus, so never otherwise). A click that was carried out isn't made
        again when nothing changed (bug 87): a slow page may still act on it. A key the model chose, typed text, a
        choice and every other action are never repeated: the step goes to the user with a plain line."""
        if first.reason in errors.TO_USER:
            return first
        ctl = obs.control(cmd.ref) if cmd.ref is not None else None
        ran = first.reason == errors.NOTHING_CHANGED  # it was carried out and nothing changed
        if cmd.kind != CommandKind.CLICK or self._step_tier >= Tier.ASK or self._confirmed_now:
            # F235: a step the user approved on a card is never repeated (no new click, no Enter, no second card)
            return _Attempt("failed", first.reason, ctl, line=_no_retry_line(cmd, ctl, ran))
        fresh = await self._call(self.driver.observe())
        if fresh is _TIMEOUT:
            return _Attempt("timeout", errors.STEP_TIMEOUT)
        found = None
        if ctl is not None and ctl.fingerprint:
            found = await self._call(self.driver.find(ctl.fingerprint))
            if found is _TIMEOUT:
                return _Attempt("timeout", errors.STEP_TIMEOUT)
        steps: list[Command] = []
        now = fresh.control(cmd.ref) if cmd.ref is not None else None
        if _toggle_like(ctl) or _toggle_like(found):
            moved = found is not None and found.ref != cmd.ref
            if ran or not moved:  # only a control that moved and was never clicked gets its click (F230)
                target = ctl or found
                return _Attempt("failed", first.reason, target, line=_toggle_line(target, ran))
            steps = [Command(CommandKind.CLICK, ref=found.ref)]
        elif ran or not _plain_click_target(ctl):
            return _Attempt("failed", first.reason, ctl or found, line=_no_retry_line(cmd, ctl or found, ran))
        elif found is not None and found.ref != cmd.ref and _plain_click_target(found):
            steps = [Command(CommandKind.CLICK, ref=found.ref)]
        elif _same_control(ctl, obs, fresh, now) and "focused" in now.state and _plain_click_target(now):
            steps = [Command(CommandKind.KEY, key="Enter")]  # lands on this button, nothing else
        else:
            return _Attempt("failed", first.reason, ctl, line=_no_retry_line(cmd, ctl, ran))
        a = first
        for i, c in enumerate(steps):
            o = fresh if i == 0 else await self._call(self.driver.observe())
            if o is _TIMEOUT:
                return _Attempt("timeout", errors.STEP_TIMEOUT)
            a = await self._attempt(c, min_tier if c is cmd else Tier.READ, o, t_start, None, tag=" (2nd way)",
                                    target=ctl, confirmed=self._confirmed_now,
                                    check_result=i == len(steps) - 1)  # a focusing click isn't checked
            if a.status in ("stop", "paused", "declined", "user", "limit", "timeout", "fatal", "unverified"):
                return a
            if a.status == "failed" or a.status == "refused":  # tried twice: the contract's own hand-off line
                return _Attempt("failed", a.reason or errors.NOTHING_CHANGED, a.control or first.control)
        return a

    UNSUPPORTED_LINE = "That command isn't available here: {kind}. Use another command."

    def _unsupported(self, cmd: Command, t_start, reply, ctl, tier=Tier.READ) -> _Attempt:
        """F268: a command this lane can't do (open app, or a driver's not_supported). The first time it goes back to
        the model with a code line in the history; the second time it takes today's hand-over (failed)."""
        self._trace(t_start, cmd, tier, reply is not None, reply=reply, reason=errors.NOT_SUPPORTED, outcome="refused")
        if not self._unsupported_told:
            self._unsupported_told = True
            self.history.append(history_line(self.n, redacted(cmd),
                                             self.UNSUPPORTED_LINE.format(kind=cmd.kind.value)))
            return _Attempt("refused", errors.NOT_SUPPORTED, ctl)
        return _Attempt("failed", errors.NOT_SUPPORTED, ctl)

    # -- hand-offs, ask, pause -------------------------------------------------------------------------------------
    async def _to_user(self, code: str, ctl: Optional[Control], line: str = "") -> Optional[TaskResult]:
        """Straight to the user; never tried, never retried. After their "done" the loop looks again."""
        self._trace(None, "handoff", Tier.NEVER, False, reason=code, outcome="handed_to_user")
        self._note("note", f"Handed to you: {code}", source="model", reason=code)
        ans = await self.host.hand_to_user(code, line or errors.line(code))
        if ans == "stop" or self._stopped():
            self._stop = True
            return self._finish(STOPPED_STATE, errors.STOPPED)
        self.n += 1  # a hand-over counts as a step, so a screen that never clears still ends the task
        return None

    async def _ask(self, cmd: Command, reply: Optional[DecideReply], t_start: float,
                   obs: Optional[Observation] = None) -> Optional[TaskResult]:
        text = cmd.text
        if text == translator.BARE_ASK:  # R5.1: the code's hand-over question names where, by code
            text = f"I need you for this step: {_where_name(obs)}. Done, carry on, or Stop?"
        answer = await self.host.ask(text, cmd.choices)
        if self._stopped():
            return self._finish(STOPPED_STATE, errors.STOPPED)
        self._trace(t_start, cmd, Tier.READ, reply is not None, reply=reply, outcome="asked")
        if answer is None:
            self.history.append(history_line(self.n, redacted(cmd), "no answer"))
            return self._finish(CANCELLED, errors.DECLINED)
        # F250b: the code-written choices mean what they say (never a value to type)
        if answer == translator.STOP_CHOICE:
            self.history.append(history_line(self.n, redacted(cmd), "the user said stop"))
            self._stop = True
            return self._finish(STOPPED_STATE, errors.STOPPED)
        if answer == translator.CARRY_ON:
            self.history.append(history_line(self.n, redacted(cmd), "the user did it; carry on"))
            return None
        # The user's own answer is a value they may have typed: it is confirmed.
        self.scope = self.scope.with_value(answer)
        self.history.append(history_line(self.n, redacted(cmd), "answered (the user's words are now usable)"))
        return None

    async def _paused(self) -> Optional[TaskResult]:
        t = self.clock()
        self._trace(None, "pause", Tier.READ, False, reason=errors.PAUSED, outcome="paused")
        ans = await self.host.wait_carry_on()
        self._paused_s += self.clock() - t
        if ans == "stop" or self._stopped():
            self._stop = True
            return self._finish(STOPPED_STATE, errors.STOPPED)
        if ans == "took_over":
            return self._finish(CANCELLED, errors.USER_TOOK_OVER)
        return None

    async def _bookkeeping(self, obs: Observation) -> Optional[TaskResult]:
        """Sites: the page the task starts on is the user's; a page the task lands on outside the scope asks.
        Desktop (Z3): the app the task starts in is the user's, as the web lane's start page is."""
        if obs.lane == Lane.DESKTOP and obs.where and not self._desktop_seeded:
            self._desktop_seeded = True
            self._seed_gate_app(obs.where)
        if obs.lane != Lane.WEB or not obs.where:
            return None
        site = scope_mod.site_of(obs.where)
        if not self.visited:
            self.scope = self.scope.with_start_page(obs.where)
            self._seed_gate_scope({site})
        v = tiers.check_where(obs, self.scope, frozenset(self.visited))
        if v is not None:
            if v.tier == Tier.NEVER:
                self._trace(None, "site", Tier.NEVER, False, reason=v.reason_code, outcome="limit")
                return self._finish(LIMIT, v.reason_code)
            if not await self.host.confirm(v.card_text, source="user"):
                self._trace(None, "site", Tier.ASK, False, reason=errors.DECLINED, outcome="declined")
                return self._finish(CANCELLED, errors.DECLINED)
            self.scope = self.scope.with_site(obs.where)
        if site and site not in self.visited:
            self.visited.add(site)
            self._note("note", "Visited a site", source="model", site=site)
        return None

    # -- helpers -------------------------------------------------------------------------------------------------
    async def _call(self, awaitable):
        """One driver call under the step's time limit."""
        try:
            return await asyncio.wait_for(awaitable, timeout=self.limits.step_seconds)
        except asyncio.TimeoutError:
            return _TIMEOUT

    async def _key_in_a_box(self, cmd: Command, obs: Observation) -> Optional[bool]:
        """Bug 68: a Delete key edits in a text box and may delete anywhere else. The driver reads where the keyboard is;
        where it can't and the look shows no focus either, the box just typed in still has it."""
        if cmd.kind != CommandKind.KEY or cmd.key not in losses.DELETE_KEYS:
            return None
        read = getattr(self.driver, "typing_in", None)
        at = await self._call(read()) if callable(read) else None
        if isinstance(at, dict):
            return bool(at["box"] or at["secure"])
        return True if self._typing and not any("focused" in c.state for c in obs.controls) else None

    def _record_done(self, cmd: Command, ctl: Optional[Control], obs: Observation, old_value: Optional[str]) -> None:
        """"What Oculiz did": one line by code (control name and site, never a typed value), undo where there is one."""
        if cmd.kind != CommandKind.WAIT_FOR and cmd.key not in losses.DELETE_KEYS:
            self._typing = cmd.kind == CommandKind.TYPE
        host = scope_mod.site_of(obs.where) or obs.where
        name = tiers._control_name(ctl)
        line = {
            CommandKind.CLICK: f'Clicked "{name}"' if name else "Clicked a button",
            CommandKind.TYPE: f'Typed in "{name}"' if name else "Typed in a field",
            CommandKind.SELECT: f'Chose an option in "{name}"' if name else "Chose an option",
            CommandKind.KEY: f"Pressed {cmd.key}",
            CommandKind.OPEN_URL: f"Opened {scope_mod.site_of(cmd.url)}",
            CommandKind.OPEN_APP: f"Opened {cmd.app[:40]}",
            CommandKind.BACK: "Went back a page",
        }.get(cmd.kind)
        if line is None or cmd.kind in (CommandKind.SCROLL, CommandKind.WAIT_FOR):
            return
        if host and cmd.kind in (CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT):
            line += f" on {host}"
        if cmd.kind == CommandKind.TYPE and ctl is not None and not ctl.secure and ctl.fingerprint:
            self.undo_stack.append(_Undo(dict(ctl.fingerprint), old_value or "", name))
        if self.did is not None:
            try:
                self.did.add(line, verb=cmd.kind.value, task_id=getattr(self.rec, "id", "") or "")
            except Exception:
                log.exception("what-oculiz-did entry failed")
        self._note("step", line, source="model", n=self.n)

    async def undo_last(self) -> bool:
        """Clear the newest field this task typed (back to the value it had). In memory only; never a secure field."""
        if not self.undo_stack:
            return False
        u = self.undo_stack.pop()
        c = await self.driver.find(u.fingerprint)
        if c is None or c.secure:
            return False
        res = await self.driver.act(Command(CommandKind.TYPE, ref=c.ref, text=u.old_value))
        return bool(res.ok)

    async def undo_all(self) -> int:
        n = 0
        while self.undo_stack:
            if await self.undo_last():
                n += 1
        return n

    def _finish(self, state: str, reason: str, line: str = "") -> TaskResult:
        line = line or (errors.line(reason) if reason else "")
        if self.profile is not None:
            try:
                self.profile.end()  # F239: the approval ends with the task
            except Exception:
                log.exception("profile approval end failed")
        if self.rec is not None and state != OFF:
            try:
                self.rec.end("done" if state == DONE else "cancelled", reason or state)
            except Exception:
                log.exception("task end failed")
        return TaskResult(state, reason, line, self.n)

    def _trace(self, t_start: Optional[float], cmd, tier: Tier, called: bool, *, reply: Optional[DecideReply] = None,
               reason: str = "", outcome: str = "", ms: Optional[int] = None, detail: str = "") -> None:
        """One `autopilot` trace step: the redacted command, tier, model_called, tokens, cost, ms and `reason`
        (the code of a refused, stopped or handed-over step). Never typed text, page text or profile values."""
        if self.trace is None:
            return
        command = cmd if isinstance(cmd, str) else redacted(cmd)
        if ms is None:
            ms = round((self.clock() - t_start) * 1000) if t_start is not None else 0
        rec = {"n": self.n, "command": command, "tier": tier.name.lower(), "model_called": bool(called),
               "tokens": (reply.tokens if reply is not None else None),
               "cost": (reply.cost if reply is not None else None), "ms": ms, "reason": reason, "outcome": outcome}
        if detail:
            rec["detail"] = detail  # PR C: a code only (verify.typed_detail), never a value
        if self._phase:
            rec["phases"] = dict(self._phase)  # H3: ms per phase (observe, decide, verify; reused, chained); no words
        try:
            self.trace.step(rec)
        except Exception:
            log.exception("trace failed")
        self._debug_step(cmd, tier, reason, outcome, rec.get("phases"))

    def _debug_step(self, cmd, tier: Tier, reason: str, outcome: str, phases) -> None:
        """PR I: the step in full for the debug trace: the command's text and the control as seen (a secure field's
        value is never written: debug_trace.step)."""
        try:
            from .. import debug_trace

            if not debug_trace.enabled():
                return
            from .decide import full_text

            text = cmd if isinstance(cmd, str) else full_text(cmd)
            target = None
            obs = getattr(self, "_debug_obs", None)
            if not isinstance(cmd, str) and cmd.ref is not None and obs is not None:
                c = obs.control(cmd.ref)
                if c is not None:
                    target = {"role": c.role, "name": c.name, "value": getattr(c, "value", None),
                              "secure": bool(getattr(c, "secure", False))}
            gate = getattr(getattr(self.driver, "gate", None), "last_row", None)
            debug_trace.step(n=self.n, command=text, target=target, tier=tier.name.lower(), gate=gate,
                             result=outcome, reason=reason, phases=phases)
        except Exception:
            log.debug("debug trace step failed", exc_info=True)


_TIMEOUT = object()


def seed_gate_scope(rec, sites, approved: bool = False) -> None:
    """F237: the task's scope gets click/type/open rules on these sites (the user's words' sites, or, `approved`, one
    their yes on a card named). The loop seeds them when it starts; PR C: the own-browser factory seeds the words'
    sites the same way before its first open, which comes before the loop. Never user_asked: the gate's other rows
    (irreversible, carries data, traced, not in the profile) still come first."""
    rules = [tasks_mod.ScopeRule(a, s) for s in sorted(x for x in sites if x) for a in ("click", "type", "open")]
    if not rules or rec is None:
        return
    try:
        if approved and callable(getattr(rec, "widen_scope", None)):
            for r in rules:
                rec.widen_scope(r, tasks_mod.Approval("open_url", r.on, "user"))
        else:  # the request's words: a suggestion pill's hold for its own request only (tasks.add_word_rules)
            add = getattr(rec, "add_word_rules", None) or getattr(rec, "add_user_rules", None)
            if callable(add):
                add(rules)
    except Exception:
        log.exception("task scope seed failed")


def _setting_on() -> bool:
    from ... import settings

    fn = getattr(settings, "autopilot_enabled", None)
    return bool(fn and fn())


def _where_name(obs: Optional[Observation]) -> str:
    """R5.1: where the user is needed, for the code-written hand-over question: the page's host (code-read, never the
    page's words), else the window's title cut short (an app), else "this page"."""
    from urllib.parse import urlsplit

    where = (getattr(obs, "where", "") or "").strip()
    host = urlsplit(where).hostname if "://" in where else ""
    if host:
        return host
    title = " ".join((getattr(obs, "title", "") or where).split())[:60]
    return title or "this page"
