"""Escalation (phase 5): what happens when a step gets stuck.

Step (a), the check before any retry. After an action, a fresh look at the
screen (within CHECK_WITHIN_S) says whether it took effect:

    done     the expected change appeared: the target changed state, a new
             window, sheet or popover appeared or the front window changed
             (our own action's result, never "unexpected"), the field holds
             the value, or focus moved onto the target (a field)
    failed   nothing changed, and the target is still there and enabled
    unsure   anything else: other things changed, the target is gone, an
             alert appeared, or the screen couldn't be read

Only failed may retry. Unsure goes straight to the user and is never
retried, so a click that worked is never repeated.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .platform import fingerprint
from .readback import letters as _letters

DONE, FAILED, UNSURE = "done", "failed", "unsure"
CHECK_WITHIN_S = 1.5
POLL_AT = (0.2, 0.5, 1.0, 1.5)  # seconds after the action
# A link: the old page stays on screen until the next one arrives, often past 1.5 s (live, 22 Dec: an Amazon result
# was judged "nothing changed" at 1.7 s and handed over). It waits up to 4 s, and the page changing is its result.
LINK_WITHIN_S = 4.0
LINK_POLL_AT = (2.0, 2.5, 3.0, 4.0)
# Focus landing on the target is the click's result only for a field (clicking
# a box to type in it); a button or radio that got focus wasn't pressed.
FOCUS_KINDS = ("edit", "combobox")


@dataclass
class Look:
    """One look at the screen, for the check: the controls of the windows the
    step is in, the ids of every window and popup there, the front window,
    and the element with keyboard focus."""
    controls: list[dict] = field(default_factory=list)
    windows: tuple = ()
    front: int = 0
    focused: dict | None = None
    ok: bool = True  # False: the screen couldn't be read


@dataclass
class Check:
    result: str          # done, failed or unsure
    reason: str          # a code: window, sheet, dialog_closed, state, value, focus, no_change, other_change, target_gone,
                         # disabled, alert, unreadable
    ms: int = 0
    after: Look | None = None  # the last look (what our action opened, for sensitive.py)


def _sig(c: dict) -> tuple:
    r = c.get("rect") or [0, 0, 0, 0]
    return (c.get("kind", ""), c.get("name", ""), tuple(sorted(c.get("state") or ())), bool(c.get("enabled", True)),
            c.get("value"), tuple(round(v / 4) for v in r), c.get("dialog") or "")


def _hit(fp: dict | None, controls: list[dict]) -> dict | None:
    got = fingerprint.find(fp, controls) if fp else None
    return got[0] if got else None


def _words(text: str) -> str:
    """Text as one line: an editor keeps its own line ends, and its own idea of spaces at them."""
    return " ".join(text.split())


def _same(a: dict | None, b: dict | None) -> bool:
    if not a or not b:
        return False
    return (a.get("kind"), a.get("name"), [round(v) for v in a.get("rect") or []]) == \
        (b.get("kind"), b.get("name"), [round(v) for v in b.get("rect") or []])


def _in_box(focused: dict | None, box: dict) -> bool:
    """Is the keyboard's focus in this control? The same kind in the same place; its name may be read another way there
    (a box with no label is named by what is typed in it)."""
    if not focused or focused.get("kind") != box.get("kind"):
        return False
    a, b = focused.get("rect"), box.get("rect")
    return _same(focused, box) or bool(a and b and all(abs(p - q) <= 4 for p, q in zip(a, b)))


def judge(before: Look, after: Look, fp: dict | None, kind: str, value: str | None = None,
          value_now: str | None = None) -> Check:
    """done, failed or unsure for one action (see the module's notes)."""
    if not after.ok or (before.controls and not after.controls):
        return Check(UNSURE, "unreadable")
    sigs_before = {_sig(c) for c in before.controls}
    new = [c for c in after.controls if _sig(c) not in sigs_before]
    if any(c.get("dialog") == "alert" for c in new):
        return Check(UNSURE, "alert")  # an alert is never our action's result (sensitive.py decides what it is)
    if after.front != before.front or set(after.windows) - set(before.windows):
        return Check(DONE, "window")  # our action opened it
    if any(c.get("dialog") in ("sheet", "dialog", "popover") for c in new):
        return Check(DONE, "sheet")
    hb, ha = _hit(fp, before.controls), _hit(fp, after.controls)
    if hb is not None and hb.get("dialog") in ("sheet", "dialog", "popover") and ha is None \
            and not any(c.get("dialog") == hb.get("dialog") for c in after.controls):
        return Check(DONE, "dialog_closed")  # a button in a sheet closed it: our action's result
    if kind in ("set_value", "type") and value and value_now and hb is not None and hb.get("page") \
            and _words(value) in _words(value_now):
        return Check(DONE, "value")  # a writing page: the text is in it, with whatever was there before
    if kind in ("set_value", "type") and value is not None and value_now is not None and (
            value_now == value or (_letters(value) and _letters(value_now).startswith(_letters(value))
                                   and str((hb or {}).get("value") or "") != value_now)):
        return Check(DONE, "value")  # the box may format the words, or finish them itself
    if ha is not None and hb is not None and (
            tuple(sorted(ha.get("state") or ())) != tuple(sorted(hb.get("state") or ()))
            or ha.get("value") != hb.get("value")):
        return Check(DONE, "state")
    if after.focused and ha is not None and _in_box(after.focused, ha) and ha.get("kind") in FOCUS_KINDS \
            and (not _in_box(before.focused, ha)
                 or (kind == "click" and (ha.get("kind") == "edit" or after.focused.get("editable")))):
        return Check(DONE, "focus")  # a click into a box that already had the cursor is done too
    if ha is None:
        return Check(UNSURE, "target_gone")
    if not ha.get("enabled", True):
        return Check(UNSURE, "disabled")
    if {_sig(c) for c in after.controls} == sigs_before:
        return Check(FAILED, "no_change")
    return Check(UNSURE, "other_change")


def _still(prev: Check, last: Check) -> bool:
    """Something else on the screen changed and it has stopped changing: what the action did is there to see. Live, 18
    Dec: each digit pressed in Calculator waited the full 1.5 s, the display having changed at once."""
    return last.reason == "other_change" and prev.after is not None and last.after is not None \
        and {_sig(c) for c in prev.after.controls} == {_sig(c) for c in last.after.controls}


async def check(look, before: Look, fp: dict | None, kind: str, value: str | None = None, read_value=None,
                within: float = CHECK_WITHIN_S, sleep=asyncio.sleep, clock=time.monotonic, settle: bool = False,
                link: bool = False) -> Check:
    """Look again at POLL_AT until `within` seconds: done as soon as it shows,
    else the last verdict. `look()` returns a fresh Look (blocking: run in a
    thread); `read_value()` the field's value now, for a typed step. `settle`: the caller checks the screen itself
    after this (the engine), so two looks in a row with the same answer that waiting can't change are enough: the
    target is gone, or a readable field didn't take the text. (Live, 18 Dec: each cost 1.8 s in WhatsApp.)"""
    t0 = clock()
    last = Check(UNSURE, "unreadable")
    if link:
        within = max(within, LINK_WITHIN_S)
    for at in (POLL_AT + LINK_POLL_AT if link else POLL_AT):
        if at > within + 1e-9:
            break
        wait = at - (clock() - t0)
        if wait > 0:
            await sleep(wait)
        try:
            after = await asyncio.to_thread(look)
        except Exception:
            after = Look(ok=False)
        now = None
        if read_value is not None:
            try:
                now = await asyncio.to_thread(read_value)
            except Exception:
                now = None
        prev, last = last, judge(before, after, fp, kind, value, now)
        if link and last.result != DONE and last.reason in ("target_gone", "other_change"):
            last = Check(DONE, "page")  # the link's page replaced this one
        last.after = after
        if last.result == DONE:
            break
        if settle and last.reason == prev.reason and (
                last.reason == "target_gone" or _still(prev, last) or (last.reason == "no_change" and kind == "set_value" and now is not None)):
            break
    last.ms = round((clock() - t0) * 1000)
    return last


# Where in a control the ways act. Live, 18 Dec (Calculator): the window ran under the taskbar and Equals' centre was
# the taskbar's; the press found no button there ("unsupported") and the click hit the taskbar, so 845 x 37 was never
# worked out. The centre when the driven app's own window is there, else the first point inside the control that is.
PRESS_FRACTIONS = ((0.5, 0.5), (0.5, 0.3), (0.5, 0.7), (0.5, 0.15), (0.5, 0.85), (0.25, 0.5), (0.75, 0.5),
                   (0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75))


def _centre(rect) -> tuple[float, float]:
    return rect[0] + rect[2] / 2, rect[1] + rect[3] / 2


def platform_get():
    from . import platform

    return platform.get()


def _holds(rect, x: float, y: float) -> bool:
    return bool(rect) and rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]


