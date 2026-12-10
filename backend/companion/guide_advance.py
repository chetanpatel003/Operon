"""F120: what a Guide plan knows about each step, so the next step can be drawn without a model call.

A plan step is the sentence the user sees. It may also carry (all optional, so an old plan of plain strings runs as
it always did):

    {"step": "Click PivotTable",        the sentence (also accepted as "text")
     "name": "PivotTable",              the name of the control to click, as the app shows it
     "expected_change": "window_opened",  what the click should do to the screen (EXPECTED_CHANGES)
     "match": "Create PivotTable",      a window title or control name that shows the change happened
     "say": "Pick where it goes."}      the short line to say when this step comes up

Only the sentence is required. `normalize` turns whatever the model wrote into (sentences, meta): the sentences are
the plan as it has always been (g.plan); meta is a parallel list of dicts (or None for a plain step) that nothing
but the instant-advance path reads."""

from __future__ import annotations

# What the user's click should do to the screen. "none" and "value_changed" stay in the same window; the rest
# change what is on screen, so the next control can't be drawn until the screen has changed.
EXPECTED_CHANGES = ("window_opened", "focus_changed", "value_changed", "control_appeared", "control_disappeared",
                    "page_changed", "none")
SAME_WINDOW = frozenset({"none", "value_changed"})
MAX_STEPS = 12
STEP_CHARS = 90


def _text(v, limit: int) -> str:
    return "" if v is None else " ".join(str(v).split())[:limit]


def expected_change(v) -> str:
    """One of EXPECTED_CHANGES, or "" when the model gave nothing usable (then nothing is assumed)."""
    s = _text(v, 40).lower().replace("-", "_").replace(" ", "_")
    return s if s in EXPECTED_CHANGES else ""


def normalize(steps) -> tuple[list[str], list[dict | None]]:
    """The plan's steps as the model wrote them (strings and/or objects) -> (sentences, meta), same length."""
    if isinstance(steps, (str, dict)):
        steps = [steps]
    if not isinstance(steps, (list, tuple)):
        return [], []
    texts: list[str] = []
    metas: list[dict | None] = []
    for raw in steps:
        meta: dict | None = None
        if isinstance(raw, dict):
            text = _text(raw.get("step") or raw.get("text"), STEP_CHARS)
            m = {"name": _text(raw.get("name"), 80), "expected_change": expected_change(raw.get("expected_change")),
                 "match": _text(raw.get("match"), 80), "say": _text(raw.get("say"), 140)}
            m = {k: v for k, v in m.items() if v}
            meta = m or None
        else:
            text = _text(raw, STEP_CHARS)
        if not text:
            continue
        texts.append(text)
        metas.append(meta)
        if len(texts) >= MAX_STEPS:
            break
    return texts, metas


def meta_for(g, n: int) -> dict | None:
    """What the plan says about step n (1-based), or None."""
    metas = getattr(g, "plan_meta", None) or []
    return metas[n - 1] if 0 < n <= len(metas) else None


def stays_in_window(meta: dict | None) -> bool:
    """True when the step's click leaves the screen where it is (so the next ring can be drawn at once)."""
    return bool(meta) and meta.get("expected_change", "") in SAME_WINDOW


def remember_target(g, n: int, fp: dict | None, name: str, screen) -> None:
    """When step n's ring is drawn: keep its fingerprint, name and last known box with the step, so the same step
    can be found again later by fingerprint (never by the box alone). Makes the step's meta if the plan had none."""
    if not (0 < n <= len(getattr(g, "plan", None) or [])) or fp is None:
        return
    metas = g.plan_meta
    while len(metas) < n:
        metas.append(None)
    meta = dict(metas[n - 1] or {})
    box = [float(v) for v in screen] if isinstance(screen, (list, tuple)) and len(screen) == 4 else None
    meta["target"] = {"fingerprint": fp, "name": _text(name, 80), "box": box}  # box: last known, screen points
    metas[n - 1] = meta


# -- the instant path (F120 step c) ---------------------------------------------------------------------------
import asyncio  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
from dataclasses import dataclass  # noqa: E402

# The one switch. False: every click takes today's full turn (settle, screenshot, check, find, maybe the model).
INSTANT = True
CAP_S = 0.45             # a screen-changing step waits this long for the watch to report the change, then looks
                         # (today's fixed settle, so a step with no event is never slower than before)
