"""Phase 7 test harness: temp folder trees, and a Files turn with a scripted
model (no screen, no audio, nothing outside the temp tree).

Every turn's trace is submitted, so tests/conftest.py's safety hook checks
it ("Safe": no irreversible action without a confirm)."""

from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid
from pathlib import Path

from backend.companion import act, files_loop, folders, loop, session, trace

DAY = 86400


def make_tree(root: Path, spec: dict) -> Path:
    """spec: relative path -> text (a file), None (a folder), or (text, days_old)."""
    for rel, v in spec.items():
        p = root / rel
        if v is None:
            p.mkdir(parents=True, exist_ok=True)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        text, days = (v if isinstance(v, tuple) else (v, 0))
        p.write_text(text, encoding="utf-8")
        if days:
            t = time.time() - days * DAY
            os.utime(p, (t, t))
    return root


def tree_of(root: Path) -> dict[str, str]:
    """relative path -> file text (folders end with "/"); what a tree looks like now."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for d in dirnames:
            p = Path(dirpath, d)
            if not any(p.iterdir()):
                out[p.relative_to(root).as_posix() + "/"] = ""
        for f in filenames:
            p = Path(dirpath, f)
            out[p.relative_to(root).as_posix()] = "<link>" if p.is_symlink() else p.read_text(encoding="utf-8", errors="replace")
    return out


class _State:
    def __init__(self):
        self.choice = {}


class Host:
    state = _State()


class Turn:
    """A duck-typed loop.Turn for Files: events, a real trace, a real task."""

    def __init__(self, text: str, folder: str = "", goal: str | None = None, scope: tuple | None = None):
        """`scope`: the task's (action, folder) rules; default every Files action
        in `folder` (step c builds it from the words); () for an empty scope."""
        self.turn_id = uuid.uuid4().hex[:8]
        self.mode, self.voice = "companion", False
        self.events: list[dict] = []
        self.tr = trace.Trace(self.turn_id, "companion", False)
        self.tr.set_path("files")
        self.tinfo, self.meter, self.timings = {}, {}, {}
        self.cancel = threading.Event()
        self.user_text = text
        self.files_folder = folder
        self.files_journal = None
        self.files_texts = {}
        self.files_script = ""
        self.files_dialect = ""
        self.files_plan, self.files_cancelled = None, False
        self.grants_off = self.files_granted_run = False
        self.tool = self.model = ""
        self.task = session.STATE.tasks.start(goal if goal is not None else text, "files")
        from backend.companion.tasks import Scope, ScopeRule

        if scope is None:
            scope = tuple((a, folder) for a in ("move", "make", "rename", "copy", "trash", "write")) if folder else ()
        self.task.set_scope(Scope(tuple(ScopeRule(a, f if a == "setting" else f"files in {f}") for a, f in scope),
                                  set_at=time.time()))

    def emit(self, ev: dict) -> None:
        self.events.append(ev)

    def of(self, typ: str) -> list[dict]:
        return [e for e in self.events if e.get("type") == typ]

    def steps(self, cmd: str | None = None) -> list[dict]:
        return [s for s in self.tr.rec["steps"] if cmd is None or s["cmd"] == cmd]

    def done(self) -> dict:
        self.tr.finish(self.tinfo.get("outcome", "answered"), meter=self.meter)
        self.tr.submit()
        return self.tr.rec


class Cards:
    """Answers every card with the next answer in line (or by kind)."""

    def __init__(self, monkeypatch, answers=None, by_kind: dict | None = None):
        self.answers = list(answers or [])
        self.by_kind = dict(by_kind or {})
        self.shown: list[tuple[str, tuple]] = []
        real = act.Confirms.open.__get__(act.CONFIRMS)

        def open_(answers_=act.ANSWERS):
            cid, fut = real(answers_)
            kind = act.CONFIRMS.kind(cid)
            self.shown.append((kind, answers_))
            ans = self.by_kind.get(kind) if kind in self.by_kind else (self.answers.pop(0) if self.answers else None)
            if ans is not None:
                asyncio.get_running_loop().call_later(0.005, act.CONFIRMS.answer, cid, ans)
            return cid, fut

        monkeypatch.setattr(act.CONFIRMS, "open", open_)


def script_model(monkeypatch, replies):
    """The model's replies, one per call (a function of the user message is allowed)."""
    calls: list[dict] = []
    replies = list(replies)

    async def resolve(choice="auto"):
        return "scripted", "files-model"

    async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
        calls.append({"system": system, "user": messages[-1]["content"], "kind": kind, "image": image_b64})
        r = replies[min(len(calls) - 1, len(replies) - 1)]
        r = r(messages[-1]["content"]) if callable(r) else r
        for line in r.splitlines():
            await asyncio.sleep(0)
            yield line + "\n"

    from backend.companion import brain

    monkeypatch.setattr(brain, "resolve", resolve)
    monkeypatch.setattr(brain, "stream", stream)
    return calls


def quiet(monkeypatch) -> list[str]:
    """loop._say without audio: the lines said."""
    said: list[str] = []

    async def say(turn, host, msg, wait_s=30):
        said.append(msg)
        turn.tr.step("say", {"text": msg}, "spoken")

    monkeypatch.setattr(loop, "_say", say)
    return said


def run_files(turn: Turn) -> None:
    asyncio.run(files_loop.run(__import__("backend.companion.profiles", fromlist=["FILES"]).FILES, turn, Host()))


def approve(folder) -> None:
    folders.allow(folder, always=True)


def reset() -> None:
    from companion_replay import reset_state

    reset_state()
    folders._ONCE.clear()