_PLAIN = {"control", "text", ""}  # a kind that is no control of its own: a group, a picture, some words


def _is_the_control(now: dict | None, want: dict, own: bool) -> bool:
    """Is `now`, read at a point under another window of the app's own, the control `want`? (bug 110) `own`: `want` was
    read in that very window. The read gives
    the control that a piece of text or an icon belongs to. The place must match, and the names when both have one (a
    count that ticks is no name); with a name missing, the kind. A box that is no control itself, around the control or
    a piece in it, is the control's only when `own`: a floating video's box holds what is under it too. True when nothing can be read there."""
    from .autopilot.desktop.driver import NAME_MIN, _stable
    from .platform import fingerprint
    from .platform.shared import iou

    if not now or not now.get("rect") or not want.get("rect"):
        return True
    (x, y, w, h), (wx, wy, ww, wh) = now["rect"], want["rect"]
    inside = x >= wx - 4 and y >= wy - 4 and x + w <= wx + ww + 4 and y + h <= wy + wh + 4
    around = wx >= x - 4 and wy >= y - 4 and wx + ww <= x + w + 4 and wy + wh <= y + h + 4
    same = iou(tuple(now["rect"]), tuple(want["rect"])) >= 0.5
    kind = str(now.get("kind") or "")
    if (inside or around) and not same and kind in _PLAIN and own:
        return True
    a, b = (_stable(str(c.get("name") or "").replace("(unlabelled)", "")) for c in (now, want))
    if a and b:
        return (same or inside or around) and (a == b or fingerprint.name_score(a, b) >= NAME_MIN)
    return same and kind == str(want.get("kind") or "")


