"""The companion's entry into the engine: the overlay's type box and push-to-talk (the old companion's panel) hand a
new request here, unless the legacy flag is on (config.legacy_on).

    takes(turn, inp)   a free new request: not a Guide step, Do it for me, a skill, Present, or Look now
    run(turn, host)    one engine task on the user's screen, start to end

Before the user has read "What leaves your computer" the engine sends nothing (no frame, no screen text, no model
call) and says where to read it. Dry-run (the default) reads the app in front only; it never opens a page or an app.
An acting mode may open the task's site through act() like Autopilot (H1: the user's own browser, the tab the task
opened). Every action goes through GateActor (act() and the trust gate).
"""

from __future__ import annotations

import re

import asyncio
import logging
import time
from typing import Optional, Sequence

from ...same_name import fold, letters, program, visible
from . import direct as direct_mod
from . import answers, config, instant as instant_mod, modes
from .actor import GateActor
from .killswitch import KillSwitch
from .late_windows import LateWindows
from .loop import ASKED, DECLINED, DONE, FAILED, LIMIT, PLANNED, REFUSED, STOPPED, Engine, EngineResult
from .modes import Mode

log = logging.getLogger("oculiz.engine")

DISCLOSURE_LINE = ("Okay, I won't look at your screen. Nothing was sent. Ask again whenever you're ready, or read "
                   "'What leaves your computer' in Settings, under Engine.")
# Jarvis: the first request asks once, on the orb, in one card: what leaves the computer, and the hands. "Go ahead"
# (the user's click, Enter or their spoken yes on this card; never a page's or a model's words) is both consents.
HANDS_CARD = ("To do things for you I look at the window in front and use your mouse and keyboard, with an Oculiz "
              "pointer showing where. What's on the screen and what you ask go to the AI you picked; Oculiz keeps "
              "none of it. Move your mouse or press Esc and I stop. Go ahead?")
HANDS_CARD_LIVE = HANDS_CARD.replace("what you ask go", "what you ask (in live talk, your voice too) go")


def hands_unanswered() -> bool:
    """Drive's consent was never answered (not on, not switched off in Settings), and the user didn't pick Teach me."""
    from ... import settings

    return settings.load().get(modes.CONSENT_KEYS[Mode.DRIVE]) is None and modes.chosen() != Mode.GUIDE


def grant_hands() -> Mode:
    """The user said yes on the orb: Oculiz may use the mouse and keyboard from now on (Settings switches it off)."""
    modes.set_consent(Mode.DRIVE, True)
    if modes.chosen() != Mode.GUIDE:
        modes.set_mode(Mode.DRIVE)
    return modes.effective()


async def _first_card(ui) -> bool:
    from . import live

    text = HANDS_CARD_LIVE if live.enabled() else HANDS_CARD
    answer = await ui.ui._card(("yes", "no", "dismiss"), {
        "kind": "offer", "summary": text,
        "choices": [{"answer": "yes", "label": "Go ahead"}, {"answer": "no", "label": "Not now"}]})
    return answer == "yes"
CANT_HERE_LINE = "I can't read the app in front. Bring the window you want to the front and ask again."
OWN_WINDOW_LINE = ("Oculiz's own window is in front. Click into the app you want me to work in, then ask again from "
                   "the type box or the talk key.")
OUTCOME = {DONE: "answered", PLANNED: "answered", ASKED: "answered", STOPPED: "cancelled", DECLINED: "cancelled",
           REFUSED: "answered", FAILED: "error", LIMIT: "error"}

# Tests replace these (no real driver, no model).
DRIVER_FACTORY = None
PLANNER_FACTORY = None
QUICK_FACTORY = None

SHOW_S = 0.6  # E2: how long a target is ringed before the action (acting modes)
INK_MS = 20000  # Freefall parity: how long a Guide drawing stays without a clear
PREVIEW_EACH_S = 1.4  # E2: each planned target's turn on the dry-run plan card
PREVIEW_MAX = 8

FILES_FACTORY = None  # G4, tests: (turn, host) -> a files hand-off (None: FilesHost)
JOBS_FACTORY = None  # Jarvis, tests: (turn, host) -> a background-job hand-off (None: JobsHost)
OPENER_FACTORY = None  # G1, tests: (turn, host) -> an opener (None: OpenHost)
PLAYER_FACTORY = None  # E9, tests: (turn, host) -> a player (None: PlayHost)
POINTER = None  # E7, tests: a stand-in for the platform's pointer read (None: platform.get().cursor())
RUNNING: Optional[Engine] = None
LAST_EXCHANGE: Optional[dict] = None  # the last request and Oculiz's reply ({"words", "reply", "at"}), in memory only
HAND_OVER_S = 300.0  # signing in, a code from a phone, copying a key: longer than a yes or no
FOLLOW_UP_S = 15 * 60  # a reply older than this isn't what "it" or "that" means
LAST_TASK: Optional[dict] = None  # E3: the last finished task ({"goal", "steps"}), in memory only, for `routine save`  # the task in progress, for the stop and Esc routes


def _task_id(turn) -> str:
    return str(getattr(getattr(turn, "task", None), "id", "") or "")


def earlier_request(turn, words: str) -> str:
    """Bug 9: the request this turn carries on, in the user's own words: the first thing they asked in the task this
    turn continues or goes back to (the resolver's decision, or the intent call's), else "". Only the user's own words
    (typed, or heard clearly: tasks.add_user_words), never Oculiz's answers, a pill, the screen or a page."""
    task = getattr(turn, "task", None)
    d = getattr(turn, "resolved", None)
    if task is None or getattr(turn, "task_new", True) or getattr(d, "action", "") not in ("continue", "back"):
        return ""
    now = " ".join(str(words or "").split()).lower()
    heard = " ".join(str(getattr(turn, "heard", "") or "").split()).lower()
    first = next((" ".join(str(x).split()) for x in getattr(task, "user_words", None) or [] if str(x or "").strip()),
                 "")
    if not first or first.lower() == heard or first.lower() in now:
        return ""  # this turn is the task's first, or its words already hold it (a resume, a clarification)
    return first


def takes(turn, inp) -> bool:
    if config.legacy_on():
        return False
    if getattr(inp, "mode", "") == "present" or getattr(turn, "present", False):
        return False
    if getattr(inp, "continue_guide", False) or getattr(inp, "do_it", False) or getattr(inp, "skill", None):
        return False
    if getattr(inp, "look", False):
        return False
    return True


def task_window(turn, wins) -> Optional[dict]:
    """The window the request's task last acted in, if it is still open (same window, same process), else None."""
    want = getattr(getattr(turn, "task", None), "work_window", None)
    if not want or wins is None:
        return None
    for w in getattr(wins, "stack", None) or []:
        if isinstance(w, dict) and int(w.get("hwnd") or 0) == int(want.get("hwnd") or 0) \
                and int(w.get("pid") or 0) == int(want.get("pid") or 0) and not not_a_target(w):
            return w
    return None


def remember_task_window(turn, driver, acted: int, acted_at: Optional[float] = None) -> None:
    """After a task acted on a window, that window is the task's (a later request carrying the task on goes back to
    it). A request that only answered (acted nothing) never changes it. acted_at: when it last pressed or typed
    something (time.monotonic), for a window that is still to come (late_windows)."""
    task = getattr(turn, "task", None)
    win = getattr(getattr(driver, "scope", None), "window", None)
    if task is None or not acted or not isinstance(win, dict) or not win.get("hwnd") or not win.get("pid"):
        return
    if own_window(win) or not_a_target(win):
        return
    try:
        task.work_window = {k: win.get(k) for k in ("hwnd", "pid", "process", "app", "title")}
        task.opened_windows = driver.scope.opened() | (getattr(task, "opened_windows", None) or set())
        if acted_at is not None:
            task.late_windows = LateWindows(task, driver, acted_at).start()
    except Exception:
        pass