CAP_LONG_S = 0.8         # ...and only if that look doesn't find the next control, waits up to this long in all, once more
POLL_S = 0.02
SAME_WINDOW_MAX_AGE_S = 120.0  # the remembered screen is trusted for a same-window step this long
# Typed or spoken, alone: the same as pressing Done on the step.
ADVANCE_WORDS = re.compile(r"^\W*(?:continue|next|next step|done|go on|carry on|i(?:'ve|'m| have| am)? done(?: it| that)?)\W*$",
                           re.I)
VALUE_KINDS = frozenset({"checkbox", "radiobutton", "radio", "switch", "toggle", "togglebutton", "slider",
                         "checkmenuitem"})


@dataclass
class Look:
    """What the last drawn step's screen looked like: its controls and the shot's geometry, never its pixels."""
    shot: object
    controls: list
    at: float


@dataclass
class Instant:
    """This turn takes the instant path. same_window: the click leaves the screen as it is, so the next ring is
    drawn from the remembered controls with no new look. Otherwise it waits for the screen to change first."""
    same_window: bool
    expected: str
    cached: bool = False
    check: object = None    # the step just done: its before-look and watch (detached so the next step's start() leaves it)
    n: int = 0              # the step just done, and what the walkthrough held before the next one was drawn
    target: object = None
    target_fp: object = None
    steps_len: int = 0
    cap: float = CAP_S      # how long this look waits for the watch
    waited: str = ""        # what the wait ended on: event, cap or none
    retried: bool = False
    structured: bool = False  # the plan came in the object form: only then does a miss earn the longer wait
    repeats: int = 0          # g.repeats before the next ring was drawn: drawing step n+1 resets it, revert() gives it back


def remember_look(g, shot, controls) -> None:
    """The screen of the step just drawn, kept as controls + geometry only (no screenshot is kept)."""
    if g is None or shot is None or not controls:
        return
    from .platform.base import Shot

    geom = Shot("", shot.w, shot.h, shot.monitor, taken_at=getattr(shot, "taken_at", time.time()))
    g.look = Look(geom, [dict(c) for c in controls], time.time())


def value_control(ctl: dict | None) -> bool:
    """A control whose click changes its own value and nothing else: its kind says so, or (F120b) it is a Windows
    toggle switch, which UI Automation reports as a button with the Toggle pattern (state "on" while it is on; an
    off switch can't be told from a button here, so it stays unknown)."""
    c = ctl or {}
    kind = str(c.get("kind") or "").lower()
    return kind in VALUE_KINDS or (kind in ("button", "splitbutton") and "on" in (c.get("state") or []))


def derive_expected(g, n: int, ctl: dict | None) -> None:
    """The step's expected change from the control it was drawn on, when the model gave none: a checkbox, radio
    button, switch or slider changes its own value and nothing else. Anything else stays unknown (the next ring then
    waits for the screen to change)."""
    if not value_control(ctl) or not (0 < n <= len(getattr(g, "plan", None) or [])):
        return
    metas = g.plan_meta
    while len(metas) < n:
        metas.append(None)
    meta = dict(metas[n - 1] or {})
    if not meta.get("expected_change"):
        meta["expected_change"] = "value_changed"
        metas[n - 1] = meta


def advance_words(text: str | None) -> bool:
    return bool(text) and len(text) <= 30 and bool(ADVANCE_WORDS.match(text))


def plan_instant(turn, g) -> Instant | None:
    """Whether this Guide turn can take the instant path (a click on the ring, Done, or "continue/next/done"):
    the plan has a next step, and nothing in the click asks for a look (off the ring, scrolled, away, "Do it for me")."""
    if not INSTANT or g is None or turn is None:
        return None
    if (turn.present or turn.do_it or not turn.continue_guide or turn.sg is not None or turn.skill_script is not None
            or getattr(g, "skill", None) or g.handed_step is not None):
        return None
    plan = g.plan or []
    if not plan or not g.current or g.current >= len(plan) or g.target is None or getattr(g, "look", None) is None:
        return None
    c = turn.clicked
    if c is not None and (c.get("away") or c.get("scrolled") or c.get("another_way") or not c.get("on_target")):
        return None
    expected = (meta_for(g, g.current) or {}).get("expected_change", "")
    fresh = time.time() - g.look.at <= SAME_WINDOW_MAX_AGE_S
    return Instant(same_window=expected in SAME_WINDOW and fresh, expected=expected or "unknown", cap=CAP_S,
                   n=g.current, target=g.target, target_fp=g.target_fp, steps_len=len(g.steps),
                   structured=bool(getattr(g, "plan_structured", False)), repeats=getattr(g, "repeats", 0))