def own_window_over(P, scope, x: float, y: float, want: dict | None, movable: bool = True) -> str:
    """What another window of the task's own app has at the point, when that isn't the control `want` ("a button" when
    it has no name). "" when none is there, or it is the control. A menu, a popup or a panel (bug 110), or an ordinary
    window the app opened since the task began (bug 127: a dialog, a second window). One that was open before is never
    the task's (_own_window_at). movable: count the ordinary ones, which raising the task's window may put behind."""
    if not want:
        return ""
    mine = getattr(scope, "window", None) or {}
    pid, hwnd = int(mine.get("pid") or 0), int(mine.get("hwnd") or 0)
    try:
        W = P.windows(point=(x, y))
        over = next((m for m in W.popups or () if _holds(m.get("rect"), x, y) and int(m.get("pid") or pid) == pid), None)
        read_in = "in_popup"
        if over is None and movable and hwnd:
            u, read_in = W.under or {}, "in_window"
            if int(u.get("hwnd") or 0) not in (0, hwnd) and int(u.get("pid") or 0) == pid:
                over = u
        own = over is not None and int(over.get("hwnd") or 0) == want.get(read_in)
        if over is None or (own and read_in == "in_window"):
            return ""  # `want` is that window's own, and an ordinary window has nothing else over it here
        now = P.element_at(x, y, True)
    except Exception:
        return ""
    if _is_the_control(now, want, own):
        return ""
    return " ".join(str(now.get("name") or over.get("title") or "").split())[:60] or f"a {now.get('kind') or 'control'}"


