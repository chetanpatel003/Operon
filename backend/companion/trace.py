"""The companion's turn trace: one JSON line per turn, local only.

Each companion turn builds a `Trace` and submits it once, when the turn ends
(answered, failed, cancelled or returned early). A background thread appends
it to `<data dir>/logs/companion-trace.jsonl`, so the turn never waits on
the disk.

The trace stays on this computer. It is never uploaded or synced, and it is
not the Activity log (that is `hub.log_activity`).

What a line holds: request id, `path` (which branch of today's turn ran) and
`profile` (the design's profile it maps to), tool and model, the model that
really answered, tokens, cost, latency, and each step (a parsed script
command) with redacted arguments and what the turn did with it.

Redaction: no user text (typed or spoken), no text the model wrote (spoken
lines, labels, copied text keep only their length), no screenshots, and only
the host of a URL.
"""

from __future__ import annotations

import fnmatch
import json
import os
import queue
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from .. import paths

TRACE_FILE = "companion-trace.jsonl"
MAX_BYTES = 10 * 1024 * 1024  # then the file moves to .1 and a new one starts

# path (today's branch in session.run_turn) -> profile (the design's name for it).
PROFILE_OF = {
    "autopilot": "autopilot",   # UIX-Z Z2: a routed Autopilot task (only while autopilot_enabled is on)
    "engine": "engine",         # the engine (companion/engine/): a new request while the legacy flag is off
    "autopilot_off": "none",
    "intent:answer": "answer",    # Part C/D: intent mode's lanes (path intent:<lane>); Answer is Part D's profile
    "answer": "answer",           # Part D: the Answer lane in intent mode when the backup rules routed the turn
    "intent:guide": "guide",
    "intent:files": "files",
    "intent:autopilot": "autopilot",
    "intent:ask": "none",
    "intent:autopilot_off": "files",  # the F262 path (autopilot_off_mode files; "line": none)    # UIX-R R10: Autopilot is off, or words asked to switch it: a line by code
    "query": "query",
    "look": "look",
    "guide": "guide",
    "guide_continue": "guide",
    "guide_aside": "guide",
    "skill": "guide",
    "do_it": "guide",
    "screen_action": "guide",   # F16: one copy/open on something on screen (GUIDE_ONE_ACTION)
    "present": "look",
    "look_now": "query",
    "model_switch": "none",
    "bye": "none",
    "teach": "none",
    "shortcut:open_site": "none",
    "shortcut:undo": "none",
    "no_plan": "none",          # F107: "start" with no plan to start from (a line by code)
    "files": "files",           # phase 7
}

# Phase 7: Files commands; their arguments (paths, names, text) are never traced.
FILE_CMDS = frozenset({"list", "stat", "search", "read_text", "move", "rename", "copy_file", "make_folder",
                       "trash", "write_text", "empty_trash", "files_undo", "office_undo"})

# Script-command arguments that are free text: only their length is kept.
_TEXT_ARGS = {"text", "label", "title", "task", "question", "reason", "value", "note"}
_LIST_ARGS = {"items", "steps", "lines"}


def log_path() -> Path:
    return paths.data_dir() / "logs" / TRACE_FILE


def redact_args(cmd: str, args: dict) -> dict:
    """A script command's arguments with no text in them: numbers, flags and
    control references stay; text becomes its length; a URL becomes its host."""
    out: dict = {}
    if cmd in FILE_CMDS:
        return out  # phase 7: a Files step keeps counts and kinds only (its "files" entry), never a name or path
    for k, v in (args or {}).items():
        if k == "b64" or cmd == "key" and k == "key":  # which key was pressed isn't kept, nor its length
            continue
        if k == "url" and isinstance(v, str):
            out["host"] = urlparse(v).hostname or ""
            if v.lower().startswith("mailto:"):
                out["scheme"] = "mailto"  # never the address
        elif k in _TEXT_ARGS or isinstance(v, str):
            out[f"{k}_chars"] = len(v) if isinstance(v, str) else 0
        elif k in _LIST_ARGS and isinstance(v, (list, tuple)):
            out[f"{k}_count"] = len(v)
        elif isinstance(v, bool) or v is None:
            out[k] = v
        elif isinstance(v, (int, float)):
            out[k] = round(v, 1) if isinstance(v, float) else v
        elif isinstance(v, (list, tuple)) and all(isinstance(x, (int, float)) for x in v):
            out[k] = [round(x, 1) if isinstance(x, float) else x for x in v]
        # anything else (nested text, objects) is dropped
    return out


