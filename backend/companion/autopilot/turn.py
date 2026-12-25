"""One routed "autopilot" turn: the Autopilot loop, wired to the companion (UIX-Z, Z2). Ships off.

session.py calls `run(turn, host)` only when the router returned profile "autopilot", which it does only when the
request's `autopilot` flag is set, and session sets that flag only from `settings.autopilot_enabled()`, read at each
turn (never from words, a model, a page or a file). `run` reads the setting once more before anything is made.

    driver    DRIVER_FACTORY (tests: a FakeDriver). The default is the web lane's own browser window, on an installed
              Chrome or Edge or an already-installed Chromium: this never downloads one (install.ensure_browser, which
              asks first, is the only way to get Chromium, and is never called from a turn).
    decider   DECIDER_FACTORY (tests: a scripted model). The default is decide.BrainDecider (x-oculiz-kind:
              autopilot_decide, F227's worker route).
    host      OverlayHost: the overlay's own cards over act.CONFIRMS (confirm, plan, stuck), speech through the
              companion's _say, and the driver's pause for "carry on".
    trace     the turn's trace (loop.TurnTraceSink): redacted, as for every turn.
    did       "What Oculiz did" (terminal/did.py): one line per change, written by code.
    activity  one Activity entry per finished task: ids and counts only (task id, state, reason code, steps). Never the
              request's words, a typed value or page text.

Saved details (F239, UIX-T): only with the profile switch on (autopilot/profile_wire.py): the field names go to Decide,
the values show once on the plan card, and a value is typed only after the card's yes, through profile_data.fill.
Switch off: nothing reads the saved profile file. The browser (F240): an installed Chrome or Edge first, else Oculiz's
own Chromium if already there; no download from a turn.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable, Optional, Sequence

from ...same_name import fold
from ... import settings
from .. import act as act_mod
from . import errors
from .decide import BrainDecider
from .loop import Autopilot, TaskResult, TurnTraceSink

log = logging.getLogger("oculiz.autopilot.turn")

DriverFactory = Callable[[object], Awaitable[object]]
DRIVER_FACTORY: Optional[DriverFactory] = None  # tests; None: the user's own screen (_your_screen_driver)
DECIDER_FACTORY: Optional[Callable[[], object]] = None  # None: BrainDecider
CARRY_ON_MAX_S = 300.0  # a pause longer than the task's own limit ends it
# H1: Oculiz never opens a window of its own; with nothing on the user's screen it can drive, it says so
CANT_HERE_LINE = "I can't do that on your screen from here. Open the app or page it's in, then ask me again."
OTHER_TAB_LINE = "I opened the page, but its tab isn't the one in front. Switch to it, then ask me again."
BRING_FRONT_LINE = "Bring your {site} tab to the front in your browser, then ask me again."
# W1: names a window title uses for a site whose host doesn't say it (Gmail's tab title says "Gmail", not "google")
SITE_TITLE_NAMES = {"mail.google.com": ("gmail",), "docs.google.com": ("google docs", "docs"),
                    "drive.google.com": ("google drive", "drive"), "web.whatsapp.com": ("whatsapp",),
                    "outlook.live.com": ("outlook",),
                    "outlook.office.com": ("outlook",), "music.youtube.com": ("youtube music",)}
_GENERIC_LABELS = {"www", "m", "com", "co", "in", "org", "net", "io", "app", "web", "uk", "us", "edu", "gov"}


def page_unread(P, window: dict) -> str:
    """W1: why this browser window's page address can't be read ("" when it can: macOS Accessibility today, not on
    Windows yet). A code for the trace, never the address."""
    try:
        pg = P.browser_page(window)
    except Exception:
        return "read_failed"
    if not pg:
        return "no_page"
    url = str(pg.get("url") or "").lower()
    return "" if url.startswith(("http://", "https://")) else "not_a_web_page" if url else "no_address"


def page_readable(P, window: dict) -> bool:
    return not page_unread(P, window)


def site_names(host: str) -> tuple:
    """What a window title would say for a site: its known title names, else its own labels (mail.example.com ->
    "example")."""
    h = (host or "").lower().removeprefix("www.")
    if h in SITE_TITLE_NAMES:
        return SITE_TITLE_NAMES[h]
    labels = [x for x in h.split(".") if x and x not in _GENERIC_LABELS and len(x) >= 3]
    return tuple(labels[-1:]) if labels else ()


def title_shows(window: dict, host: str) -> bool:
    """W1: the window's title plausibly shows that site (its name in the title)."""
    t = f" {fold((window or {}).get('title'))} "
    return any(n in t for n in site_names(host))