def on_top(P, scope, x: float, y: float, want: dict | None = None) -> bool | None:
    """Would a click at this point land in the task's own window? None when it can't be told. The window itself counts,
    and what it opened: a menu, or a window of the app that wasn't there when the task began (a dialog). Another window
    of the same app doesn't: live, 23 Dec, a second Chrome window over the task's took its clicks. Nor does another
    app's window that floats above them all (bug 34: a picture-in-picture video took Background's press), nor one of its
    own app's, when it isn't where the control `want` is (bugs 110 and 127)."""
    if own_window_over(P, scope, x, y, want):
        return False
    mine = _own_window_at(P, scope, x, y)
    if mine is False or not getattr(scope, "window", None):
        return mine
    over = _floating_at(P, scope, x, y)
    return False if over else None if over is None else mine


def _floating_at(P, scope, x: float, y: float) -> bool | None:
    """Another app's floating window has something at this point (Platform.floating_at). False where the platform has no
    such read: there the window under the point is found whatever its level."""
    read = getattr(P, "floating_at", None)
    try:
        return read(scope.window, (x, y)) if callable(read) else False
    except Exception:
        return None


def only_a_float_covers(P, scope, x: float, y: float) -> bool:
    """The task's own window is right there, and only another app's floating window is over it. Not when a window the
    app itself opened, or any ordinary one, is what is in between (then nothing under it is pressed)."""
    return _own_window_at(P, scope, x, y) is True and _floating_at(P, scope, x, y) is True


def _own_window_at(P, scope, x: float, y: float) -> bool | None:
    """on_top among the ordinary windows, menus and popups."""
    win = getattr(scope, "window", None) or {}
    hwnd, pid = int(win.get("hwnd") or 0), int(win.get("pid") or 0)
    if not hwnd and not pid:
        return None
    try:
        W = P.windows(point=(x, y))
        if any(_holds(m.get("rect"), x, y) and int(m.get("pid") or pid) == pid for m in getattr(W, "popups", None) or ()):
            return True
        under = W.under or {}
        uh, up = int(under.get("hwnd") or 0), int(under.get("pid") or 0)
    except Exception:
        return None
    if hwnd and uh:
        return uh == hwnd or (up == pid > 0 and uh not in (getattr(scope, "already_open", None) or ()))
    return up == pid if up and pid else None


def bring_on_top(scope, x: float, y: float, want: dict | None = None) -> bool:
    """The task's window at this point, brought forward when another one covers it. False: still covered."""
    from . import platform

    P = platform.get()
    if on_top(P, scope, x, y, want) is not False:
        return True
    if own_window_over(P, scope, x, y, want, movable=False) or only_a_float_covers(P, scope, x, y):
        return False  # raising ours can't uncover it
    return bring_forward(P, scope, lambda: on_top(P, scope, x, y, want) is not False, (x, y))


def bring_forward(P, scope, there, point=None) -> bool:
    """The task's window brought to the front; `there()` says whether that worked. A window that floats above every app
    can't be put behind: one try for each, then no more waiting on it (the driver says what is in the way)."""
    try:
        left = getattr(scope, "user_left", None)
        if callable(left) and left():
            return False  # bug 114: the user went to that window after a card; it stays where they put it
        cover = P.covering(scope.window, point) if hasattr(P, "covering") else None
        key = (cover["hwnd"], point is not None) if cover and cover["floating"] else None
        if key is None or getattr(scope, "stuck_under", None) != key:
            P.show_window(scope.window)
        ok = bool(there())
    except Exception:
        return False
    scope.stuck_under = None if ok else key
    return ok


def press_point(host, rect, want: dict | None = None) -> tuple[float, float]:
    """A point inside `rect` where the driven window (host.scope.window) is the window on top; when another covers all
    of it, the window is brought forward and it is looked for again. The centre when it can't be told (no driven window,
    the platform can't say) or it stays covered (run_step then does nothing)."""
    x, y, w, h = rect
    centre = _centre(rect)
    scope = getattr(host, "scope", None)
    win = getattr(scope, "window", None) or {}
    pid = int(win.get("pid") or 0) if isinstance(win, dict) else 0
    if not pid or w <= 0 or h <= 0:
        return centre
    from . import platform

    def in_sight() -> tuple[float, float] | None:
        for fx, fy in PRESS_FRACTIONS:
            pt = (x + w * fx, y + h * fy)
            top = on_top(P, scope, *pt, want)
            if top:
                return pt
            if top is None:
                return centre
        return None

    found: list = []

    def uncovered() -> bool:
        found.append(in_sight())
        return found[-1] is not None

    try:
        P = platform.get()
        if not uncovered() and not all(own_window_over(P, scope, x + w * fx, y + h * fy, want, movable=False)
                                       or only_a_float_covers(P, scope, x + w * fx, y + h * fy)
                                       for fx, fy in PRESS_FRACTIONS):
            bring_forward(P, scope, uncovered, centre)
    except Exception:
        pass
    return (found[-1] if found else None) or centre


