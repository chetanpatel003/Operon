"""E5: the engine for other agents on this computer: a local MCP server over stdio.

    oculiz-backend --mcp        (from source: python run_server.py --mcp)

Stdio only: the agent that starts this process talks to it on its stdin and stdout. Nothing listens on a port, not 7842
or any other. It speaks MCP's JSON-RPC 2.0 (initialize, tools/list, tools/call, ping), one JSON message per line,
written here with no extra dependency.

Tools
    plan    {goal}  always a dry run: the plan on the real screen, the action of each step, and what safety would say.
                    Nothing is clicked or typed.
    run     {goal}  a dry run too, for now (EN-3, review of #83): this process is not the app, so the user's stop (Esc
                    twice, taking over the mouse or keyboard, the driving bar's Stop) can't reach a task it would act
                    in. Acting through another agent waits until the task runs inside the app with that stop wired
                    (ACTS_HERE). The result says so, with the mode Settings allows. No tool or argument can change a
                    mode or a consent.
    status  {}      whether a task is running, the mode, and the last task's outcome
    stop    {}      stops the running task (like Esc twice)

Each call goes through the same engine: the same safety, act() and trust gate, the same limits and the same local
trace (<data dir>/logs/engine/). No one can answer a card here: every card an action raises is declined, so an agent
can never confirm a risky step (send, delete, pay, submit). Those steps stop the task, and the result says the user
must do them in Oculiz. It's off by default behind its own Settings row (`engine_mcp_enabled`, a click only), and the
disclosure must have been read.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
import uuid
from typing import Any, Callable, Optional

from ... import settings
from . import config, modes
from .modes import Mode

PROTOCOL_VERSION = "2025-06-18"
SETTING_KEY = "engine_mcp_enabled"
MAX_GOAL = 600

OFF_LINE = "The engine's access for other apps is off. Turn it on in Oculiz: Settings → Engine."
DISCLOSURE_LINE = "Open Oculiz and read 'What leaves your computer' in Settings → Engine first."
BUSY_LINE = "A task is already running. Call stop, or wait for it to finish."
# EN-3: an acting task needs the user's stop wired to it. This process can't receive it, so it never acts.
ACTS_HERE = False
DRY_ONLY_LINE = ("Planned only (a dry run): acting for another app isn't available yet, because the user's stop "
                 "(Esc twice, moving the mouse) can't reach a task started here. Ask the user to do it in Oculiz.")
NEEDS_USER_LINE = ("A step needs the user's OK (it may send, delete, pay or submit). Agents can't give that: ask the "
                   "user to do this task in Oculiz itself.")

TOOLS = [
    {"name": "plan", "description": "Plan a task on the user's screen and show the steps. Always a dry run: nothing is "
                                    "clicked or typed.",
     "inputSchema": {"type": "object", "properties": {"goal": {"type": "string", "description": "What to do."}},
                     "required": ["goal"]}},
    {"name": "run", "description": "Do a task on the user's screen. For now this is a dry run too: acting from another "
                                   "app isn't available yet. Risky steps always need the user.",
     "inputSchema": {"type": "object", "properties": {"goal": {"type": "string", "description": "What to do."}},
                     "required": ["goal"]}},
    {"name": "status", "description": "Whether a task is running, the mode, and the last task's outcome.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "stop", "description": "Stop the running task.", "inputSchema": {"type": "object", "properties": {}}},
]


def enabled() -> bool:
    return settings.load().get(SETTING_KEY) is True


def set_enabled(on: bool) -> bool:
    """Settings row only (its route checks the Settings window's key)."""
    settings.save_raw({SETTING_KEY: bool(on)})
    return enabled() is bool(on)


class McpTurn:
    """What act() and the drivers need from a turn, with no overlay: events are kept, and every card is declined."""

    def __init__(self, request_id: str) -> None:
        from .. import trace
        from ..autopilot.types import PROFILE_NAME

        self.turn_id = request_id
        self.tr = trace.Trace(request_id, "mcp", False)
        self.events: list[dict] = []
        self.prep = None
        self.cancel = threading.Event()
        self.task = None
        self.controls: list = []
        self.profile = PROFILE_NAME
        self.tinfo: dict = {}
        self.user_text = ""
        self.declined_cards = 0

    def emit(self, ev: dict) -> None:
        self.events.append(ev)
        if ev.get("type") == "confirm" and ev.get("id"):
            from .. import act

            self.declined_cards += 1
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], "cancel")