def _wanted_host(turn) -> str:
    from .browser import driver as bdriver
    from .loop import start_url

    site = str(getattr(turn, "intent_site", "") or "")
    if site:
        return bdriver.host_of(f"https://{site}") or site
    url = _task_page(turn) or start_url(str(getattr(turn, "user_text", "") or ""))
    return bdriver.host_of(url) if url else ""
OWN_BROWSER_WAIT_S = 5.0
PLAY_PICK_LINE = "Here are the results on {name}: pick the one you want."
OWN_BROWSER_FACTORY: Optional[DriverFactory] = None  # tests: a fake BrowserDriver; None: _own_browser_driver
CHOICE_IDS = tuple(f"choice_{i}" for i in range(5))  # the overlay's choice card shows five at most
# The task's end state -> the turn trace's outcome (its usual words; the task's own state and reason are in the
# Activity entry and the trace's autopilot steps).
OUTCOME = {"done": "answered", "stopped": "cancelled", "cancelled": "cancelled", "handed_to_guide": "answered",
           "handed_to_user": "answered"}


def attach_gate(driver, turn, host) -> None:
    """F237: a lane that acts outside act() (the web lane) gets the trust gate (autopilot/gated.py)."""
    if hasattr(driver, "gate"):
        from . import gated

        driver.gate = gated.Gate(turn, host)


async def _your_screen_driver(turn, host=None):
    """H1: the driver for this task on the user's own screen, or None (said by the caller, nothing opened).
    1. A web task (the words or the intent name a site, or the task has a page): the user's browser, in the tab this
       task opened (PR B's _own_browser_driver: Safari, Chrome, Edge, Arc, Brave; it opens the page through act() when
       needed). A play turn stops there if it can't (its results page stays).
    2. Otherwise, or a browser Oculiz can't read the page of (Firefox, others, Windows): the app in front, by the
       desktop driver (its Accessibility tree; H0's screenshot path where the tree gives nothing usable).
    3. Nothing in front that can be driven: None."""
    from .. import platform
    from .browser import driver as bdriver
    from .desktop.driver import DesktopDriver
    from .loop import start_url

    goal = str(getattr(turn, "user_text", "") or "")
    play = bool(getattr(turn, "play_results", ""))  # a play turn's results page is in the user's browser: web
    web = bool(play or getattr(turn, "intent_site", "") or start_url(goal) or _task_page(turn))
    if web:
        d = await (OWN_BROWSER_FACTORY or _own_browser_driver)(turn, host)
        if d is not None or play:
            return d
    try:
        front = platform.get().windows().front or {}
    except Exception:
        front = {}
    if not front.get("hwnd") or not front.get("pid"):
        return None
    bundle = str(front.get("bundle_id") or front.get("process") or "")
    if bdriver.supported(bundle):
        P = platform.get()
        unread = page_unread(P, front)
        if unread:
            # W1 (Shahbaz's Windows run: Gmail in Edge): the page address can't be read (Windows today), so the
            # window in front runs as an app (its UIA/AX tree; H0's screenshot where the tree gives nothing), never
            # another tab. A site the words name must plausibly be that window (its title says so); else ask.
            want = _wanted_host(turn) if web else ""
            if want and not title_shows(front, want):
                names = site_names(want)
                turn.screen_line = BRING_FRONT_LINE.format(site=(names[0].strip(" /").title() if names else want))
                return None
            d = DesktopDriver(turn, dict(front))
            d.page_unread = unread
            return d
        if web:
            # the task's site was opened (or tried) and its tab isn't the one in front: never another tab of the
            # user's; say what to do
            turn.screen_line = OTHER_TAB_LINE
            return None
        # H1: no page or site for this task ("click the second video" with YouTube in front): the tab in front
        return bdriver.BrowserDriver(turn, dict(front), bundle=bundle)
    return DesktopDriver(turn, dict(front))


def _task_page(turn) -> str:
    from .. import convlog

    task = getattr(turn, "task", None)
    return convlog.working_state(task).get("page", "") if task is not None else ""