# -- step (b): the ways ---------------------------------------------------------------
# In order: the accessibility press (or set_value), a synthetic click at the
# freshly found control's centre, then the keyboard (focus, then Space or
# Return, or type for a field). At most 2 retries; about STEP_BUDGET_S a step.
WAYS = ("press", "click", "keyboard")
MAX_RETRIES = 2
STEP_BUDGET_S = 20.0
TRYING = "Trying another way…"
# Apps whose fields say yes to the accessibility set_value and ignore it (WhatsApp and other web-made apps): once the
# keyboard worked where it didn't, the keyboard goes first in that app. Memory only: (pid, process).
_KEYS_FIRST: set[tuple] = set()


def _app_key(host) -> tuple | None:
    win = getattr(getattr(host, "scope", None), "window", None)
    pid = int(win.get("pid") or 0) if isinstance(win, dict) else 0
    return (pid, str(win.get("process") or "")) if pid else None


@dataclass
class Attempt:
    way: str
    result: str      # done, failed, unsure, not_attempted, declined, cancelled, refused
    reason: str = ""
    ms: int = 0

    def public(self) -> dict:
        return {"way": self.way, "result": self.result, "reason": self.reason, "ms": self.ms}


@dataclass
class Outcome:
    """How a step ended. result: done; failed (every way that ran checked
    failed, or none could run); unsure (never retried); declined, cancelled,
    refused (the gate or the user); not_found (find() found no control)."""
    result: str
    reason: str = ""
    status: str = ""          # for the overlay's input_unsure: failed, timeout, unknown, unsure, not_found
    attempts: list[Attempt] = field(default_factory=list)
    hit: dict | None = None   # the control last found
    tier: str = ""
    over: str = ""            # covered: what a window of the task's own app has over the control (bug 110)
    ours: frozenset = frozenset()  # done: the dialogs our action opened (sensitive.dialogs_of)


def _not_sent(res) -> bool:
    return res.status == "not_attempted" or (res.status == "failed" and res.detail.get("sent") is False)