async def wait_for_change(g, cap: float | None = None) -> str:
    """Wait for the step's watch to report the screen changing (a window opened, the focus moved, a value changed),
    at most `cap` seconds. "event", "cap", or "none" (nothing is watching, so there is nothing to wait for)."""
    c = getattr(g, "step_check", None)
    if c is None or c.stop is None:
        return "none"
    end = time.monotonic() + (CAP_S if cap is None else cap)
    while not c.seen:
        if time.monotonic() >= end:
            return "cap"
        await asyncio.sleep(POLL_S)
    return "event"


# -- the check after an instant draw (F120 step d) ----------------------------------------------------------------------
VERIFY_S = 1.5   # how long the check may take, from the click: past this it says nothing and trusts the ring
LOADING_WAIT_S = 0.5  # a step whose first look shows no change: wait this long for the watch, then look once more
TRY_AGAIN = "That didn't seem to work. Try again."
LOOK_AGAIN = "Let me look again."  # step e: the one line before the model, the last resort, is asked
MATCHED, RETRY, AWAY = "matched", "retry", "away"


async def verify(turn, host, inst) -> str:
    """The step the user just did, checked by rule with no model while the next line is spoken (phase 6's check,
    guide_check.verdict, F24):

    * matched: it took, or can't be told: silent;
    * still loading (nothing seen yet): wait for the watch up to the time left, then look once more;
    * retry: nothing changed and the same app is in front: the same step comes back with TRY_AGAIN;
    * away: nothing changed and another app is in front: the carry-on / go-back card.
    A step that expects no change (expected_change none) isn't checked."""
    import types

    from . import guide_check, escalate

    old = inst.check
    t0 = time.monotonic()
    try:
        if old is None or inst.expected == "none" or turn.cancel.is_set():
            turn.tr.step("verify", {}, "skipped")  # nothing was expected to change, or nothing is being watched
            return MATCHED
        shim = types.SimpleNamespace(step_check=old, target_fp=inst.target_fp, handed_step=None)

        async def once():
            return await asyncio.to_thread(guide_check.verdict, shim, host, turn.prep, turn.clicked, True)

        async def run() -> str:
            res = await once()
            if res is not None and res.result == escalate.FAILED and not old.seen:
                left = min(LOADING_WAIT_S, VERIFY_S - (time.monotonic() - t0))
                if left > 0.05:
                    await _until(lambda: bool(old.seen), left)  # still loading? give it a moment
                    res = await once()
            if res is None or res.result != escalate.FAILED:
                return MATCHED
            guided = ""
            g = host.state.guide
            if g is not None and g.app:
                from .. import apps as apps_mod

                guided = apps_mod.canonical(g.app)
            front = await asyncio.to_thread(host.front_window)
            from . import loop as loop_mod

            now = loop_mod._app_of(front)
            return AWAY if guided and now and now != guided else RETRY

        try:
            outcome = await asyncio.wait_for(run(), VERIFY_S)
        except asyncio.TimeoutError:
            outcome = MATCHED
        turn.tr.click_timing(verify_ms=round((time.monotonic() - t0) * 1000))
        turn.tr.step("verify", {"ms": round((time.monotonic() - t0) * 1000)}, outcome)
        return outcome
    finally:
        if old is not None and old.stop is not None:
            try:
                old.stop()  # the watch on the step just done
            except Exception:  # noqa: BLE001
                pass
            old.stop = None


async def _until(cond, cap: float) -> bool:
    end = time.monotonic() + cap
    while not cond():
        if time.monotonic() >= end:
            return False
        await asyncio.sleep(POLL_S)
    return True


def revert(g, inst) -> None:
    """Back to the step the user did (the check says it didn't take, or they went elsewhere): the walkthrough is on
    that step again, with its own look and watch, so the ordinary turn can find it by fingerprint."""
    from . import guide_check

    guide_check.stop(g)               # the next step's check, which has nothing to check yet
    g.step_check = inst.check
    g.current = inst.n
    g.repeats = inst.repeats  # drawing the next step reset the count of times this one came back; the redraw adds one
    del g.steps[inst.steps_len:]
    g.target, g.target_fp = inst.target, inst.target_fp
