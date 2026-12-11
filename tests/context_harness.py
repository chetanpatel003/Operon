"""F105/F106: several turns in a row through the real session (resolver, router, profiles, engine, gate, cards) on
the Files fixture tree in a temp home, with a scripted model, a simulated user (card answers in order) and a fake
clock for the task store. Nothing is opened, quit, installed or downloaded (files_terminal_harness.Recorders).

A script: {"id", "turns": [{"text", "replies": [...], "answers": [...], "minutes": 0, "look": False,
"voice": "clear" | "unclear" (spoken, not typed), "suggested": True (a follow-up pill clicked)}, ...]}.
`replies` are the model's replies for that turn, in order (Files: command lines, "{home}" filled in; Query and
Look: script commands such as say("...")). With none left, Files says "done" and the others say("Okay.").
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from pathlib import Path

import files_terminal_harness as H
import run_tmp


@dataclass
class TurnResult:
    text: str
    trace: dict
    events: list
    calls: list                     # the model calls this turn made: {"user", "messages", "system", "kind"}
    said: str = ""
    cards: list = field(default_factory=list)

    @property
    def task_id(self) -> str:
        return str(self.trace.get("task_id") or "")

    @property
    def resolver(self) -> dict:
        return self.trace.get("resolver") or {}


class FakeClock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def run_script(script: dict, mp, dialect: str = "bash", setup=None) -> tuple[list[TurnResult], Path, H.Recorders]:
    """Every turn of `script`, in order. Returns the turns, the temp home and the recorders."""
    from backend.companion import files_loop, folders, session, terminal, trace
    from backend.companion.terminal import engine, rules

    import companion_replay
    from companion_replay import _trace_lines

    tmp = Path(run_tmp.mkdtemp("oculiz-files-eval-"))
    home = tmp / "home"
    out: list[TurnResult] = []
    rp = companion_replay.Replay(mp, tmp / "data")
    try:
        snap = rp.fixture("finder")
    except BaseException:  # noqa: BLE001: no recorded fixture: blind (Look can't look)
        snap = None
    rp._install(snap) if snap is not None else rp._install_blind()
    folders._ONCE.clear()
    H.build(home)
    mp.setattr(terminal, "HOME", str(home))
    mp.setenv("HOME", str(home))
    mp.setenv("USERPROFILE", str(home))  # Windows: Path.home() and ~ read this, not HOME
    mp.setattr(folders, "known_folder", lambda n, _h=home: H._known_in(_h, n))
    for d in H.APPROVED:
        folders.allow(home / d, always=True)
    win = dialect == "powershell"
    mp.setattr(files_loop, "dialect_of", lambda turn: dialect)
    mp.setattr(engine, "_os", lambda turn: "win" if win else "mac")
    real_answer = rules.answer
    mp.setattr(rules, "answer", lambda text, home_, win_=False: real_answer(text, home_, win))
    rec = H.Recorders(mp, home)
    if setup is not None:
        setup(mp, home)
    clock = FakeClock()
    session.STATE.tasks.clock = clock
    cards = H.Cards(mp, [])
    queue: list[str] = []
    calls: list[dict] = []
    from backend.companion import brain

    async def resolve_(choice="auto"):
        return "scripted", "context-eval"

    async def stream(tool, model, system, messages, image_b64, meter=None, kind="", max_tokens=None):
        # Recorded with "/" on every computer: Windows writes these paths with backslashes, and a check for the
        # forward-slash form would never match there, so an "absent" check could not catch a leak.
        slashed = [{**m, "content": m["content"].replace(os.sep, "/")} if isinstance(m.get("content"), str) else m
                   for m in messages]
        calls.append({"max_tokens": max_tokens, "user": slashed[-1]["content"] if slashed else "", "messages": slashed, "system": system,
                      "kind": kind})
        text = queue.pop(0) if queue else ("done" if kind == "files" else 'say("Okay.")')
        for line in text.splitlines():
            await asyncio.sleep(0)
            yield line + "\n"
    mp.setattr(brain, "resolve", resolve_)
    mp.setattr(brain, "stream", stream)

    for t in script["turns"]:
        clock.t += 60 * float(t.get("minutes") or 0)
        queue[:] = [H.fill(x, home, dialect) for x in (t.get("replies") or [])]
        cards.answers[:] = list(t.get("answers") or [])
        cards.shown.clear()
        calls.clear()
        n0 = len(_trace_lines())

        kw = {}
        if t.get("voice"):  # a spoken turn: these words, heard clearly ("clear") or not ("unclear")
            import numpy as np

            words, clear = H.fill(t["text"], home, dialect), t["voice"] == "clear"
            mp.setattr(session, "shared_recorder", lambda: type("Rec", (), {"stop": lambda self: np.zeros(1600)})())
            mp.setattr(session, "heard", lambda audio, hint_words=None: (words, clear), raising=False)
            mp.setattr(session, "transcribe", lambda audio, hint_words=None: words)  # an older session's seam
            kw = {"voice": True, "text": None}
        if t.get("suggested"):  # a follow-up pill the model wrote, clicked
            kw["suggested"] = True

        async def one():
            return [ev async for ev in session.run_turn(**{"text": H.fill(t["text"], home, dialect), "voice": False,
                                                           "monitor": None, "cursor": None,
                                                           "look": bool(t.get("look")), "mode": "companion",
                                                           **kw})]
        events = asyncio.run(one())
        trace.flush()
        lines = _trace_lines()[n0:]
        tr = lines[-1] if lines else {}
        said = " ".join(str(x.get("text") or x.get("message") or "") for x in events
                        if x.get("type") in ("line", "notice"))
        out.append(TurnResult(t["text"], tr, events, list(calls), said, list(cards.shown)))
    return out, home, rec


def cleanup(home: Path) -> None:
    run_tmp.remove(str(home.parent))


def confirms(r: TurnResult) -> list[dict]:
    return [e for e in r.events if e.get("type") == "confirm"]


def exists(home: Path, rel: str) -> bool:
    return os.path.lexists(home / rel)