async def run_step(turn, host, fp: dict, kind: str, *, label: str = "", value: str | None = None,
                   user_asked: bool = True, source: str = "", profile: str = "guide",
                   ours: frozenset = frozenset(), clock=time.monotonic, confirmed: bool = False,
                   still=None) -> Outcome:
    """Do one step (a click or a typed value) and make sure it took effect.
    Before each way: a fresh look, find() by fingerprint, and the gate (act).
    After each way that ran: check(). Only a failed check moves on to the
    next way; unsure goes to the user. An irreversible action is never tried
    again once a way actually ran (fix 2); a way refused before acting (not
    attempted) was nothing, so moving on from it is not a retry. A screen
    sensitive.py names (sign-in, codes, payment, CAPTCHA, an unexpected
    dialog) goes straight to the user: result "sensitive", nothing run.
    `ours`: what our last action opened (not unexpected). `confirmed` (F238, UIX-T): the user already said yes to this
    step on the UI executor's own card, so the gate doesn't ask again (as for this ladder's next way).
    `still` (bug 53): `await still()` right before each way, after any card: False when the control is no longer the one
    that was meant (a list changed): nothing is done."""
    from . import act as act_mod
    from . import sensitive

    tr = turn.tr
    t0 = clock()
    out = Outcome(FAILED, "not_attempted", "failed")
    gone: list = []

    async def _if_still(turn, action, tier):
        if await still():
            return await act_mod.run(turn, host, action, tier)
        gone.append(True)
        return act_mod.Result("not_attempted", {"reason": "target_gone"})

    ran, blocked = 0, False  # blocked: a way was left out, a floating window being over the control

    def _attempt(a: Attempt) -> None:
        out.attempts.append(a)
        s = tr.step("attempt", {"n": len(out.attempts), "ms": a.ms}, a.result)
        s["way"] = a.way
        if a.reason:
            s["reason"] = a.reason

    app = _app_key(host) if kind == "set_value" else None
    # A click into a text box puts the cursor there: it is given the focus, else clicked. A keyboard press (Return) would
    # write a line in it, or send the message in it. Live, 19 Dec: clicking Notepad's page added an empty line.
    places = kind == "click" and str((fp or {}).get("role") or "") == "edit"
    for way in (("keyboard", "click") if places else ("keyboard", "press", "click") if app in _KEYS_FIRST else WAYS):
        if kind == "set_value" and way == "click" and value is None:
            continue
        if clock() - t0 > STEP_BUDGET_S:
            out.reason = "budget"
            break
        if ran > MAX_RETRIES:
            break
        before = await asyncio.to_thread(host.look, turn.prep)
        hit, score = fingerprint.best(fp, before.controls) if before.ok else (None, 0.0)
        found = hit is not None and score >= fingerprint.THRESHOLD
        tr.step("find", {"score": score, "threshold": fingerprint.THRESHOLD}, "found" if found else "not_found",
                control=hit if found else None)
        s = sensitive.classify(before.controls, hit if found else None, ours) if before.ok else None
        if s is not None:
            st = tr.step("sensitive", {}, s.kind)
            st["why"] = s.why
            out.result, out.reason, out.status, out.hit = "sensitive", s.kind, "sensitive", hit if found else None
            return out
        if not found:
            if not out.attempts:
                return Outcome("not_found", "not_found", "not_found")
            out.result, out.reason, out.status = UNSURE, "target_gone", "unsure"
            break
        out.hit = hit
        if kind == "set_value" and hit.get("page"):
            # A writing page: the text goes in at the cursor, as a person types it. Setting the page's value would
            # replace everything the user has there, and a second try would write it twice.
            if way == "press":
                continue
            if ran:
                break
        if ran:
            if out.tier == act_mod.IRREVERSIBLE:
                out.reason = "irreversible"  # checked once, then handed over: never tried again
                break
            if confirmed and kind == "click":
                # bug 87: one yes is one press, whatever the button is called and in any language: nothing showed yet
                # doesn't mean nothing happened (a slow page)
                out.reason = "confirmed"
                break
            turn.emit({"type": "status", "state": "retrying", "text": TRYING})
            record(turn, host, "retry", out.reason, "screen", way=way)
        px, py = await asyncio.to_thread(press_point, host, hit["rect"], hit)
        scope = getattr(host, "scope", None)
        control, through = hit, False
        if scope is not None and not await asyncio.to_thread(bring_on_top, scope, px, py, hit):
            # Another window is at that point, so no way may act on what is there. Under a floating window, which can't
            # be put behind, the task's own app is asked for the control instead (Platform.perform, "in_app"): only the
            # ways that need no pointer.
            out.over = await asyncio.to_thread(own_window_over, platform_get(), scope, px, py, hit)
            through = not out.over and await asyncio.to_thread(only_a_float_covers, platform_get(), scope, px, py)
            if way == "click" or not through:
                _attempt(Attempt(way, "not_attempted", "covered"))
                blocked = True
                if through:
                    continue
                out.result, out.reason, out.status = "covered", "covered", "unsure"
                return out
            control = dict(hit, at=[px, py], in_app=int(scope.window.get("pid") or 0))
        elif (px, py) != _centre(hit["rect"]):
            control = dict(hit, at=[px, py])  # its centre is covered: the press goes where the click would
        args = {"x": round(px), "y": round(py)}
        if kind == "set_value":
            args["value"] = value or ""
        t1 = clock()
        res = await act_mod.act(turn, host, act_mod.Action(kind, args, label=label, control=control, user_asked=user_asked,
                                                           source=source, way=way), profile=profile,
                                confirmed=confirmed, perform=_if_still if still is not None else None)
        out.tier = res.detail.get("tier", out.tier)
        confirmed = confirmed or bool(res.detail.get("confirmed"))
        if res.status in ("declined", "cancelled", "refused"):
            _attempt(Attempt(way, res.status, ms=round((clock() - t1) * 1000)))
            out.result, out.reason, out.status = res.status, res.status, res.status
            return out
        if gone:
            _attempt(Attempt(way, "not_attempted", "target_gone", round((clock() - t1) * 1000)))
            out.result, out.reason, out.status = (UNSURE, "target_gone", "unsure") if ran else ("not_found",) * 3
            return out
        if _not_sent(res):
            _attempt(Attempt(way, "not_attempted", str(res.detail.get("reason") or "")[:40],
                           round((clock() - t1) * 1000)))
            continue
        ran += 1
        told = not (res.status == "unknown" and res.detail.get("path") == "accessibility")
        if res.status in ("timeout", "unknown") and told:
            # The overlay never reported: the click may still land. Never retried.
            _attempt(Attempt(way, UNSURE, res.status, round((clock() - t1) * 1000)))
            out.result, out.reason, out.status = UNSURE, res.status, res.status
            return out
        read = None
        if kind == "set_value" and hasattr(host, "value_at") and not through:  # by point: it would read the other window
            typed = getattr(host, "typed_value", None)
            read = (lambda: typed(hit, args["x"], args["y"])) if callable(typed) \
                else (lambda: host.value_at(args["x"], args["y"]))
        c = await check(lambda: host.look(turn.prep), before, fp, kind, value, read,
                        settle=getattr(host, "settles", False) is True,
                        link=kind == "click" and str((fp or {}).get("role") or "") == "link")
        if not told and c.result == FAILED:
            c.result = UNSURE  # bug 111: the app gave no answer, so it may act yet: looked at and read back, never again
        _attempt(Attempt(way, c.result, c.reason, round((clock() - t1) * 1000)))
        if c.result == DONE:
            if app and way == "keyboard" and any(a.way == "press" and a.reason == "no_change" for a in out.attempts):
                _KEYS_FIRST.add(app)
            out.result, out.reason, out.status = DONE, c.reason, "ok"
            out.ours = sensitive.dialogs_of(c.after.controls) if c.after is not None else frozenset()
            return out
        if c.result == UNSURE and c.reason == "alert":
            st = tr.step("sensitive", {}, "dialog")
            st["why"] = "alert"
            out.result, out.reason, out.status = "sensitive", "dialog", "sensitive"  # never retried
            return out
        if c.result == UNSURE:
            out.result, out.reason, out.status = UNSURE, c.reason, "unsure"
            return out
        out.result, out.reason, out.status = FAILED, c.reason, "failed"
    if blocked and not ran:
        out.result, out.reason, out.status = "covered", "covered", "unsure"
    return out