async def _own_browser_driver(turn, host=None, *, sleep=asyncio.sleep, wait_s: float = OWN_BROWSER_WAIT_S):
    """PR B: the user's own browser. The tab the task already opened (its working state's page, with a supported browser
    in front), else code opens the task's page, or the site the words name, in the default browser through act() and
    the gate, and waits for that browser's window. None (Oculiz's own window then) for an unsupported browser, a
    page Accessibility can't read (Windows until its UIA read is done), or nothing to open."""
    from .. import convlog, platform
    from . import scope as ap_scope
    from .browser import driver as bdriver
    from .loop import seed_gate_scope, start_url

    P = platform.get()
    miss = ["timeout"]

    def bare(host: str) -> str:
        return (host or "").lower().removeprefix("www.")

    async def look(want: str):
        """(window, bundle) when the front window is a supported browser showing `want`'s host, else (None, "") with
        miss[0] set to why: front_not_supported, page_unreadable, other_host, timeout (nothing in front)."""
        try:
            front = P.windows().front or {}
        except Exception:
            front = {}
        if not front:
            miss[0] = "timeout"
            return None, ""
        bundle = str(front.get("bundle_id") or front.get("process") or "")
        if not bdriver.supported(bundle):
            miss[0] = "front_not_supported"
            return None, ""
        # PR F: Chrome's page is readable as it is (checked on Chetan's Chrome); no switch is ever set on a browser
        pg = await asyncio.to_thread(P.browser_page, front)
        url = str((pg or {}).get("url") or "")
        if not pg or not url.lower().startswith(("http://", "https://")):
            miss[0] = "page_unreadable"
            return None, ""
        if not want or bare(bdriver.host_of(url)) != bare(want):
            miss[0] = "other_host"
            return None, ""
        return front, bundle

    def bind(win, bundle):
        miss[0] = ""
        return bdriver.BrowserDriver(turn, win, bundle=bundle)

    try:
        page = convlog.working_state(getattr(turn, "task", None)).get("page", "") if getattr(turn, "task", None) else ""
        # PR E1: a page this very turn opened (play's results page) is in the turn's own done records, not yet in the log
        opened_now = False
        for d in reversed(getattr(turn, "done", None) or []):
            if getattr(d, "verb", "") == "open_url" and getattr(d, "result", "") == "ok" \
                    and str(getattr(d, "target", "")).startswith("http"):
                page = str(d.target)
                opened_now = True
                break
        if page:
            win, bundle = await look(bdriver.host_of(page))
            if win is not None:
                return bind(win, bundle)  # the tab the task already opened is in front
            if opened_now:
                # this turn opened it a moment ago (play's results page): its tab may not be readable yet. Wait for
                # it; never open it a second time (Chetan's 15 Dec run: two tabs of the same results page)
                waited = 0.0
                while waited < wait_s:
                    await sleep(0.25)
                    waited += 0.25
                    win, bundle = await look(bdriver.host_of(page))
                    if win is not None:
                        return bind(win, bundle)
                miss[0] = "not_in_front"
                return None
        # W1: a supported browser in front whose page can't be read (Windows today): never open anything; the caller
        # decides on the window in front (desktop driver, or ask to bring the site's tab forward)
        try:
            front0 = P.windows().front or {}
        except Exception:
            front0 = {}
        if bdriver.supported(str(front0.get("bundle_id") or front0.get("process") or "")) \
                and not await asyncio.to_thread(page_readable, P, front0):
            miss[0] = "page_unreadable"
            return None
        # otherwise code opens the task's page (or the site the words name) and waits for THAT host in front
        goal = str(getattr(turn, "user_text", "") or "")
        site = getattr(turn, "intent_site", "")
        url = page or (f"https://{site}" if site else start_url(goal))
        if not url:
            miss[0] = "no_page"
            return None
        want = bdriver.host_of(url)
        # H1 (Chetan's 05:19 run): the site is already open in the browser in front: drive that tab, no second open
        win, bundle = await look(want)
        if win is not None:
            return bind(win, bundle)
        # PR C: the words' sites go in the task's scope first, as the loop does when it starts (F237), so the open of
        # the site the words name passes the gate's in_scope row; never "user asked" (F85): the other rows come first
        seed_gate_scope(getattr(turn, "task", None), ap_scope.build(goal).all_domains)
        res = await act_mod.act(turn, host, act_mod.Action("open_url", {"url": url}), profile="autopilot")
        if not res.ok:
            miss[0] = "not_opened"
            return None
        waited = 0.0
        while True:
            win, bundle = await look(want)
            if win is not None:
                return bind(win, bundle)
            if waited >= wait_s:
                return None  # Oculiz's window; miss[0] says why
            await sleep(0.25)
            waited += 0.25
    finally:
        if miss[0]:
            try:
                turn.tr.rec.setdefault("browser", {})["miss"] = miss[0]
            except Exception:
                pass