# -- prices ------------------------------------------------------------------
_prices: dict | None = None


def prices() -> dict:
    """`prices.json`: "tool:model" (glob patterns allowed) -> USD per million tokens."""
    global _prices
    if _prices is None:
        try:
            raw = json.loads((Path(__file__).with_name("prices.json")).read_text(encoding="utf-8"))
            _prices = {k: v for k, v in (raw.get("models") or {}).items() if isinstance(v, dict)}
        except Exception:
            _prices = {}
    return _prices


def price_for(tool: str, model: str) -> dict | None:
    key = f"{tool}:{model}"
    table = prices()
    if key in table:
        return table[key]
    for pattern, p in table.items():
        if any(ch in pattern for ch in "*?[") and fnmatch.fnmatchcase(key, pattern):
            return p
    return None


def cost_of(tool: str, model: str, tokens: dict | None, credits: float | None,
            estimated: bool = False) -> dict | None:
    """Oculiz AI: the credits the server charged. Other providers: the price
    table times the tokens. None when unknown (never a guess)."""
    if tool == "oculiz_ai":
        return {"amount": float(credits), "unit": "credits"} if credits is not None else None
    if tool in ("skill", "local", "fake", ""):
        return {"amount": 0.0, "unit": "usd"}
    p = price_for(tool, model)
    if p is None or not tokens:
        return None
    usd = (tokens.get("input", 0) * float(p.get("input", 0)) + tokens.get("output", 0) * float(p.get("output", 0))) / 1e6
    return {"amount": round(usd, 6), "unit": "usd", "estimated": estimated}


def estimate_tokens(chars: int) -> int:
    """About 4 characters a token: only used when the provider reported nothing."""
    return max(0, round(chars / 4))



def _ms(x) -> int | None:
    return max(0, round(x)) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