# -- step (g): records ------------------------------------------------------------------
# Every escalation is a step entry on the task and an item in the turn
# trace's "escalation" list: codes only, never screen text or user text.
KINDS = ("retry", "handoff", "stuck", "sensitive", "offer")
_CODES = ("way", "answer", "n", "result")
_TEXT = {
    "retry": "Escalation: tried another way",
    "handoff": "Escalation: handed the step to the user",
    "stuck": "Escalation: asked the user about a stuck step",
    "sensitive": "Escalation: a screen only the user should handle",
    "offer": "Escalation: offered to guide through the rest",
}


def record(turn, host, kind: str, reason: str, source: str, **codes) -> dict:
    """One escalation: a step entry on the task (source screen when the
    screen decided it, model when the step's target did) and a trace item."""
    from .tasks import Entry

    if kind not in KINDS:
        raise ValueError(f"not an escalation: {kind}")
    item = {"kind": kind, "reason": str(reason or "")[:40]}
    item.update({k: v for k, v in codes.items() if k in _CODES and isinstance(v, (str, int)) and v != ""})
    tr = getattr(turn, "tr", None)
    if tr is not None:
        tr.rec.setdefault("escalation", []).append(item)
    g = getattr(getattr(host, "state", None), "guide", None)
    rec = g.rec if g is not None else getattr(turn, "task", None)
    if rec is not None:
        rec.add(Entry("step", f"{_TEXT[kind]} ({item['reason']})", source, by=rec.lead or "guide", ref=item))
    return item