# -- the Host: the overlay's own cards ------------------------------------------------------------------------------
class OverlayHost:
    """loop.Host on the overlay. Every card goes through act.CONFIRMS: only an answer naming the card's id counts,
    and it comes from the user (POST /api/companion/input_result or the voice route), never from a model."""

    def __init__(self, turn, host, driver=None, *, timeout_s: float = act_mod.CONFIRM_TIMEOUT_S) -> None:
        self.turn, self.host, self.driver, self.timeout_s = turn, host, driver, timeout_s
        self.said: list[str] = []

    async def _card(self, answers: tuple, event: dict, timeout_s: Optional[float] = None) -> str:
        wait_s = timeout_s or self.timeout_s
        cid, fut = act_mod.CONFIRMS.open(answers)
        try:
            self.turn.emit({"type": "confirm", "id": cid, "timeout_s": wait_s, **event})
            answer = await act_mod.CONFIRMS.wait(self.turn, cid, fut, wait_s)
        finally:
            act_mod.CONFIRMS.close(cid)
        self.turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
        return answer

    async def confirm(self, card_text: str, *, source: str) -> bool:
        src = source if source in ("page", "screen") else ""
        return await self._card(act_mod.ANSWERS, {"summary": card_text, "source": src}) == "confirm"

    async def plan_card(self, lines: Sequence[str], fields: Sequence[str]) -> bool:
        shown = [str(x)[:200] for x in lines][:16]
        if not any(str(x).startswith("Type your saved") for x in shown):  # the loop gives the values when it has them
            shown += [f"Type your saved {f.replace('_', ' ')}" for f in fields]
        return await self._card(act_mod.ANSWERS, {"kind": "plan", "summary": "Autopilot's plan", "lines": shown}) \
            == "confirm"

    async def say(self, text: str) -> None:
        from .. import loop as agent_loop

        self.said.append(text)
        try:
            await agent_loop._say(self.turn, self.host, text, 30)
        except Exception:
            self.turn.emit({"type": "notice", "message": text})

    async def ask(self, question: str, choices: Sequence[str]) -> Optional[str]:
        picks = [str(c)[:80] for c in choices][:len(CHOICE_IDS)]
        ids = CHOICE_IDS[:len(picks)]
        answer = await self._card((*ids, "cancel", "dismiss"), {  # Esc on a choice card is "cancel"
            "kind": "choice", "summary": str(question)[:200],
            "choices": [{"answer": i, "label": c} for i, c in zip(ids, picks)]})
        return picks[ids.index(answer)] if answer in ids else None

    async def ask_open(self, question: str) -> Optional[str]:
        """An open question (no choices to pick from): the user's own words, typed in the card or said, or None for
        Stop, Esc or no answer."""
        answer = await self._card(act_mod.QUESTION_ANSWERS, {"kind": "question", "summary": str(question)[:200]})
        return act_mod.reply_of(answer) or None

    async def hand_to_user(self, code: str, line: str, timeout_s: Optional[float] = None) -> str:
        answer = await self._card(act_mod.STUCK_ANSWERS, {
            "kind": "stuck", "summary": line,
            "choices": [{"answer": "did_it", "label": "I did it"}, {"answer": "stop", "label": "Stop"}]}, timeout_s)
        return "done" if answer in ("did_it", "skip") else "stop"  # no answer: stop, never carry on unasked

    async def hand_to_guide(self, control, line: str) -> None:
        self.turn.emit({"type": "notice", "message": line})
        await self.say(line)

    async def wait_carry_on(self) -> str:
        d = self.driver
        end = time.monotonic() + CARRY_ON_MAX_S
        while time.monotonic() < end:
            if self.turn.cancel.is_set() or (d is not None and d.stop_requested()):
                return "stop"
            if d is None or not d.pause_requested():
                return "carry_on"
            await asyncio.sleep(0.25)
        return "stop"