# -- one turn ----------------------------------------------------------------
class Trace:
    def __init__(self, request_id: str, mode: str, voice: bool, t0: float | None = None) -> None:
        self.t0 = time.perf_counter() if t0 is None else t0  # the turn's own start (run_turn's clock)
        self.first_line_ms: int | None = None
        self.submitted = False
        self.rec: dict = {
            "v": 1,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "request_id": request_id,
            "path": "",
            "profile": "none",
            "mode": mode,
            "input": "voice" if voice else "typed",
            "saw_screen": False,
            "tool": "",
            "model": "",
            "answered_by": "",
            "tokens": None,          # {"input", "output"}
            "tokens_source": None,   # "reported" by the provider, or "estimated" (chars / 4)
            "cost": None,
            "latency_ms": None,  # start of the turn -> first spoken line (None if nothing was said)
            "speak_ms": None,    # first spoken line -> speech finished
            "timings": {},
            "attempts": [],
            "cooldowns": [],  # each model put aside this turn: tool, model, seconds, reason, strikes
            "first_token_ms": None,       # the answering call: request -> first token
            "first_token_limit_s": None,  # the first-token timeout it had (screen turns get longer)
            "steps": [],
            "dropped_lines": 0,
            "router": None,   # the router's choice: stage, profile, capture, rule (and stage2 on a need_screen re-look)
            "task_id": None,  # the task this turn belongs to (phase 3); null for shortcuts, Present and errors before routing
            "task": None,     # {lead, state, recent, events}: started / step / ended / restored, no user text
            "context": None,  # tokens per prompt section (context.py), image, total, ceiling, what was trimmed
            "find_path": None,  # Guide: how the step's target was found (fingerprint, name or model; phase 6 b)
            "outcome": "",
        }
        self._line_steps: dict[str, dict] = {}
        self._raw: list = []  # PR I: (step, cmd, raw args, control, when) for the debug trace; never in this file

    def set_path(self, path: str) -> None:
        if self.rec.get("path", "").startswith("intent:") and not path.startswith("intent:"):
            return  # Part C: an intent-mode turn keeps its path, intent:<lane>, whatever runs the lane
        self.rec["path"] = path
        self.rec["profile"] = PROFILE_OF.get(path, PROFILE_OF.get(path.split(":", 1)[-1], "none"))

    # F120: the time from a click on the ringed control to the next ring. Numbers and a flag only.
    def start_click_timing(self, clicked: dict | None) -> None:
        """A Guide turn after the user's click: the five timings, filled in as the turn goes. click_to_detect_ms
        is the overlay's own (the click reaching the ring check); it is None when the overlay didn't send it
        (Done, scroll, "Do it for me")."""
        c = clicked if isinstance(clicked, dict) else {}
        self.rec["guide_click"] = {
            "path": "turn",              # "turn" (a full turn) or "instant" (the plan advanced it, F120)
            "click_to_detect_ms": _ms(c.get("detect_ms")),
            "detect_to_ring_ms": None,   # the overlay's request -> the next ring's event
            "verify_ms": None,           # the step's check
            "model_called": False,
            "click_to_ring_ms": None,    # click_to_detect_ms + detect_to_ring_ms
        }
        self._click_sent_at = c.get("sent_at") if isinstance(c.get("sent_at"), (int, float)) else None

    def click_timing(self, **kw) -> None:
        g = self.rec.get("guide_click")
        if g is not None:
            g.update(kw)

    def ring_drawn(self) -> None:
        """The first target of the turn went out: the next ring."""
        g = self.rec.get("guide_click")
        if g is None or g["detect_to_ring_ms"] is not None:
            return
        sent = getattr(self, "_click_sent_at", None)
        ms = round(time.time() * 1000 - sent) if sent else round((time.perf_counter() - self.t0) * 1000)
        g["detect_to_ring_ms"] = max(0, ms)
        g["click_to_ring_ms"] = max(0, ms) + (g["click_to_detect_ms"] or 0)

    def set_model(self, tool: str, model: str) -> None:
        self.rec["tool"], self.rec["model"] = tool or "", model or ""

    def router(self, *, stage: int, profile: str, capture: bool, rule: str, capture_rule: str = "",
               routed: str = "", fallback: dict | None = None) -> None:
        """The router's choice. Stage 1: word rules (and today's shortcuts).
        Stage 2: the model asked to see the screen (need_screen), so the
        request is asked again with a look."""
        choice = {"profile": profile, "capture": bool(capture), "rule": rule}
        if capture_rule:
            choice["capture_rule"] = capture_rule
        if routed:
            choice["routed"] = routed  # ask:new_task answered yes: the rule that routed the new request
        if fallback:
            # F31: the light model's label, how long it took, and what came of it
            choice["fallback"] = {k: fallback.get(k) for k in ("label", "latency_ms", "outcome")}
        if stage == 1:
            self.rec["router"] = {"stage": 1, **choice, **({"stage2": self.rec["router"]["stage2"]}
                                                          if (self.rec.get("router") or {}).get("stage2") else {})}
        else:
            self.rec["router"] = {**(self.rec.get("router") or {}), "stage2": choice}

    def task(self, rec, store) -> None:
        """The turn's task (a tasks.TaskRecord, or None) and what happened to
        tasks during it (no user text: ids, lead, step numbers, states and
        reasons only)."""
        self.rec["task_id"] = rec.id if rec is not None else None
        events = [{k: e[k] for k in ("event", "task_id", "lead", "n", "total", "state", "reason") if k in e}
                  for e in store.drain_events()]
        info = {"lead": rec.lead, "state": rec.state} if rec is not None else {}
        if rec is not None and rec.scope.set_at:
            # phase 4: how many scope rules and their kinds (never their targets), and how it was built
            info["scope"] = {"rules": len(rec.scope.rules), "actions": sorted({r.action for r in rec.scope.rules}),
                             "outcome": (getattr(rec, "scope_info", None) or {}).get("outcome", "rules")}
        self.rec["task"] = {**info, "recent": len(store.recent), "events": events}

    def context(self, sizes: dict) -> None:
        """Each prompt section's size in tokens (estimated), as the context builder built it."""
        self.rec["context"] = dict(sizes)

    def attempt_failed(self, tool: str, model: str, error: str, waited_s: float | None = None) -> None:
        a = {"tool": tool, "model": model, "error": (error or "")[:120]}
        if waited_s:
            a["waited_ms"] = round(waited_s * 1000)  # a timeout: no first token in this long
        self.rec["attempts"].append(a)

    def cooldown(self, info: dict | None) -> None:
        """A model put aside after it was busy (brain.note_busy's decision)."""
        if info:
            self.rec["cooldowns"].append({k: info.get(k) for k in ("tool", "model", "seconds", "reason", "strikes")})

    def step(self, cmd: str, args: dict | None = None, result: str = "", control: dict | None = None,
             line: str = "", tier: str = "", path: str = "") -> dict:
        s: dict = {"cmd": cmd, "args": redact_args(cmd, args or {}), "result": result}
        self._raw.append((s, cmd, dict(args or {}), dict(control or {}), time.time()))  # PR I: the debug trace only
        if tier:
            s["tier"] = tier  # an action's permission tier (act.py)
        if path:
            s["path"] = path  # how synthetic input went: "socket" (the shell) or "overlay" (T2)
        if control is not None:
            s["control"] = {"id": control.get("id"), "role": control.get("kind") or control.get("role") or ""}
        self.rec["steps"].append(s)
        if cmd == "say" and result == "spoken" and self.first_line_ms is None:
            self.first_line_ms = round((time.perf_counter() - self.t0) * 1000)
        if line and cmd == "say":
            self._line_steps[line] = s
        return s

    def autopilot_step(self, rec: dict) -> dict:
        """UIX-A: one `autopilot` step (types.TRACE_STEP_FIELDS, plus `reason`: the errors code of a refused, stopped
        or handed-over step, "" for one that ran). `command` is already redacted (autopilot/decide.redacted); nothing
        here holds typed text, page text or profile values. Rows written before this field existed have no `reason`."""
        s: dict = {"cmd": "autopilot", "args": {}, "result": str(rec.get("outcome", "")),
                   "command": str(rec.get("command", "")), "tier": str(rec.get("tier", "")),
                   "model_called": bool(rec.get("model_called")), "tokens": rec.get("tokens"),
                   "cost": rec.get("cost"), "ms": int(rec.get("ms") or 0), "reason": str(rec.get("reason") or "")}
        if rec.get("n") is not None:
            s["n"] = int(rec["n"])
        self.rec["steps"].append(s)
        return s

    def line_control(self, line: str, control: dict) -> None:
        """A spoken line that names a control (auto-ringed): note which one."""
        s = self._line_steps.get(line)
        if s is not None and "control" not in s:
            s["control"] = {"id": control.get("id"), "role": control.get("kind") or ""}

    def finish(self, outcome: str, *, timings: dict | None = None, meter: dict | None = None,
               prompt_chars: int = 0, output_chars: int = 0, called_model: bool = False,
               error: str = "", saw_screen: bool | None = None, dropped: int = 0) -> dict:
        r = self.rec
        r["outcome"] = outcome
        r["timings"] = dict(timings or {})
        total = round((time.perf_counter() - self.t0) * 1000)
        if self.first_line_ms is not None:
            r["latency_ms"] = self.first_line_ms
            spoken = r["timings"].get("spoken") or total  # early paths wait for their speech, then end
            r["speak_ms"] = max(0, spoken - self.first_line_ms)
        r["dropped_lines"] = dropped
        if saw_screen is not None:
            r["saw_screen"] = bool(saw_screen)
        if error:
            r["error"] = error[:200]
        meter = meter or {}
        if meter.get("answered_by"):
            r["answered_by"] = meter["answered_by"]
        if meter.get("first_token_ms") is not None:
            r["first_token_ms"] = meter["first_token_ms"]
            r["first_token_limit_s"] = meter.get("first_token_limit_s")
        usage = meter.get("usage")
        if usage:
            r["tokens"] = {"input": int(usage.get("input", 0)), "output": int(usage.get("output", 0))}
            r["tokens_source"] = "reported"
        elif called_model:
            r["tokens"] = {"input": estimate_tokens(prompt_chars), "output": estimate_tokens(output_chars)}
            r["tokens_source"] = "estimated"
        if called_model or r["tool"] in ("skill",):
            r["cost"] = cost_of(r["tool"], r["model"], r["tokens"], meter.get("credits"),
                                estimated=r["tokens_source"] == "estimated")
        return r

    def submit(self) -> None:
        """Hand the record to the writer thread (once). Never blocks."""
        if self.submitted:
            return
        self.submitted = True
        self._debug_steps()
        _writer().put(self.rec)


    def _debug_steps(self) -> None:
        """PR I: each step of this turn, unredacted, as debug-trace step lines (the step as it ended: tier, gate,
        result). Autopilot's steps are written by its loop with the full command."""
        from . import debug_trace

        if not debug_trace.enabled():
            return
        rid = self.rec.get("request_id") or ""
        for i, (s, cmd, args, control, when) in enumerate(self._raw, 1):
            if cmd == "autopilot":
                continue
            text = cmd + (" " + json.dumps(args, ensure_ascii=False, default=str) if args else "")
            debug_trace.step(n=i, command=text, target=control or None, tier=str(s.get("tier") or ""),
                             gate=s.get("gate"), result=str(s.get("result") or ""), reason=str(s.get("reason") or ""),
                             request_id=rid, ts=when)