# Instant commands about what is on the screen now: they act on the window in front, never back in an earlier task's
# window. Live, 19 Dec: with Excel brought forward, "scroll down" went back to the Edge window the last task used and
# scrolled it. (A request carrying the task's work on, "add the Fade transition to it", still goes back.)
HERE_KINDS = frozenset({"scroll", "page", "sideways", "press", "click", "type", "undo", "tab", "browser"})


def _knows_its_own(turn, d):
    """Bug 148 (live, 25 Dec): "New Chat" opened a panel, the task stopped, and after "continue" every type into that
    panel was refused: the new driver took it for a window the user had open. What the task's app opened while the task
    worked stays the task's, and so does the panel its last press brings up just after (late_windows). Any other window
    opened after it stopped isn't: nobody can say whose that is."""
    task = getattr(turn, "task", None)
    late = getattr(task, "late_windows", None)
    if late is not None:
        late.look()  # one that came up since its last look
    opened = getattr(task, "opened_windows", None)
    if opened:
        pid = int(d.scope.window.get("pid") or 0)
        d.scope.already_open -= {h for p, h in opened if p == pid}
    return d


def note_windows(turn, stack=None) -> None:
    """Each window's title now: after an open, the window whose title changed is the one that opened it."""
    if stack is None:
        from .. import platform

        try:
            stack = platform.get().windows().stack or []
        except Exception:
            return
    turn.engine_titles = {int(w.get("hwnd") or 0): str(w.get("title") or "")
                          for w in stack if isinstance(w, dict) and w.get("hwnd")}


async def _front_driver(turn, here: bool = False):
    """The app in front, read-only until the gate lets an action through. Never opens anything."""
    from .. import platform
    from ..autopilot.browser import driver as bdriver
    from ..autopilot.desktop.driver import DesktopDriver

    try:
        wins = platform.get().windows()
        front = wins.front or {}
    except Exception:
        wins, front = None, {}
    opened = int(getattr(turn, "engine_opened_hwnd", 0) or 0)
    from ..platform import settings_pages

    # a Settings window in front is what "go to ..." is about, whatever the task worked in before
    back = task_window(turn, wins) if not here and not opened and not settings_pages.is_settings(front) else None
    if back is not None and int(back.get("hwnd") or 0) != int(front.get("hwnd") or 0):
        # Live, 18 Dec: "which transition would look good?" then "ok, add the Fade transition to it", with the Claude
        # app in front: the second request carried on the deck's task but worked in the Claude window. A request
        # that carries on a task goes back to the window that task worked in, while it is still open.
        front = back
        try:
            platform.get().show_window(back)
        except Exception:
            pass
    named = named_window(getattr(turn, "user_text", "") or "", getattr(wins, "stack", None) or [], front) \
        if not opened and wins is not None else None
    if named is not None:
        front = named  # the window the request names, not whichever happens to be in front
        try:
            platform.get().show_window(named)
        except Exception:
            pass
    if opened and wins is not None:
        # the window that opened the page (its title changed), even if Windows kept it behind: never the one in front
        turn.engine_opened_hwnd = 0
        front = next((w for w in (getattr(wins, "stack", None) or []) if isinstance(w, dict)
                      and int(w.get("hwnd") or 0) == opened), front)
    if not_a_target(front) and wins is not None:
        # Jarvis: Oculiz's own window (Settings, the main window), or another app's overlay (HeyClicky's, a
        # recorder's frame), is in front: work in the user's app just behind it, the one they were in.
        behind = _behind(getattr(wins, "stack", None) or [])
        if behind is not None:
            front = behind
            try:  # forward, so the mouse and keys land in it (nothing opens: it's already open)
                platform.get().show_window(behind)
            except Exception:
                pass
    if not front.get("hwnd") or not front.get("pid"):
        return None
    if own_window(front):
        turn.screen_line = OWN_WINDOW_LINE  # E4: the engine never acts on Oculiz itself; say so before looking
        return None
    if front.get("overlay"):
        return None  # only an overlay, nothing of the user's behind it
    from . import private

    if not private.allows(front):
        turn.screen_line = private.line()  # Freefall parity, Private mode: another app is in front: no look at it
        return None
    turn.engine_front_hwnd = int(front.get("hwnd") or 0)  # the window worked in (a rebind waits for a new one)
    note_windows(turn, getattr(wins, "stack", None) or [])
    bundle = str(front.get("bundle_id") or front.get("process") or "")
    unread = ""
    if bdriver.supported(bundle):
        from ..autopilot.turn import page_unread

        unread = page_unread(platform.get(), front)
        if not unread:
            return _knows_its_own(turn, bdriver.BrowserDriver(turn, dict(front), bundle=bundle))
        # W1: its page can't be read (Windows today): that window as an app (its tree), never another tab
    d = DesktopDriver(turn, dict(front))
    d.page_unread = unread  # for the trace
    d.hand_to_user = False  # the engine finds another way itself (driver.hand_to_user)
    return _knows_its_own(turn, d)


ACCESSIBILITY_LINE = ("I can't read or click in your apps yet: Oculiz needs Accessibility. Open System Settings, "
                      "Privacy & Security, Accessibility, and turn Oculiz on. If it is already listed, remove it and add "
                      "it again, then reopen Oculiz.")


def _accessibility_missing() -> bool:
    """True only when this is a Mac that says Accessibility is off; unknown (no answer) is never a reason to refuse."""
    if not _is_mac():
        return False
    try:
        from .. import platform

        h = platform.get().health()
    except Exception:
        return False
    return isinstance(h, dict) and h.get("accessibility") is False


def _is_mac() -> bool:
    import sys

    return sys.platform == "darwin"


def _behind(stack) -> Optional[dict]:
    """The window of the user's app behind Oculiz's own: on a Mac its real window, not the helper strips an app like
    Chrome keeps first in the list (macos.app_behind); elsewhere the first one that isn't a target."""
    if _is_mac():
        from .. import macos

        return macos.app_behind(list(stack), not_a_target)
    return next((w for w in stack if isinstance(w, dict) and w.get("hwnd") and w.get("pid")
                 and not not_a_target(w)), None)


def not_a_target(w: dict) -> bool:
    """Oculiz's own window, or another app's overlay or tool window: never the window a task works in."""
    return own_window(w) or bool(w.get("overlay"))


def own_window(front: dict) -> bool:
    """Oculiz's own app is in front (its main window, Settings): there's nothing of the user's to work on."""
    import os

    if front.get("pid") and int(front.get("pid") or 0) in (os.getpid(), os.getppid()):
        return True
    names = {program(front.get(k)) for k in ("bundle_id", "process", "app")}
    return bool(names & {"com.oculiz.app", "oculiz", "oculiz.app"})


async def _driver(turn, host, mode: Mode, here: bool = False):
    """The window in front, read-only until the gate lets an action through, in every mode. G1: the engine never
    opens a page or an app while choosing its driver (that was Autopilot's _your_screen_driver, which opened the
    words' site and then the engine opened it again); the engine opens sites and apps through its opener (act(), the
    gate, F2's tab reuse) and then looks again (rebind)."""
    if DRIVER_FACTORY is not None:
        d = await DRIVER_FACTORY(turn, mode)
    else:
        d = await _front_driver(turn, here=here)
    if d is not None:
        try:
            d.drive = mode == Mode.DRIVE  # Freefall parity: only Drive may move the pointer for a plain scroll
            d.may_raise = modes.acts(mode)  # a dry run moves no window
        except Exception:
            pass
    return d