class DidLog:
    """loop.DidSink on "What Oculiz did" (terminal/did.py): the loop's code-written line, nothing to undo there."""

    def __init__(self, turn) -> None:
        self.turn = turn

    def add(self, line: str, *, verb: str, task_id: str) -> None:
        from ..terminal import did

        did.add(line, task_id=task_id, trace_id=str(self.turn.tr.rec.get("request_id") or ""), verb=verb, undo=None)


def _activity(turn, res: TaskResult, started: float) -> None:
    """One Activity entry per task: ids and counts only."""
    try:
        from ... import hub

        rec = getattr(turn, "task", None)
        hub.log_activity("companion", question="(Autopilot task)", tool="autopilot", model="",
                         status="answered" if res.state == "done" else res.state,
                         duration_ms=round((time.monotonic() - started) * 1000),
                         kind="voice" if getattr(turn, "voice", False) else "typed", saw_screen=False,
                         error=res.reason, extra={"task_id": getattr(rec, "id", "") or "", "state": res.state,
                                                  "reason": res.reason, "steps": res.steps})
    except Exception:
        log.exception("autopilot activity entry failed")


def _browser_rec(turn, lane, driver) -> None:
    """H1: which driver the task got on the user's screen: browser (their browser's page), app (the app in front) or
    none; the bundle id only. PR C's "miss" code stays when the browser wasn't bound."""
    rec_b = turn.tr.rec.setdefault("browser", {})
    if driver is not None and getattr(driver, "bundle", ""):
        rec_b.pop("miss", None)
    kind = "none" if driver is None else "browser" if getattr(driver, "bundle", "") else "app"
    rec_b.update({"mode": kind, "bundle": getattr(driver, "bundle", "") if driver is not None else ""})
    if getattr(driver, "page_unread", ""):  # bug 61: a browser worked in as an app, and why
        rec_b["page_unread"] = driver.page_unread


async def run(turn, host) -> Optional[TaskResult]:
    """The routed task, start to end. Nothing is made while the setting is off."""
    if not settings.autopilot_enabled():
        return None
    started = time.monotonic()
    # H1 (Chetan, 15 Dec 2026: "your computer"): a task runs on the user's own screen only: the page this task opened
    # in their browser, or the app in front. Oculiz never opens a window of its own.
    driver = await _your_screen_driver(turn, host) if DRIVER_FACTORY is None else await DRIVER_FACTORY(turn)
    _browser_rec(turn, getattr(driver, "lane", None), driver)
    if driver is None:
        line = PLAY_PICK_LINE.format(name=turn.play_results) if getattr(turn, "play_results", "") else \
            (getattr(turn, "screen_line", "") or CANT_HERE_LINE)
        await OverlayHost(turn, host).say(line)
        turn.tr.set_path("autopilot")
        if getattr(turn, "play_results", ""):
            turn.tinfo["outcome"] = "answered"  # PR E1: the results page stays; the user picks
            return None
        res = TaskResult("failed", errors.NOT_SUPPORTED, line, 0)
        turn.tinfo["outcome"] = "error"
        _activity(turn, res, started)
        return res
    attach_gate(driver, turn, host)
    ui = OverlayHost(turn, host, driver)
    try:
        from . import profile_wire

        saved = profile_wire.for_turn(turn)  # F239: None (nothing read) unless the profile switch is on
        ap = Autopilot(goal=str(getattr(turn, "user_text", "") or ""), driver=driver,
                       decider=(DECIDER_FACTORY or BrainDecider)(), host=ui, trace=TurnTraceSink(turn.tr),
                       did=DidLog(turn), rec=getattr(turn, "task", None), enabled=settings.autopilot_enabled,
                       profile=saved, start_site=getattr(turn, "intent_site", ""))
        res = await ap.run()
    finally:
        try:
            await driver.close()
        except Exception:
            log.exception("autopilot driver close failed")
    last = res.line or ("Done." if res.state == "done" else "")
    if last and last not in ui.said:  # the loop already said some (verify_unknown, decide_failed, hand-offs)
        await ui.say(last)
    turn.tr.set_path("autopilot")
    turn.tinfo["outcome"] = OUTCOME.get(res.state, "error")
    _activity(turn, res, started)
    return res
