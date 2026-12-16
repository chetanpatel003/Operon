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

import asyncio
import logging
import time
from typing import Optional, Sequence

from . import config, instant as instant_mod, modes
from .actor import GateActor
from .killswitch import KillSwitch
from .loop import ASKED, DECLINED, DONE, FAILED, LIMIT, PLANNED, REFUSED, STOPPED, Engine, EngineResult
from .modes import Mode

log = logging.getLogger("oculiz.engine")

DISCLOSURE_LINE = ("Before I look at your screen, please read 'What leaves your computer' in Settings, under Engine. "
                   "Nothing was sent.")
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
PREVIEW_EACH_S = 1.4  # E2: each planned target's turn on the dry-run plan card
PREVIEW_MAX = 8

PLAYER_FACTORY = None  # E9, tests: (turn, host) -> a player (None: PlayHost)
POINTER = None  # E7, tests: a stand-in for the platform's pointer read (None: platform.get().cursor())
RUNNING: Optional[Engine] = None
LAST_TASK: Optional[dict] = None  # E3: the last finished task ({"goal", "steps"}), in memory only, for `routine save`  # the task in progress, for the stop and Esc routes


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


async def _front_driver(turn):
    """The app in front, read-only until the gate lets an action through. Never opens anything."""
    from .. import platform
    from ..autopilot.browser import driver as bdriver
    from ..autopilot.desktop.driver import DesktopDriver

    try:
        front = platform.get().windows().front or {}
    except Exception:
        front = {}
    if not front.get("hwnd") or not front.get("pid"):
        return None
    if own_window(front):
        turn.screen_line = OWN_WINDOW_LINE  # E4: the engine never acts on Oculiz itself; say so before looking
        return None
    bundle = str(front.get("bundle_id") or front.get("process") or "")
    if bdriver.supported(bundle):
        from ..autopilot.turn import page_readable

        if page_readable(platform.get(), front):
            return bdriver.BrowserDriver(turn, dict(front), bundle=bundle)
        # W1: its page can't be read (Windows today): that window as an app (its tree), never another tab
    return DesktopDriver(turn, dict(front))


def own_window(front: dict) -> bool:
    """Oculiz's own app is in front (its main window, Settings): there's nothing of the user's to work on."""
    import os

    if front.get("pid") and int(front.get("pid") or 0) in (os.getpid(), os.getppid()):
        return True
    names = {str(front.get(k) or "").strip().lower() for k in ("bundle_id", "process", "app")}
    return bool(names & {"com.oculiz.app", "oculiz", "oculiz.app"})


async def _driver(turn, host, mode: Mode):
    if DRIVER_FACTORY is not None:
        return await DRIVER_FACTORY(turn, mode)
    if mode == Mode.DRY_RUN:
        return await _front_driver(turn)
    from .. import platform
    from ..autopilot import turn as ap_turn

    try:
        front = platform.get().windows().front or {}
    except Exception:
        front = {}
    if front and own_window(front) and not getattr(turn, "intent_site", ""):
        turn.screen_line = OWN_WINDOW_LINE
        return None

    return await ap_turn._your_screen_driver(turn, host)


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

    # -- E2: show before doing (the driving overlay's ring; driving-bar.js, state "show") ---------------------------

    def _ring(self, target: dict, ms: int) -> None:
        from ..autopilot.desktop.handoff import overlay_rect

        self.turn.emit({"type": "driving", "state": "show", "id": "", "screen": overlay_rect(target["screen"]),
                        "text": str(target.get("label") or "")[:80], "ms": ms})

    def unring(self) -> None:
        self.turn.emit({"type": "driving", "state": "show_off", "id": ""})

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

        text = " ".join(str(text or "").split())[:300]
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
        try:
            await self.ui._card(("dismiss",), {"kind": "engine_plan", "summary": "Dry run: what I would do",
                                               "lines": shown, "choices": [{"answer": "dismiss", "label": "Close"}]})
        finally:
            cycler.cancel()
            if self._preview:
                self.unring()

    async def confirm(self, card_text: str) -> bool:
        await self.speak(card_text, wait_s=0)
        return await self.ui.confirm(card_text, source="")

    async def say(self, text: str) -> None:
        await self.speak(text)

    async def ask(self, question: str, choices: Sequence[str]) -> Optional[str]:
        await self.speak(question, wait_s=0)
        return await self.ui.ask(question, choices)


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


async def run(turn, host, words: str) -> Optional[EngineResult]:
    from . import live

    turn.tr.set_path("engine")
    live_task = live.claim(words)  # E8: a live session's do_task: its result goes back to the live model
    try:
        return await _run(turn, host, words, live_task)
    except BaseException:
        live.report(live_task, "error")
        raise


async def _run(turn, host, words: str, live_task: Optional[str]) -> Optional[EngineResult]:
    global RUNNING, LAST_TASK
    from . import live

    started = time.monotonic()
    ui = EngineHost(turn, host)
    ui.live_task = live_task
    if not config.disclosure_seen():
        await ui.say(DISCLOSURE_LINE)
        turn.tinfo["outcome"] = "answered"
        live.report(live_task, "not_allowed", DISCLOSURE_LINE)
        return None
    mode = modes.effective()
    try:  # E9, fast: the kept-alive connection to Oculiz's server, opened before the first call (F59)
        from ...clients import oculiz_conn

        oculiz_conn.warm()
    except Exception:
        pass
    driver = await _driver(turn, host, mode)
    if driver is None:
        await ui.say(getattr(turn, "screen_line", "") or CANT_HERE_LINE)
        turn.tinfo["outcome"] = "error"
        live.report(live_task, "cant_here", getattr(turn, "screen_line", "") or CANT_HERE_LINE)
        return None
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
                 live=config.live_on(), instant=instant_mod.match(words), pointer=POINTER,
                 player=PLAYER_FACTORY(turn, host) if PLAYER_FACTORY is not None else PlayHost(turn, host))
    RUNNING = eng
    try:
        res = await eng.run()
    finally:
        RUNNING = None
        ui.unring()
        try:
            await driver.close()
        except Exception:
            log.exception("engine driver close failed")
    if res.outcome in (DONE, PLANNED) and not eng.routine_action and res.tasks.commands():
        LAST_TASK = {"goal": words, "steps": res.tasks.card_lines()}  # E3: what `routine save` keeps (scrubbed then)
    elif eng.routine_action == "run" and res.outcome in (DONE, PLANNED):
        LAST_TASK = {"goal": eng.goal, "steps": res.tasks.card_lines()}
    if res.outcome != PLANNED and res.line and res.line not in ui.said:
        await ui.say(res.line)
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