FRONT_WAIT_S = 4.0
FORWARD_WAIT_S = 1.5  # an open-only task: how long what opened gets to come forward on its own
APP_WAIT_S = 20.0  # live, 18 Dec: Outlook (new) took longer than FRONT_WAIT_S; Calculator, in front, was driven


# Browser processes (Windows exe names) and macOS bundle ids: where an opened page shows
BROWSER_APPS = frozenset({"msedge", "chrome", "brave", "firefox", "opera", "vivaldi", "arc", "com.google.chrome",
                          "com.microsoft.edgemac", "com.brave.browser", "company.thebrowser.browser",
                          "com.apple.safari", "org.mozilla.firefox", "safari", "google chrome", "microsoft edge"})


def _opened_kind(turn) -> tuple[str, str]:
    """What the last open was: ("browser", "") for a page, ("app", name) for an app, else ("", "")."""
    if getattr(turn, "engine_opened_kind", "") == "browser":
        return "browser", ""
    app = str(getattr(turn, "engine_opened_app", "") or "")
    return ("app", app) if app else ("", "")


def _is_what_opened(front: dict, want: tuple[str, str]) -> bool:
    kind, app = want
    if kind == "browser":
        names = {program(front.get(k)) for k in ("process", "app", "bundle_id")}
        return bool(names & BROWSER_APPS)
    if kind == "app":
        return _opened_window([front], app) is not None
    return True


def _opened_window(stack, app: str) -> Optional[dict]:
    """app_window, else (on a Mac) the window of the very app the open started, whatever its process is called."""
    w = app_window(stack, app)
    if w is not None or not _is_mac():
        return w
    from ..platform import apps

    try:
        own = apps.bundle_id(app).lower()
    except Exception:
        own = ""
    return next((w for w in stack or () if own and isinstance(w, dict) and w.get("hwnd") and w.get("pid")
                 and str(w.get("bundle_id") or "").lower() == own and not not_a_target(w)), None)


def _nothing_came_up(turn, app: str) -> bool:
    """The app that was opened has no window, and no other has come up since: what is in front is what was there."""
    from .. import platform

    titles = getattr(turn, "engine_titles", None)
    try:
        wins = platform.get().windows()
        stack = [w for w in wins.stack or () if isinstance(w, dict) and w.get("hwnd") and not not_a_target(w)]
    except Exception:
        return False
    return titles is not None and _opened_window(stack, app) is None \
        and all(int(w["hwnd"]) in titles for w in stack) \
        and (not_a_target(wins.front or {}) or int((wins.front or {}).get("hwnd") or 0)
             == int(getattr(turn, "engine_front_hwnd", 0) or 0))


def _elsewhere(app: str) -> Optional[dict]:
    """The window of an app that has none on the screen: on another Space, minimised or hidden (its largest: apps keep
    small helper windows there too). None: it has none, or this platform can't tell."""
    from .. import platform

    try:
        P = platform.get()
        if _opened_window(P.windows().stack, app) is not None:
            return None
        off = [w for w in getattr(P, "other_spaces", lambda: [])() if w.get("rect")]
    except Exception:
        return None
    return _opened_window(sorted(off, key=lambda w: -w["rect"][2] * w["rect"][3]), app)


async def _bring_back(app: str, tried: set) -> bool:
    """That window on the screen (platform.bring_back), each one asked for once. True: it is there now."""
    from .. import platform

    w = await asyncio.to_thread(_elsewhere, app)
    back = getattr(platform.get(), "bring_back", None)
    if w is None or w["hwnd"] in tried or not callable(back):
        return False
    tried.add(w["hwnd"])
    return bool(await asyncio.to_thread(back, w))


async def _shows_a_window(turn, app: str, say=None) -> bool:
    """Bug 155 (live, 25 Dec): an app that never shows a window was waited for in silence for up to 24 s, and the task
    would then have gone on in whatever was in front. The user is told while it is waited for; a menu-bar app gets no
    longer wait, since it may have no window at all. False: it has none, and the task can't go on in it."""
    from ..platform import apps

    if not _nothing_came_up(turn, app):
        return True
    tried: set = set()  # bug 159: open, with its window on another Space
    if await _bring_back(app, tried):
        return True
    try:
        tray = await asyncio.to_thread(apps.in_menu_bar, app)
    except Exception:
        tray = False
    if not tray:
        if say is not None:
            await say(f"Waiting for {app[:40]} to come up.")
        if await _wait_for_app_window(app, tried=tried) or not _nothing_came_up(turn, app):
            return True
    turn.engine_no_window = f"{app[:40]} is open in the menu bar. It has no window for me to work in." if tray else \
        f"{app[:40]} is open, but I couldn't bring its window to this screen. Go to it, then say \"continue\"." \
        if tried else f"I opened {app[:40]}, but it hasn't shown a window, so I've stopped."
    return False


async def _wait_for_app_window(app: str, limit_s: Optional[float] = None, tried: Optional[set] = None) -> bool:
    """An app just opened that hasn't shown a window in front yet: wait for its window anywhere (behind, on another
    monitor), up to limit_s. True once it's there (the rebind then brings it forward)."""
    from .. import platform

    t_end, tried = time.monotonic() + (APP_WAIT_S if limit_s is None else limit_s), set() if tried is None else tried
    while time.monotonic() < t_end:
        try:
            if _opened_window(platform.get().windows().stack, app) is not None:
                return True
        except Exception:
            return False
        if await _bring_back(app, tried):
            return True
        await asyncio.sleep(0.5)
    return False


def _opened_behind(turn, stack) -> Optional[dict]:
    """The browser window a page just opened in, wherever it is: its title changed to the new tab's, or it is a new
    window (live, 18 Dec: YouTube opened in a new Edge window behind Claude's, and Claude's was searched for videos)."""
    titles = getattr(turn, "engine_titles", None)
    if titles is None:
        return None
    for w in stack or ():
        h = int(w.get("hwnd") or 0)
        if h and w.get("pid") and not not_a_target(w) and _is_what_opened(w, ("browser", "")) \
                and titles.get(h) != str(w.get("title") or ""):
            return w
    return None


BEHIND_AFTER_S = 1.2  # what opened gets this long to come forward by itself before it is looked for behind


async def _wait_for_new_front(before: int, limit_s: float = FRONT_WAIT_S, want: tuple[str, str] = ("", ""),
                              turn=None) -> bool:
    """True once a new usable window is in front, and when the open said what it was (a page, an app), that kind of
    window: live, 18 Dec, a page opened behind the Calculator the user had been using, Calculator came to the front
    and the form was "filled" there. False if none came in time."""
    from .. import platform

    t0 = time.monotonic()
    t_end = t0 + limit_s
    while time.monotonic() < t_end:
        try:
            wins = platform.get().windows()
            front = wins.front or {}
        except Exception:
            return True
        hwnd = int(front.get("hwnd") or 0)
        if hwnd and hwnd != before and front.get("pid") and not not_a_target(front) and _is_what_opened(front, want):
            return True
        if turn is not None and time.monotonic() - t0 > BEHIND_AFTER_S:
            stack = getattr(wins, "stack", None)
            if (want[0] == "browser" and _opened_behind(turn, stack)) \
                    or (want[0] == "app" and (_opened_window(stack, want[1]) or _elsewhere(want[1]))):
                return False  # it is up, behind: no use waiting longer, it is brought forward
        await asyncio.sleep(0.25)
    return False


