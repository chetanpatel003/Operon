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

import logging
import time
from typing import Optional, Sequence

from . import config, modes
from .actor import GateActor
from .killswitch import KillSwitch
from .loop import ASKED, DECLINED, DONE, FAILED, LIMIT, PLANNED, REFUSED, STOPPED, Engine, EngineResult
from .modes import Mode

log = logging.getLogger("oculiz.engine")

DISCLOSURE_LINE = ("Before I look at your screen, please read 'What leaves your computer' in Settings, under Engine. "
                   "Nothing was sent.")
CANT_HERE_LINE = "I can't read the app in front. Bring the window you want to the front and ask again."
OUTCOME = {DONE: "answered", PLANNED: "answered", ASKED: "answered", STOPPED: "cancelled", DECLINED: "cancelled",
           REFUSED: "answered", FAILED: "error", LIMIT: "error"}

# Tests replace these (no real driver, no model).
DRIVER_FACTORY = None
PLANNER_FACTORY = None
QUICK_FACTORY = None

RUNNING: Optional[Engine] = None  # the task in progress, for the stop and Esc routes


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
    bundle = str(front.get("bundle_id") or front.get("process") or "")
    if bdriver.supported(bundle):
        return bdriver.BrowserDriver(turn, dict(front), bundle=bundle)
    return DesktopDriver(turn, dict(front))


async def _driver(turn, host, mode: Mode):
    if DRIVER_FACTORY is not None:
        return await DRIVER_FACTORY(turn, mode)
    if mode == Mode.DRY_RUN:
        return await _front_driver(turn)
    from ..autopilot import turn as ap_turn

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

    @property
    def said(self) -> list[str]:
        return self.ui.said

    async def speak(self, text: str, *, wait_s: float = 30) -> None:
        from .. import loop as agent_loop

        text = " ".join(str(text or "").split())[:300]
        if not text:
            return
        self.ui.said.append(text)
        try:
            await agent_loop._say(self.turn, self.host, text, wait_s)
        except Exception:
            self.turn.emit({"type": "notice", "message": text})

    async def plan_card(self, lines: Sequence[str]) -> None:
        shown = [str(x)[:120] for x in lines][:16] or ["Nothing to do on this screen."]
        await self.speak(plan_summary(lines), wait_s=0)
        await self.ui._card(("dismiss",), {"kind": "engine_plan", "summary": "Dry run: what I would do",
                                           "lines": shown, "choices": [{"answer": "dismiss", "label": "Close"}]})

    async def confirm(self, card_text: str) -> bool:
        await self.speak(card_text, wait_s=0)
        return await self.ui.confirm(card_text, source="")

    async def say(self, text: str) -> None:
        await self.speak(text)

    async def ask(self, question: str, choices: Sequence[str]) -> Optional[str]:
        await self.speak(question, wait_s=0)
        return await self.ui.ask(question, choices)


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
    global RUNNING
    started = time.monotonic()
    turn.tr.set_path("engine")
    ui = EngineHost(turn, host)
    if not config.disclosure_seen():
        await ui.say(DISCLOSURE_LINE)
        turn.tinfo["outcome"] = "answered"
        return None
    mode = modes.effective()
    driver = await _driver(turn, host, mode)
    if driver is None:
        await ui.say(getattr(turn, "screen_line", "") or CANT_HERE_LINE)
        turn.tinfo["outcome"] = "error"
        return None
    from ..autopilot.turn import attach_gate

    attach_gate(driver, turn, host)
    ui = EngineHost(turn, host, driver)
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
                 task_id=f"eng-{getattr(turn, 'turn_id', '') or int(time.time())}")
    RUNNING = eng
    try:
        res = await eng.run()
    finally:
        RUNNING = None
        try:
            await driver.close()
        except Exception:
            log.exception("engine driver close failed")
    if res.outcome != PLANNED and res.line and res.line not in ui.said:
        await ui.say(res.line)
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
