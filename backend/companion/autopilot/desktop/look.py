"""What the desktop driver sees: the driven window, plus what its app opened since the driver started.

    Scope(window)       the driven window, and the app's windows that were already open (other documents, never
                        looked at)
    gather(scope)       one look: (controls, Look) through platform.get(), visible controls only, every control
                        with a fingerprint path
    WindowHost(base)    the host escalate.run_step gets: look() sees only the driven window (so the ladder's find()
                        and the driver's find() agree); every other call goes to the companion's host

A window of the same app that appeared after the driver started is a dialog of the task (a Save prompt, an alert):
its controls carry dialog="dialog", so sensitive.classify reports one that wasn't our own action's result. Open
menus and dropdowns (popups) are listed as they are.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ....same_name import fold
from ... import platform
from ...escalate import Look
from ...platform import fingerprint as fp_mod
from . import controls as ctl


PATIENT_S = 2.5  # a read given time: an app waking up, or one that is slow to answer
NO_TREE_LOOKS = 2  # looks in a row with no controls even given time, before a window is taken to have none
MAIN_SIZED = 0.8  # a window of the app at least this share of the main window's size is another main window, not a dialog


def _area(w: dict) -> float:
    r = w.get("rect") or (0, 0, 0, 0)
    try:
        return max(0.0, float(r[2])) * max(0.0, float(r[3]))
    except Exception:
        return 0.0


def _place(c: dict) -> tuple:
    return c.get("kind"), c.get("name"), tuple(c.get("rect") or ())


def _same_app(w: dict, main: dict) -> bool:
    if main.get("pid") and w.get("pid"):
        return int(w["pid"]) == int(main["pid"])
    a = fold(w.get("process") or w.get("app"))
    return bool(a) and a == fold(main.get("process") or main.get("app"))


@dataclass
class Scope:
    window: dict
    already_open: set = field(default_factory=set)  # the app's other windows when the driver started
    app: str = ""
    worked_in: set = field(default_factory=set)  # windows this task was driving before: it may go back to one (bug 118)
    lost: dict = field(default_factory=dict)  # the task's window that went off the screen, when the look moved on from it
    front_seen: int = 0  # the window in front at the last look
    user_left: Callable[[], bool] | None = None  # the user went elsewhere after a card: nothing is raised over it (114)
    stuck_under: tuple | None = None  # the floating window that bringing ours forward didn't uncover (escalate.bring_forward)
    no_tree: set = field(default_factory=set)  # windows that gave no controls even when given time, look after look
    tree_misses: dict = field(default_factory=dict)  # a window -> looks in a row that were empty even given time
    slow_tree: set = field(default_factory=set)  # windows that answer only when given time: given it at once

    @classmethod
    def start(cls, window: dict) -> "Scope":
        w = dict(window or {})
        try:
            stack = platform.get().windows().stack
        except Exception:
            stack = []
        others = {int(x.get("hwnd") or 0) for x in stack if _same_app(x, w) and x.get("hwnd") != w.get("hwnd")}
        return cls(window=w, already_open=others, app=str(w.get("app") or w.get("process") or ""))

    def opened(self) -> set[tuple[int, int]]:
        """(pid, hwnd) of the windows on the screen that the app opened since the driver started."""
        pid, main = int(self.window.get("pid") or 0), int(self.window.get("hwnd") or 0)
        seen = {int(w.get("hwnd") or 0) for w in platform.get().windows().stack
                if pid and int(w.get("pid") or 0) == pid}
        return {(pid, h) for h in seen - self.already_open - {0, main}}


def _may_work_here(P, scope: Scope, front: int, same: list[dict]) -> bool:
    """The task's window is gone and the look moved to a window that was open before the task began: may it be driven?
    Bug 118 (a call ended, the chats behind it were refused). Only when the task's own window is really closed: one that
    is minimised, hidden, on another Space or can't be read was put away by the user. Then a window the task worked in
    before is its own; else the one in front, or the only one the app has left. Never another page of the user's
    browser."""
    hwnd = int(scope.window.get("hwnd") or 0)
    try:
        if not scope.lost or P.window_exists(scope.lost) is not False:
            return False
    except Exception:
        return False
    return hwnd in scope.worked_in or (not scope.window.get("web_root") and (hwnd == front or len(same) == 1))


def _tagged(els: list[dict], prefix: str) -> list[dict]:
    els = [dict(e) for e in els]
    return fp_mod.tag_paths(els, {"app": prefix})


def gather(scope: Scope, timeout: float = 0.9) -> tuple[list[dict], Look, dict]:
    """One look at the driven window. Returns its visible controls (platform dicts with paths), the Look the
    escalation check wants, and the window as it is now ({} when it's gone)."""
    P = platform.get()
    wins = P.windows()
    hwnd = scope.window.get("hwnd")
    main = next((w for w in wins.stack if w.get("hwnd") == hwnd), None)
    if main is None and wins.front.get("hwnd") == hwnd:
        main = wins.front
    if main is None and scope.window.get("pid"):
        # Live, 18 Dec (Spotify): the window bound while the app came up was gone a moment later; every look then
        # read nothing. The same app's largest window now is the one being worked in: the scope follows it.
        same = [w for w in wins.stack if _same_app(w, scope.window) and _area(w) > 0]
        if same:
            # one the app had open that is in front now is where the user is; else its largest
            main = next((w for w in same if w.get("hwnd") == wins.front.get("hwnd")
                         and w.get("hwnd") in scope.already_open), None) or max(same, key=_area)
            scope.lost = dict(scope.window)
            scope.window = {**scope.window, **main}
            hwnd = main.get("hwnd")
    front = wins.front or {}
    fh = scope.front_seen = int(front.get("hwnd") or 0)
    if main is not None and hwnd in scope.already_open and _may_work_here(
            P, scope, fh, [w for w in wins.stack if _same_app(w, scope.window) and _area(w) > 0]):
        scope.already_open.discard(hwnd)  # this one window; every other one of the user's stays refused
    if main is not None and fh and fh != hwnd and fh not in scope.already_open and _same_app(front, main) \
            and _area(front) >= MAIN_SIZED * _area(main):
        # Live, 19 Dec: "open a new word document..." made Document2 with Ctrl+N; every look still read Document1 (now
        # behind) and Document2 as a "dialog": twice the time, and the wrong window's controls. A window of the app's
        # own size that it opened in front is the new place of work: the scope follows it.
        scope.already_open.add(int(hwnd or 0))
        scope.worked_in.add(int(hwnd or 0))
        scope.window = {**scope.window, **front}
        main, hwnd = front, fh
    displays = wins.displays
    out: list[dict] = []
    if main is not None:
        if scope.window.get("web_root"):  # PR F: a browser's page, walked from its web area (BrowserDriver)
            main = {**main, "web_root": True}
        patient = max(PATIENT_S, timeout)
        slow = hwnd in scope.slow_tree
        got = P.snapshot(main, main.get("rect"), timeout=patient if slow else timeout) or []
        if not got and slow:
            scope.tree_misses[hwnd] = scope.tree_misses.get(hwnd, 0) + 1
            if scope.tree_misses[hwnd] >= NO_TREE_LOOKS:
                scope.no_tree.add(hwnd)
                scope.slow_tree.discard(hwnd)
        elif not got and hwnd not in scope.no_tree:
            # Live, 18 Dec: an app just brought forward (Spotify, any Chromium app) builds its accessibility tree on
            # the first ask; that read came back empty and the step went on with a picture only. Ask once more,
            # with time to answer.
            got = P.snapshot(main, main.get("rect"), timeout=patient) or []
            if got:
                # Live, 19 Dec: Word, after being brought forward or typed in, takes 1.5 to 2 s to answer: the 0.9 s
                # read ran out empty on every look, then the patient one read it all (3 s a look). A window that
                # needed the time is given it at once from then on, and answers as soon as it can
                scope.slow_tree.add(hwnd)
            else:
                # Live, 19 Dec (Steam): a window with no accessibility tree at all paid 0.9 s + 2.5 s on every look
                # for nothing. Empty even given time, two looks in a row, it is read the plain way from then on (a
                # tree that comes later is still found); the picture is what it is worked from. Once is not enough:
                # Word, just brought forward, can fail a read or two and then answer in full
                scope.tree_misses[hwnd] = scope.tree_misses.get(hwnd, 0) + 1
                if scope.tree_misses[hwnd] >= NO_TREE_LOOKS:
                    scope.no_tree.add(hwnd)
        if got:
            scope.tree_misses.pop(hwnd, None)
            scope.no_tree.discard(hwnd)
        out += [{**c, "in_window": hwnd} for c in _tagged(got, scope.app)]
        for w in wins.stack:  # what the app opened since the driver started: a dialog of this task
            h = int(w.get("hwnd") or 0)
            if h and h != hwnd and h not in scope.already_open and _same_app(w, main) \
                    and _area(w) < MAIN_SIZED * _area(main):  # another window of its own size is no dialog
                its = _tagged(P.snapshot(w, w.get("rect")) or [], f"{scope.app}:dialog")
                # Bug 148: with a panel open, asking for the main window can give the panel's own controls (its tree is
                # the only one the app offers). They are the panel's: listed once, as in it.
                there = {_place(c) for c in its}
                out = [c for c in out if c.get("in_window") not in (None, hwnd) or _place(c) not in there]
                for c in its:
                    c["dialog"], c["in_window"] = c.get("dialog") or "dialog", h
                    out.append(c)
        for w in wins.popups:
            if not w.get("pid") or _same_app(w, main):
                out += [{**c, "in_popup": int(w.get("hwnd") or 0)}
                        for c in _tagged(P.snapshot(w, w.get("rect")) or [], f"{scope.app}:popup")]
    shown = [c for c in out if ctl.visible(c, displays)]
    ids = tuple(int(w.get("hwnd") or 0) for w in [*wins.popups, *wins.stack])
    try:
        focused = P.focused()
    except Exception:
        focused = None
    look = Look(controls=shown, windows=ids, front=int(wins.front.get("hwnd") or 0), focused=focused)
    return shown, look, dict(main) if main is not None else {}


class WindowHost:
    """The companion's host, except that a look sees only the driven window (escalate.run_step's fresh looks)."""

    settles = True  # the driver's caller looks again and verifies by itself (escalate.check)

    def __init__(self, base, scope: Scope) -> None:
        self._base = base
        self.scope = scope

    def look(self, prep=None) -> Look:
        try:
            return gather(self.scope)[1]
        except Exception:
            return Look(ok=False)

    def __getattr__(self, name):
        return getattr(self._base, name)