_APP_EXES = {"outlook": ("olk", "outlook"), "outlook (new)": ("olk",), "outlook (classic)": ("outlook",),
             "mail": ("olk", "hxoutlook"), "word": ("winword",), "excel": ("excel",), "powerpoint": ("powerpnt",),
             "spotify": ("spotify",), "microsoft edge": ("msedge",), "edge": ("msedge",), "chrome": ("chrome",),
             "google chrome": ("chrome",), "file explorer": ("explorer",), "notepad": ("notepad",),
             "whatsapp": ("whatsapp", "whatsapp.root"), "calculator": ("calculatorapp",), "settings": ("systemsettings",),
             "teams": ("ms-teams", "teams"), "onenote": ("onenote", "onenoteim"), "canva": ("canva",),
             "acrobat": ("acrobat",), "adobe acrobat": ("acrobat",)}


def minimised_windows() -> list:
    """The user's minimised windows: still open, though the window stack (what is on the screen) leaves them out.
    Live, 19 Dec: Steam was minimised, so "open steam" thought it wasn't open, launched it again, Steam stayed
    minimised and the task looked at nothing. Windows lists them; elsewhere the stack is all there is."""
    try:
        from ..platform import arrange

        return [w for w in arrange.windows() if isinstance(w, dict) and w.get("minimized")]
    except Exception:
        return []


_ACT_ON = re.compile(r"\b(?:close|quit|exit|minimi[sz]e|maximi[sz]e|hide|switch\s+to|go\s+(?:back\s+)?to|bring\s+up|"
                     r"focus(?:\s+on)?|scroll(?:\s+(?:down|up))?\s+(?:in|on))\s+(?:the\s+|my\s+|that\s+|this\s+)?"
                     r"(?P<what>[\w .+-]{2,40}?)(?:\s+(?:window|tab|app|file))?\s*(?:[.,!?]|$|\s+(?:and|then)\b)", re.I)
_DOC_KINDS = {"pdf": (".pdf",), "pdf file": (".pdf",), "spreadsheet": (".xlsx", ".xls", ".csv"),
              "excel file": (".xlsx", ".xls", ".csv"), "workbook": (".xlsx", ".xls"), "document": (".docx", ".doc"),
              "word file": (".docx", ".doc"), "doc": (".docx", ".doc"), "presentation": (".pptx", ".ppt"),
              "deck": (".pptx", ".ppt"), "ppt": (".pptx", ".ppt"), "slides": (".pptx", ".ppt"),
              "video": (" - youtube",), "youtube": (" - youtube",)}


def named_window(text: str, stack, front: dict) -> Optional[dict]:
    """The open window a request names to act on ("close the pdf", "minimise word", "close the youtube tab"), when
    the one in front isn't it; else None. By the app (app_window), or by the kind of file its title shows. Live, 23
    Dec: "close the pdf" with Excel in front said there was no PDF: it was open in an Edge window behind."""
    m = _ACT_ON.search(visible(text))
    if not m:
        return None
    what = fold(m.group("what"))
    what = re.sub(r"^(?:oculiz-?\w*\s+)?", "", what)
    ends = _DOC_KINDS.get(what)

    def is_it(w) -> bool:
        if not isinstance(w, dict):
            return False
        t = fold(w.get("title"))
        if ends:
            return any(e in t for e in ends)
        return app_window([w], what) is not None
    if is_it(front or {}):
        return None
    ok = [w for w in stack or () if isinstance(w, dict) and w.get("hwnd") and w.get("pid") and not not_a_target(w)
          and not w.get("overlay")]
    return next((w for w in ok if is_it(w)), None)


def app_window(stack, app: str):
    """The app's own top window in the stack (by its process, else a title ending in its name), or None."""
    a = fold(app)
    if not a:
        return None
    exes = _APP_EXES.get(a, (a.replace(" ", ""),))
    ok = [w for w in stack or () if isinstance(w, dict) and w.get("hwnd") and w.get("pid") and not not_a_target(w)
          and not w.get("overlay")]
    for w in ok:
        if fold(w.get("app")) in exes or program(w.get("process")) in exes:
            return w
    if a not in _APP_EXES:
        # Live, 22 Dec: "put the terminal window top left" found no "Terminal": Windows Terminal's process is
        # WindowsTerminal.exe, and no table can list every app. An app's process is named for it, with a maker's or
        # platform's word added or cut ("WindowsTerminal" for Terminal, "WhatsApp.Root", "ms-teams" for Teams): a
        # process name that holds the whole name, or that the name holds, as one word is that app's.
        want = letters(app)
        for w in ok:
            for got in (w.get("process"), w.get("app")):
                g = letters(str(got or "").split(".")[0])
                if len(want) >= 4 and len(g) >= 4 and (g.endswith(want) or g.startswith(want) or want.endswith(g)):
                    return w
    for w in ok:
        t = fold(w.get("title"))
        if t == a or t.endswith(" - " + a) or t.startswith(a + " - "):
            return w
    return None


def _bring_forward_what_opened(turn, browser: bool = False) -> None:
    """Nothing new came to the front after an open: the page opened in a browser window behind (or on another
    monitor), whose title changed to the new tab's. Bring that window forward, so the task works there."""
    from .. import platform

    titles = getattr(turn, "engine_titles", None) or {}
    try:
        P = platform.get()
        stack = P.windows().stack or []
    except Exception:
        return
    app = str(getattr(turn, "engine_opened_app", "") or "")
    turn.engine_opened_app = ""
    if app:
        # live, 18 Dec: "Open Outlook ..." with Outlook already open: the launch only asked Windows to show it, Windows
        # kept the Claude app in front, and Outlook was opened three times. The app's own window, forward.
        w = _opened_window(stack, app)
        if w is not None:
            try:
                shown = bool(P.show_window(w))
            except Exception:
                shown = False
            turn.engine_opened_hwnd = int(w.get("hwnd") or 0)
            turn.engine_opened_shown = shown
            return
    page = _opened_behind(turn, stack) if browser else None
    for w in [page] if page else stack:
        h = int(w.get("hwnd") or 0)
        if page or h and h in titles and str(w.get("title") or "") != titles[h] and w.get("pid") and not not_a_target(w):
            try:
                shown = bool(P.show_window(w))
            except Exception:
                shown = False
            turn.engine_opened_hwnd = h  # the window to work in, even if Windows kept it behind (_front_driver)
            turn.engine_opened_shown = shown
            return


async def _forward_opened(turn, say=None) -> None:
    """Speed: opening was the whole task ("open gmail"). What opened comes to the front, briefly waited for; no window
    is readied for driving (that is _rebind's job, when the task goes on)."""
    if DRIVER_FACTORY is not None:
        return
    before = int(getattr(turn, "engine_front_hwnd", 0) or 0)
    want = _opened_kind(turn)
    turn.engine_opened_kind = ""
    if getattr(turn, "engine_reused", False):
        turn.engine_reused = False
        return  # an app already open was brought forward by use_open
    if (before or want[0] == "app") and await _wait_for_new_front(before, limit_s=FORWARD_WAIT_S, want=want, turn=turn):
        turn.engine_opened_app = ""
        return
    if want[0] == "app" and not await _shows_a_window(turn, want[1], say):
        turn.engine_opened_app = ""
        return  # engine_no_window says why
    _bring_forward_what_opened(turn, browser=want[0] == "browser")