class McpHost:
    """loop.Host with no one to ask: lines are collected; a confirm or an ask is never answered yes."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.plan: list[str] = []
        self.needs_user = False

    async def plan_card(self, lines) -> None:
        self.plan = [str(x)[:160] for x in lines]

    async def confirm(self, card_text: str) -> bool:
        self.needs_user = True
        return False

    async def say(self, text: str) -> None:
        self.said.append(str(text)[:300])

    async def ask(self, question: str, choices) -> Optional[str]:
        self.needs_user = True
        return None


def _text(obj: Any, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str)
                         else obj}], "isError": is_error}


class Server:
    def __init__(self, *, driver_factory=None, planner_factory=None, quick_factory=None) -> None:
        self.driver_factory = driver_factory
        self.planner_factory = planner_factory
        self.quick_factory = quick_factory
        self.engine = None
        self.running = False
        self.last: Optional[dict] = None

    # -- JSON-RPC ---------------------------------------------------------------------------------------------------

    async def handle(self, msg: dict) -> Optional[dict]:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:
            return None  # a notification (notifications/initialized, cancelled): no answer
        try:
            if method == "initialize":
                result = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {}},
                          "serverInfo": {"name": "oculiz-engine", "version": _version()},
                          "instructions": "Oculiz's engine works on the user's own screen. plan is always a dry run; "
                                          "run uses only the mode the user allowed. Risky steps need the user."}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                p = msg.get("params") or {}
                result = await self.call(str(p.get("name") or ""), p.get("arguments") or {})
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found"}}
        except Exception as e:  # never crash the server on one bad call
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": type(e).__name__}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    # -- tools ------------------------------------------------------------------------------------------------------

    async def call(self, name: str, args: dict) -> dict:
        if name not in {t["name"] for t in TOOLS}:
            return _text(f"No tool named {name!r}.", True)
        if not enabled():
            return _text(OFF_LINE, True)
        if name == "status":
            return _text({"running": self.running, "mode": modes.effective().value, "last": self.last})
        if name == "stop":
            eng = self.engine
            if eng is None or not self.running:
                return _text({"stopped": False, "why": "nothing is running"})
            eng.stop("mcp_stop")
            return _text({"stopped": True})
        goal = " ".join(str(args.get("goal") or "").split())[:MAX_GOAL]
        if not goal:
            return _text("Say what to do in goal.", True)
        if not config.disclosure_seen():
            return _text(DISCLOSURE_LINE, True)
        if self.running:
            return _text(BUSY_LINE, True)
        allowed = modes.effective()
        mode = Mode.DRY_RUN if name == "plan" or not ACTS_HERE else allowed
        res = await self._task(goal, mode)
        if name == "run" and mode == Mode.DRY_RUN and modes.acts(allowed) and not res.get("isError"):
            out = json.loads(res["content"][0]["text"])
            out["dry_run_only"] = DRY_ONLY_LINE
            return _text(out)
        return res

    async def _task(self, goal: str, mode: Mode) -> dict:
        from . import entry
        from .actor import GateActor
        from .killswitch import KillSwitch
        from .loop import Engine

        rid = f"mcp-{uuid.uuid4().hex[:10]}"
        turn = McpTurn(rid)
        turn.user_text = goal
        host = McpHost()
        if self.driver_factory is not None:
            driver = await self.driver_factory(turn, mode)
        else:
            driver = await entry._driver(turn, None, mode)
        if driver is None:
            return _text(getattr(turn, "screen_line", "") or entry.CANT_HERE_LINE, True)
        if self.planner_factory is not None:
            planner = self.planner_factory()
        else:
            from .models import BrainPlanner

            planner = BrainPlanner()
        if self.quick_factory is not None:
            quick = self.quick_factory()
        else:
            from .models import make_quick

            quick = make_quick()
        eng = Engine(goal=goal, driver=driver, planner=planner, host=host, mode=mode,
                     actor=GateActor(turn, None, driver) if modes.acts(mode) else None, quick=quick,
                     kill=KillSwitch(release=getattr(driver, "release_all", None), cancel=turn.cancel),
                     task_id=rid)
        self.engine, self.running = eng, True
        t0 = time.monotonic()
        try:
            res = await eng.run()
        finally:
            self.running = False
            try:
                await driver.close()
            except Exception:
                pass
        out = {"outcome": res.outcome, "mode": res.mode.value, "line": res.line, "plan": host.plan,
               "steps": [{"n": e.n, "what": e.text, "state": e.state, "rule": e.rule} for e in res.tasks.entries],
               "looks": res.looks, "acted": res.acted, "ms": int((time.monotonic() - t0) * 1000),
               "trace": str(eng.trace.path) if eng.trace.path else ""}
        if host.needs_user or turn.declined_cards:
            out["needs_user"] = NEEDS_USER_LINE
        self.last = {k: out[k] for k in ("outcome", "mode", "line", "looks", "acted", "ms")}
        return _text(out)


def _version() -> str:
    try:
        from ... import version

        return str(getattr(version, "VERSION", "") or getattr(version, "__version__", "") or "")
    except Exception:
        return ""


# -- stdio ---------------------------------------------------------------------------------------------------------------

async def serve(read_line: Callable[[], "asyncio.Future"], write: Callable[[str], None],
                server: Optional[Server] = None) -> None:
    """Read one JSON message a line until EOF; each request is handled as its own task (so stop can arrive while run is
    still working); each answer is written as one line."""
    server = server or Server()
    pending: set = set()

    async def one(line: str) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}))
            return
        reply = await server.handle(msg)
        if reply is not None:
            write(json.dumps(reply, ensure_ascii=False))

    while True:
        line = await read_line()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        t = asyncio.ensure_future(one(line))
        pending.add(t)
        t.add_done_callback(pending.discard)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


def main() -> int:
    """Stdio only. Anything else the backend prints goes to stderr, so stdout carries only MCP messages."""
    out = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr
    lock = threading.Lock()

    def write(s: str) -> None:
        with lock:
            out.write(s + "\n")
            out.flush()

    async def run() -> None:
        loop = asyncio.get_running_loop()

        def read() -> "asyncio.Future":
            return loop.run_in_executor(None, sys.stdin.readline)

        await serve(read, write)

    asyncio.run(run())
    return 0