# -- the writer --------------------------------------------------------------
class _Writer:
    def __init__(self) -> None:
        self.q: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._run, name="companion-trace", daemon=True)
        self.thread.start()

    def put(self, rec) -> None:
        self.q.put_nowait(rec)

    def _run(self) -> None:
        while True:
            rec = self.q.get()
            try:
                if callable(rec):
                    rec()  # PR I: a debug-trace line (debug_trace._write), on this same thread
                else:
                    write_line(rec)
            except Exception:
                pass  # a trace must never break anything
            finally:
                self.q.task_done()


def write_line(rec: dict) -> None:
    if "pytest" in sys.modules and not os.environ.get("OCULIZ_DATA_DIR"):
        return  # tests that didn't pick a data dir never write into the real one
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > MAX_BYTES:
            path.replace(path.with_suffix(".jsonl.1"))
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")


_w: _Writer | None = None
_w_lock = threading.Lock()


def _writer() -> _Writer:
    global _w
    with _w_lock:
        if _w is None:
            _w = _Writer()
        return _w


def flush(timeout: float = 5.0) -> bool:
    """Wait until every submitted trace is on disk (tests, shutdown)."""
    w = _w
    if w is None:
        return True
    end = time.time() + timeout
    while w.q.unfinished_tasks and time.time() < end:
        time.sleep(0.01)
    return not w.q.unfinished_tasks