PAGE_WINDOW_S = 1.5  # with several browser windows: how long the opened page gets to show in one of them
PAGE_WINDOWS_MAX = 6


def _browser_windows(stack) -> list:
    """The browser windows in the stack, front first; on a Mac without the helper strips a browser keeps over them."""
    out = [w for w in stack or () if isinstance(w, dict) and w.get("hwnd") and w.get("pid") and not not_a_target(w)
           and _is_what_opened(w, ("browser", ""))]
    if _is_mac():
        from .. import macos

        out = [w for w in out if w.get("rect") and not macos.is_helper(w) and macos.main_window(w, out) is w]
    return out[:PAGE_WINDOWS_MAX]


async def _page_window(turn, url: str) -> Optional[dict]:
    """With several browser windows open, the one that shows the page just opened: on its site, and changed by the open
    (a new window, a new title) or on exactly that page. An older window on the same site is the user's own, never
    taken. None: one window, pages that can't be read (Windows today), or none shows it (a redirect to another site):
    the window in front is used, as before."""
    from .. import platform
    from ..tab_reuse import page_key, same_page

    want, titles = page_key(url), getattr(turn, "engine_titles", None) or {}
    if want is None:
        return None
    t_end = time.monotonic() + PAGE_WINDOW_S
    while True:
        try:
            P = platform.get()
            wins = _browser_windows(P.windows().stack)
            if len(wins) < 2:
                return None
            read = False
            for w in wins:
                got = str((await asyncio.to_thread(P.browser_page, w) or {}).get("url") or "")
                read = read or bool(got)
                key = page_key(got)
                if key and key[0] == want[0] and (same_page(got, url)
                                                  or titles.get(int(w["hwnd"])) != str(w.get("title") or "")):
                    return w
        except Exception:
            return None
        if not read or time.monotonic() >= t_end:
            return None
        await asyncio.sleep(0.25)


async def _rebind(turn, host, mode: Mode, say=None):
    """G1: the window in front after an open, ready to act on: the web lane's gate attached (act() and the gate).
    Jarvis: an app takes a moment to come up (Spotify, Word); until a new usable window is in front (not the one
    worked in before, not Oculiz's, not another app's overlay), look again, for up to FRONT_WAIT_S. None, and
    turn.engine_no_window says why, when the app shows none."""
    before = int(getattr(turn, "engine_front_hwnd", 0) or 0)
    want = _opened_kind(turn)
    turn.engine_opened_kind = ""
    reused = bool(getattr(turn, "engine_reused", False))
    turn.engine_reused = False
    if DRIVER_FACTORY is None and (before or want[0]) and not reused \
            and not await _wait_for_new_front(before, want=want, turn=turn):
        if want[0] == "app" and not await _shows_a_window(turn, want[1], say):
            turn.engine_opened_app = ""
            return None
        _bring_forward_what_opened(turn, browser=want[0] == "browser")
    url, turn.engine_opened_url = str(getattr(turn, "engine_opened_url", "") or ""), ""
    page = await _page_window(turn, url) if DRIVER_FACTORY is None and want[0] == "browser" and url else None
    if page is not None:
        from .. import platform

        turn.engine_opened_hwnd = int(page["hwnd"])  # the window to work in (_front_driver)
        try:
            P = platform.get()
            turn.engine_opened_shown = int((P.windows().front or {}).get("hwnd") or 0) == int(page["hwnd"]) \
                or bool(P.show_window(page))
        except Exception:
            turn.engine_opened_shown = False
    d = await _driver(turn, host, mode)
    if d is not None:
        from ..autopilot.turn import attach_gate

        attach_gate(d, turn, host)
    return d


class EngineHost:
    """loop.Host on the overlay: Autopilot's OverlayHost cards (answered only by their ids, from the user), plus the
    dry-run plan card (one button, Close).

    E1, spoken replies: every line the engine tells the user goes through the companion's own voice output
    (loop._say: the overlay's caption line, then speech.LineSpeaker, which follows the voice settings and the mute
    switch). No other speech path. That covers answers and done lines, refusals, the stop and limit lines, the plan
    card's summary, an ask's question and a confirm card's question. A line that comes before a card is spoken without
    waiting for it to finish, so the card shows at once."""

    def __init__(self, turn, host, driver=None) -> None:
        from ..autopilot.turn import OverlayHost

        self.turn, self.host = turn, host
        self.ui = OverlayHost(turn, host, driver)
        self._preview: list = []
        self.live_task: Optional[str] = None  # E8: this request is a live session's do_task
        self.go = False  # Jarvis: the user clicked "Do it for me" on the dry-run plan card

    # -- E2: show before doing (the driving overlay's ring; driving-bar.js, state "show") ---------------------------

    def _ring(self, target: dict, ms: int) -> None:
        from ..autopilot.desktop.handoff import overlay_rect

        self.turn.emit({"type": "driving", "state": "show", "id": "", "screen": overlay_rect(target["screen"]),
                        "text": str(target.get("label") or "")[:80], "ms": ms})

    def unring(self) -> None:
        self.turn.emit({"type": "driving", "state": "show_off", "id": ""})

    def point(self, target: dict) -> None:
        """Oculiz's pointer to where it acts, with no ring and no wait (a scroll: driving-bar.js, state "point")."""
        from ..autopilot.desktop.handoff import overlay_rect

        self.turn.emit({"type": "driving", "state": "point", "id": "", "screen": overlay_rect(target["screen"])})

    def pointer_off(self) -> None:
        """The task is over: Oculiz's pointer goes (it stays up while the task runs)."""
        self.turn.emit({"type": "driving", "state": "pointer_off", "id": ""})

    # -- Freefall parity: Guide ink (driving-bar.js, state "ink" / "ink_off") ----------------------------------------

    def ink(self, shape: dict) -> None:
        """Draw one shape (loop.ink_shape: point, box, circle, arrow, highlight) on the overlay, in its own pixels.
        It stays until a clear line, the next Guide step, or INK_MS."""
        from ..autopilot.desktop.handoff import overlay_rect

        out = {"kind": str(shape.get("kind") or "box"), "text": str(shape.get("text") or "")[:80]}
        if shape.get("screen"):
            out["screen"] = overlay_rect(shape["screen"])
        if shape.get("a") and shape.get("b"):
            a = overlay_rect([shape["a"][0], shape["a"][1], 1, 1])
            b = overlay_rect([shape["b"][0], shape["b"][1], 1, 1])
            out["a"], out["b"] = a[:2], b[:2]
        self.turn.emit({"type": "driving", "state": "ink", "id": "", "shape": out, "ms": INK_MS})

    def clear_ink(self) -> None:
        self.turn.emit({"type": "driving", "state": "ink_off", "id": ""})

    async def show(self, target: dict) -> None:
        """Acting modes: ring the target for SHOW_S, then the action runs (the ring goes when it's done)."""
        self._ring(target, int(SHOW_S * 1000) + 400)
        await asyncio.sleep(SHOW_S)

    def preview(self, targets: list) -> None:
        self._preview = [t for t in targets if t and t.get("screen")][:PREVIEW_MAX]

    async def _cycle(self) -> None:
        """Dry run: while the plan card is up, ring each planned target in turn, again and again."""
        if not self._preview:
            return
        while True:
            for t in self._preview:
                self._ring(t, int(PREVIEW_EACH_S * 1000))
                await asyncio.sleep(PREVIEW_EACH_S)

    @property
    def said(self) -> list[str]:
        return self.ui.said

    async def speak(self, text: str, *, wait_s: float = 30) -> None:
        from .. import loop as agent_loop
        from . import live

        text = "\n".join(x for x in (" ".join(y.split()) for y in str(text or "").split("\n")) if x)
        if not text:
            return
        self.ui.said.append(text)
        if self.live_task is not None or live.active():
            # E8: live talk speaks for the engine. Its lines show as captions here and go back as do_task's result.
            live.progress(self.live_task, text)
            self.turn.emit({"type": "line", "id": f"{getattr(self.turn, 'turn_id', 'e')}-live{len(self.ui.said)}",
                            "text": text})
            return
        try:
            await agent_loop._say(self.turn, self.host, text, wait_s)
        except Exception:
            self.turn.emit({"type": "notice", "message": text})

    async def plan_card(self, lines: Sequence[str]) -> None:
        shown = [str(x)[:120] for x in lines][:16] or ["Nothing to do on this screen."]
        await self.speak(plan_summary(lines), wait_s=0)
        cycler = asyncio.ensure_future(self._cycle())
        offer = hands_unanswered() and any(str(x).startswith("  ") for x in lines)
        choices = ([{"answer": "do_it", "label": "Do it for me"}] if offer else []) + \
            [{"answer": "dismiss", "label": "Close"}]
        try:
            answer = await self.ui._card(("do_it", "dismiss") if offer else ("dismiss",),
                                         {"kind": "engine_plan", "summary": "Dry run: what I would do",
                                          "lines": shown, "choices": choices})
            # Jarvis: the user's own click on "Do it for me" is the consent (a card answer, never words from a page
            # or a model); entry._run then does the task for real.
            self.go = answer == "do_it"
        finally:
            cycler.cancel()
            if self._preview:
                self.unring()

    async def confirm(self, card_text: str) -> bool:
        await self.speak(card_text, wait_s=0)
        return await self.ui.confirm(card_text, source="")

    async def say(self, text: str) -> None:
        await self.speak(text)

    def status(self, state: str) -> None:
        """What the card shows while it works ("searching"): the answer takes its place."""
        self.turn.emit({"type": "status", "state": state})

    async def hand_over(self, line: str) -> bool:
        """A step only the user can do: the "I did it / Stop" card. True once they say it is done."""
        await self.speak(line, wait_s=0)
        return await self.ui.hand_to_user("engine", line, timeout_s=HAND_OVER_S) == "done"

    async def ask(self, question: str, choices: Sequence[str]) -> Optional[str]:
        await self.speak(question, wait_s=0)
        return await self.ui.ask(question, choices)

    async def ask_open(self, question: str) -> Optional[str]:
        """An open question: the user's own words (a question card), or None for Stop. A screen without that card
        gets the old one (Done, carry on / Stop)."""
        await self.speak(question, wait_s=0)
        own = getattr(self.ui, "ask_open", None)
        if callable(own):
            return await own(question)
        from ..autopilot.translator import CARRY_ON, STOP_CHOICE

        return await self.ui.ask(question, (CARRY_ON, STOP_CHOICE))


class PlayHost:
    """E9: the engine's play command through the play lane's own steps (play.prepare, find, open_found, open_results),
    on this companion turn: act() and the gate, profile "play", the site seeded as the play lane seeds it, the Spotify
    app when installed, F2's tab reuse. Nothing is copied from the play lane."""

    def __init__(self, turn, host) -> None:
        self.turn, self.host = turn, host

    async def find(self, site: str, q: str, dry: bool = False) -> dict:
        from .. import play

        play.prepare(self.turn, site)
        return await play.find(self.turn, self.host, site, q, dry=dry)

    async def open(self, site: str, url: str) -> dict:
        from .. import play

        return await play.open_found(self.turn, self.host, site, url)

    async def open_results(self, site: str, q: str) -> str:
        from .. import play

        return await play.open_results(self.turn, self.host, site, q)


class FilesHost:
    """G4: the engine hands a file or settings task to the Files terminal through the old Files lane's own hand-off,
    session._files_now: _files_prep (the folder, the task's Files memory, the rules fast path, the scope from the
    user's words), then the FILES profile's loop: the terminal with approved folders and the folder card, tiers,
    plan cards, F85/F94/F97 cards, undo, packs P1-P10 and their switches, oculiz doc/sheet, settings, screenshots,
    opening an app, folder or file. The user's own words stay the request; the model's "what" never widens a scope.
    Files says its own lines and shows its own cards. Nothing here is copied from it."""

    def __init__(self, turn, host) -> None:
        self.turn, self.host = turn, host

    async def run(self, what: str, work: bool = False, screen: bool = False) -> dict:
        """screen: the engine may do on the screen what Files has no built-in way to do; Files then hands it back
        (outcome "unable", with "why" and "tried") instead of saying it can't."""
        from .. import session

        t = self.turn
        before = len(getattr(t, "said_lines", []) or [])
        t.files_refused = False
        t.files_screen, t.files_unable = screen, None
        t.files_now = what
        t.files_step = what  # one step of the engine's task: Files does only it (terminal/engine._user)
        t.work = work  # `make`: a finished thing to write; Oculiz AI writes it with its strongest model
        if not str(getattr(t, "user_text", "") or "").strip():
            t.user_text = what  # never an empty REQUEST (session._engine_setup normally gives the user's own words)
        try:
            await session._files_now(t)
        finally:
            t.files_now = None
            t.files_step = None
            t.work = False
            t.files_screen = False
            try:
                t.tr.set_path("engine")
            except Exception:
                pass
        said = list((getattr(t, "said_lines", []) or [])[before:])
        term = (t.tr.rec.get("terminal") or {}) if hasattr(t, "tr") else {}
        unable = getattr(t, "files_unable", None)
        if unable:
            return {"outcome": "unable", "said": said, "ended": "unable", **unable}
        outcome = "cancelled" if getattr(t, "files_refused", False) else str(t.tinfo.get("outcome") or "")
        return {"outcome": outcome, "said": said, "ended": str(term.get("ended") or "")}


class JobsHost:
    """Jarvis: the engine hands longer work to a background job (agents/jobs.start, source "companion"). The orb
    shows that a job started (the handoff event, as the old companion's handoff shows it) and its toast says when
    it's done; the Jobs page has its plan, its questions and its files."""

    def __init__(self, turn, host) -> None:
        self.turn, self.host = turn, host

    async def start(self, task: str) -> dict:
        from ...agents import jobs

        from ..tasks import title_of

        title = title_of(task.split("\n")[0])  # cut at a word, never mid-word ("and on the Mon", live 23 Dec)
        job = await jobs.start(task, title, source="companion")
        try:
            self.turn.emit({"type": "handoff", "job": job["id"], "title": job["title"]})
        except Exception:
            pass
        return job


class OpenHost:
    """G1/G2: the engine opens a site or an app without a window to drive: act() and the gate (profile autopilot).
    A page goes through act()'s open_url (F2's tab reuse); an app through the terminal's own app launch
    (desktop.driver.launch_app). A site the words named is seeded into the task's scope first, as the play lane does.
    Returns "ok", or why not."""

    def __init__(self, turn, host) -> None:
        self.turn, self.host = turn, host
        self.reused = False  # the last open_app only brought a window already open forward

    @property
    def no_window(self) -> str:
        """What to tell the user when the app just opened shows no window ("" when it does)."""
        return str(getattr(self.turn, "engine_no_window", "") or "")

    def near(self, name: str) -> list[str]:
        from ..platform import apps

        return apps.near(name)

    async def open_url(self, url: str, named: bool = False) -> str:
        from urllib.parse import urlsplit

        from .. import act as act_mod
        from ..autopilot.loop import seed_gate_scope
        from ..autopilot.types import PROFILE_NAME

        from . import private

        app = await self._installed_app_for(url)
        if app is not None:  # Jarvis: the service's app is on this computer: work there, not in the browser
            name, address = app
            if not address:
                return await self.open_app(name, named)
            url = address
        if not private.allows_pages() and app is None:
            return "private"  # Private mode: the shared app isn't a browser, so no page opens
        from .. import sites

        addr = sites.app_address(url)  # an app address (spotify:…) is judged as its web page: seed that page's site
        page = addr[1] if addr and addr[1] else url
        host = (urlsplit(page).hostname or "").lower().removeprefix("www.")
        if named and host:
            seed_gate_scope(getattr(self.turn, "task", None), {host})
        if not addr:
            self.turn.engine_opened_kind = "browser"  # the rebind waits for a browser window, not just any new one
            self.turn.engine_opened_url = page  # and, of several, takes the one that shows this page
        await self._before_it_opens()
        res = await act_mod.act(self.turn, self.host, act_mod.Action("open_url", {"url": url}), profile=PROFILE_NAME)
        return "ok" if res.ok else str(res.status)

    async def _before_it_opens(self) -> None:
        """With nothing of the user's in front no look noted what is on the screen: noted now, to tell what comes up."""
        if not getattr(self.turn, "engine_front_hwnd", 0):
            await asyncio.to_thread(note_windows, self.turn)

    async def _installed_app_for(self, url: str):
        """(app name, address) when the page's service has its app installed and the user's words don't ask for the
        browser; else None."""
        from .. import sites
        from ..platform import apps

        got = sites.app_for_web(url, str(getattr(self.turn, "user_text", "") or ""))
        if got is None:
            return None
        try:
            found = await asyncio.to_thread(apps.find_app, got[0])
        except Exception:
            found = None
        return got if found else None

    def can_open(self, name: str) -> bool:
        """Something open_app has a way to open: an app installed here, one with a window open now (run from another
        folder), or one whose website is known (the terminal's launch offers that on its card, F268)."""
        from .. import platform, sites
        from ..platform import apps

        if apps.find_app(name, exact=True) or sites.web_for_app(name):
            return True
        want = fold(name)
        return any(isinstance(w, dict) and want and want in (fold(w.get("app")), program(w.get("process")))
                   for w in [*(platform.get().windows().stack or ()), *minimised_windows()])

    def installed(self, name: str) -> bool:
        """An app here goes by exactly this name."""
        from ..platform import apps

        return bool(apps.find_app(name, exact=True))

    def use_open(self, name: str) -> bool:
        """Live, 18 Dec: "use Calculator to work out 845 times 37" launched a second Calculator exactly over the one
        already open (same place, same size, same process); presses then went to the wrong copy and the sum came out
        wrong. An app that already has a window is used as it is: that window comes forward and the task works in it
        (both platforms: the platform layer's window list and show_window)."""
        from .. import platform

        try:
            P = platform.get()
            w = app_window(P.windows().stack, name) or app_window(minimised_windows(), name)
        except Exception:
            return False
        if w is None:
            return False
        try:
            shown = bool(P.show_window(w))  # restored if minimised (both platforms' show_window)
        except Exception:
            shown = False
        if not shown and w.get("minimized"):
            return False  # still not on the screen: opened as any app is
        self.turn.engine_opened_hwnd = int(w.get("hwnd") or 0)  # the window to work in (_front_driver)
        self.turn.engine_opened_shown = shown
        self.turn.engine_reused = True  # the rebind doesn't wait for a new window: none is coming
        return True

    async def open_app(self, name: str, named: bool = False) -> str:
        from ..autopilot.desktop.driver import launch_app
        from ..autopilot.types import PROFILE_NAME
        from . import private

        if not private.allows_app(name):
            return "private"  # Private mode: only the shared app opens
        self.reused, self.turn.engine_no_window = False, ""
        if self.use_open(name):
            self.reused = True  # its window came forward as it was: nothing new was opened (the engine says so)
            return "ok"
        await self._before_it_opens()
        self.turn.engine_opened_app = name  # the rebind finds its window if Windows keeps it behind
        reason = await launch_app(self.turn, self.host, name, profile=PROFILE_NAME, user_asked=named)
        return "ok" if not reason else reason


def plan_summary(lines: Sequence[str]) -> str:
    """The plan card's spoken line, written by code: how many steps, and that nothing was clicked."""
    steps = [x for x in lines if not str(x).startswith("  ")]
    cmds = [x for x in lines if str(x).startswith("  ")]
    n = len(steps) or len(cmds)
    asks = sum(1 for x in cmds if "would ask you first" in str(x))
    if not n:
        return "I don't see anything to do on this screen. Nothing was clicked."
    line = f"Here's my plan: {n} step{'s' if n != 1 else ''}."
    if asks:
        line += f" {asks} of them would ask you first."
    return line + " This was a dry run, so nothing was clicked."


async def _office(turn, words: str, mode: Mode):
    """The open PowerPoint, Excel or Word document this request is about (platform/office_live.py), else None. Work in
    it goes through the app itself, so no window is looked at or raised and the user's own typing never stops it."""
    from ..platform import office_live
    from . import private

    if mode == Mode.GUIDE or not office_live.available():
        return None
    if _names_another_window(words):
        # live, 23 Dec round 5: "close the pdf" with Excel in front was worked in the Excel workbook (the Office path
        # takes the document in front first): the request names another open window, so it is done there
        return None
    try:
        path = await asyncio.to_thread(office_live.pick, words, str(getattr(getattr(turn, "task", None), "work_office",
                                                                            "") or ""))
        if not path:
            return None
        host = direct_mod.OfficeHost(turn, path, words)
        return host if private.allows_app(host.app) else None
    except Exception:
        log.exception("looking for an open Office document failed")
        return None


def _names_another_window(words: str) -> bool:
    """The request names an open window that isn't the one in front (named_window), so not the front document."""
    from .. import platform

    try:
        wins = platform.get().windows()
        return named_window(words, getattr(wins, "stack", None) or [], wins.front or {}) is not None
    except Exception:
        return False


def _in_background(inst, in_settings: str = "") -> bool:
    if inst.kind == "play" and inst.site == "spotify":
        from ..platform import spotify

        return spotify.available()
    if inst.kind == "settings":
        # a Settings or Control Panel window in front is clicked through (loop._page); Control Panel itself just opens
        return not in_settings or inst.text in ("Control Panel", "Settings")
    return inst.kind in ("media", "direct")


async def run(turn, host, words: str) -> Optional[EngineResult]:
    from . import live

    turn.tr.set_path("engine")
    live_task = live.claim(words)  # E8: a live session's do_task: its result goes back to the live model
    try:
        return await _run(turn, host, words, live_task)
    except BaseException:
        live.report(live_task, "error")
        raise


async def _run(turn, host, words: str, live_task: Optional[str], again: bool = False) -> Optional[EngineResult]:
    global RUNNING, LAST_TASK, LAST_EXCHANGE
    from . import live

    started = time.monotonic()
    ui = EngineHost(turn, host)
    said_before = len(getattr(turn, "said_lines", None) or [])  # Files speaks its own lines on the turn
    ui.live_task = live_task
    try:  # "use Claude", "switch to Gemini", "go back to auto": the AI that answers changes; nothing else runs
        from . import model_switch

        switched = await model_switch.handle(words)
    except Exception:
        switched = None
    if switched:
        await ui.say(switched)
        turn.tinfo["outcome"] = "answered"
        live.report(live_task, "done", switched)
        return None
    if not config.disclosure_seen():
        if not await _first_card(ui):
            await ui.say(DISCLOSURE_LINE)
            turn.tinfo["outcome"] = "answered"
            live.report(live_task, "not_allowed", DISCLOSURE_LINE)
            return None
        config.set_disclosure_seen()
        grant_hands()
    mode = modes.effective()
    try:  # E9, fast: the kept-alive connection to Oculiz's server, opened before the first call (F59)
        from ...clients import oculiz_conn

        oculiz_conn.warm()
    except Exception:
        pass
    inst = instant_mod.match(words)
    in_settings = ""
    if inst is None or inst.kind in ("settings", "open", "open_site"):
        from ..platform import settings_pages

        in_settings = await asyncio.to_thread(settings_pages.in_front)
        if in_settings and (inst is None or inst.kind == "open"):
            key = settings_pages.match(direct_mod.clean(words), inside=True)  # "go to storage", in the Settings window
            if key:
                inst = instant_mod.Instant("settings", commands=(direct_mod.Call("page", key),), text=key)
    backup = inst if instant_mod.is_backup(inst) else None
    inst = None if backup is not None else inst  # opening is the planner's: the rule waits in case it can't be reached
    # what is done in the background (a player's controls, a setting, a song in the Spotify app) needs no window:
    # never choose or bring one forward for it
    office = None if inst is not None else await _office(turn, words, mode)
    driver = None if office is not None or (inst is not None and _in_background(inst, in_settings)) \
        else await _driver(turn, host, mode, here=inst is not None and inst.kind in HERE_KINDS)
    if driver is not None and DRIVER_FACTORY is None and _accessibility_missing():
        # Live, 20 Dec, a real build: with Accessibility off every look read 0 controls and the engine spent about 7
        # credits clicking blind by pixel. Without it nothing on a screen can be read or clicked: say so, once, free.
        try:
            await driver.close()
        except Exception:
            pass
        driver = None
        turn.screen_line = ACCESSIBILITY_LINE
    if driver is None:
        # G1: nothing usable in front (no window, Oculiz's own, one that can't be read). The request still runs:
        # answers, asks, opening a site or an app, play and screen-free instant commands; a screen command gets
        # one line asking to bring the window forward. Never refused up front.
        from .nowindow import NoWindow

        line = getattr(turn, "screen_line", "") or ""
        driver = NoWindow(turn, why="own" if line == OWN_WINDOW_LINE else "none", line=line)
    from ..autopilot.turn import attach_gate

    attach_gate(driver, turn, host)
    ui = EngineHost(turn, host, driver)
    ui.live_task = live_task
    if PLANNER_FACTORY is not None:
        planner = PLANNER_FACTORY()
    else:
        from .models import BrainPlanner

        planner = BrainPlanner()
    if QUICK_FACTORY is not None:
        quick = QUICK_FACTORY()
    else:
        from .models import make_quick

        quick = make_quick()
    kill = KillSwitch(release=getattr(driver, "release_all", None), cancel=getattr(turn, "cancel", None))
    eng = Engine(goal=words, driver=driver, planner=planner, host=ui, mode=mode,
                 actor=GateActor(turn, host, driver) if modes.acts(mode) else None, quick=quick, kill=kill,
                 task_id=f"eng-{getattr(turn, 'turn_id', '') or int(time.time())}", last_task=LAST_TASK,
                 earlier=earlier_request(turn, words),
                 last_exchange=LAST_EXCHANGE if LAST_EXCHANGE and time.time() - LAST_EXCHANGE["at"] < FOLLOW_UP_S
                 else None, answered=answers.given(_task_id(turn)),
                 live=config.live_on(), instant=inst or backup, pointer=POINTER,
                 player=PLAYER_FACTORY(turn, host) if PLAYER_FACTORY is not None else PlayHost(turn, host),
                 opener=OPENER_FACTORY(turn, host) if OPENER_FACTORY is not None else OpenHost(turn, host),
                 rebind=lambda: _rebind(turn, host, mode, ui.say), forward=lambda: _forward_opened(turn, ui.say),
                 files=FILES_FACTORY(turn, host) if FILES_FACTORY is not None else FilesHost(turn, host),
                 jobs=JOBS_FACTORY(turn, host) if JOBS_FACTORY is not None else JobsHost(turn, host),
                 direct=lambda call, named: direct_mod.run(call, turn, host, named=named), office=office)
    RUNNING = eng
    try:
        res = await eng.run()
    finally:
        RUNNING = None
        ui.unring()
        ui.pointer_off()
        remember_task_window(turn, eng.driver, eng.acted, eng.acted_at)
        if office is not None:
            try:
                await office.close()
            except Exception:
                log.exception("closing the Office work failed")
        try:
            await eng.driver.close()  # the driver it ended with (G1: a rebind may have changed it)
        except Exception:
            log.exception("engine driver close failed")
    if ui.go and res.outcome == PLANNED and not again and grant_hands() == Mode.DRIVE:
        return await _run(turn, host, words, live_task, again=True)  # "Do it for me": the same request, done for real
    if res.outcome in (DONE, PLANNED) and not eng.routine_action and res.tasks.commands():
        LAST_TASK = {"goal": words, "steps": res.tasks.card_lines(), "opened": res.tasks.opened()}  # E3: what `routine save` keeps (scrubbed then)
    elif eng.routine_action == "run" and res.outcome in (DONE, PLANNED):
        LAST_TASK = {"goal": eng.goal, "steps": res.tasks.card_lines(), "opened": res.tasks.opened()}
    if res.outcome != PLANNED and res.line and res.line not in ui.said:
        await ui.say(res.line)
    # Live, 19 Dec: "what transition would suit this deck" -> "A subtle Fade…", then "add it to all slides" asked which
    # one: the next turn knew the question, never the answer. The last exchange is kept, answers included.
    # Files (and other lanes the engine hands to) say their own lines on the turn: those count as the reply too
    # (live, 19 Dec: after "find the file called notes test", "what's in it" answered about the video on screen)
    files_said = [str(x) for x in (getattr(turn, "said_lines", None) or [])[said_before:] if x]
    reply = res.line or (ui.said[-1] if ui.said else "") or " ".join(files_said[-2:])
    if res.outcome != PLANNED:
        # a try that was stopped or failed is no answer, but what it found on the web still is one
        answers.keep(_task_id(turn), words, reply if res.outcome == DONE else "", tuple(eng.found))
    if res.outcome != PLANNED and reply:
        LAST_EXCHANGE = {"words": words, "reply": reply[:600], "at": time.time()}
    live.report(live_task, res.outcome, res.line if res.outcome != PLANNED else plan_summary(res.tasks.card_lines()))
    turn.tinfo["outcome"] = OUTCOME.get(res.outcome, "error")
    turn.tinfo["engine"] = {"mode": res.mode.value, "outcome": res.outcome, "looks": res.looks, "acted": res.acted,
                            "ms": int((time.monotonic() - started) * 1000)}
    return res


def escape(at: Optional[float] = None) -> bool:
    eng = RUNNING
    return bool(eng is not None and eng.escape(at))


def stop(reason: str = "user") -> bool:
    eng = RUNNING
    if eng is None:
        return False
    eng.stop(reason)
    return True
