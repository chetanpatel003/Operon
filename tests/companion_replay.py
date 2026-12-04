"""Replay harness: run a real companion turn against a recorded snapshot,
with the model call replaced by a scripted (or recorded) reply.

Nothing touches the OS or the network: windows, the accessibility tree, the
screenshot and "what's under this point" all come from the snapshot
(`backend/companion/snapshot.py` records them), and the model is a stub that
yields the reply text. The turn itself (session.run_turn: deciding to look,
numbering controls, building the prompt, parsing, snapping, Guide state,
the trace) is the real code.

    def test_x(replay):
        snap = replay.fixture("finder")             # skips if not recorded yet
        c = replay.control(snap, r"new folder")    # the numbered control, as the model sees it
        r = replay.run(snap, "how do I make a folder", f'target(#{c["id"]}, "New Folder")')
        assert r.first("target")["control"] == c["id"]

See CLAUDE.md ("Companion replay tests") for recording fixtures.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from backend.companion import brain, capture, displays, session, snapshot, trace, uia

FIXTURES = Path(__file__).parent / "fixtures" / "snapshots"
_CONTROL_LINE = re.compile(r'^\[(\d+)\] (\w+) "([^"]*)"[^\n]*? (-?\d+) (-?\d+) (\d+) (\d+)', re.M)


class _Speaker:
    """Speaks instantly and silently."""

    def __init__(self, on_event):
        self.on_event = on_event

    def say(self, line_id, text):
        self.on_event("start", line_id)
        self.on_event("end", line_id)

    def finish(self):
        pass

    def wait(self, timeout=None):
        return True

    def stop(self):
        pass


@dataclass
class Result:
    events: list[dict]
    trace: dict | None
    calls: list[dict] = field(default_factory=list)  # each model call: system, messages, image

    def of(self, kind: str) -> list[dict]:
        return [e for e in self.events if e.get("type") == kind]

    def first(self, kind: str) -> dict | None:
        found = self.of(kind)
        return found[0] if found else None

    def marks(self, kind: str | None = None) -> list[dict]:
        return [e for e in self.of("mark") if kind is None or e.get("kind") == kind]

    @property
    def prompt(self) -> str:
        """The last user message the model got."""
        return self.calls[-1]["messages"][-1]["content"] if self.calls else ""

    @property
    def captured(self) -> bool:
        return self.first("shot") is not None


def isolate_data_dir(monkeypatch, tmp_path: Path) -> Path:
    """Point everything that writes to the app's data folder at `tmp_path`:
    the OCULIZ_DATA_DIR variable (read at call time) and the module-level
    paths that were fixed at import (Activity log, routing log, Library,
    conversations, projects). Without this, tests write into the repo's data/."""
    from backend import conversations, hub, logs

    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(hub, "ACT_DIR", tmp_path / "activity")
    monkeypatch.setattr(hub, "LIB_DIR", tmp_path / "library")
    monkeypatch.setattr(hub, "PROJECTS", tmp_path / "projects.json")
    monkeypatch.setattr(logs, "LOG_PATH", tmp_path / "routing_log.jsonl")
    monkeypatch.setattr(conversations, "CONVERSATIONS_DIR", tmp_path / "conversations")
    return tmp_path


class Replay:
    def __init__(self, monkeypatch, tmp_path: Path) -> None:
        self.mp = monkeypatch
        self.tmp = tmp_path
        isolate_data_dir(monkeypatch, tmp_path)
        monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
        monkeypatch.delenv(snapshot.ENV_FLAG, raising=False)
        monkeypatch.setattr(session.speech, "LineSpeaker", _Speaker)
        self.captures = 0
        reset_state()

    # -- fixtures ------------------------------------------------------------
    @staticmethod
    def fixture(name: str) -> dict:
        p = FIXTURES / f"{name}.json"
        if not p.exists():
            pytest.skip(f"fixture {name!r} not recorded yet (see CLAUDE.md, Companion replay tests)")
        snap = json.loads(p.read_text(encoding="utf-8"))
        snap["_name"] = name
        return snap

    @staticmethod
    def recorded_reply(name: str) -> str | None:
        p = FIXTURES / f"{name}.reply.txt"
        return p.read_text(encoding="utf-8") if p.exists() else None

    def control(self, snap: dict, pattern: str, kind: str | None = None) -> dict:
        """The numbered control (as the model would see it) whose name matches
        `pattern`; skips the test when the snapshot has none."""
        for c in self.controls(snap):
            if re.search(pattern, c["name"], re.I) and (kind is None or c["kind"] == kind):
                return c
        pytest.skip(f"fixture {snap.get('_name')!r} has no control matching {pattern!r}"
                    f"{' (' + kind + ')' if kind else ''}: re-record it (see CLAUDE.md)")

    def controls(self, snap: dict, query: str = "") -> list[dict]:
        """The CONTROLS list a turn would build from this snapshot."""
        self._install(snap)
        prep = _prepared(snap)
        shot = _fake_capture(snap)(prep.monitor)
        return session._controls_for(prep, shot, session._raw_controls(prep, query))

    # -- running a turn ------------------------------------------------------
    def run(self, snap: dict | None, text: str | None, reply, *, continue_guide: bool = False,
            clicked: dict | None = None, look: bool = False, mode: str = "companion",
            usage: dict | None = None, stop_after: int | None = None) -> Result:
        """One turn. `reply`: the model's whole answer (one script command
        per line), a function of the prompt it gets (to point at controls by
        the numbers the turn really gave them), or a list of either for
        successive model calls.
        `stop_after`: press Stop (STATE.stop) after that many reply lines."""
        if snap is not None:
            self._install(snap)
        else:
            self._install_blind()
        replies = list(reply) if isinstance(reply, (list, tuple)) else [reply]
        calls: list[dict] = []

        async def fake_resolve(choice="auto"):
            return "scripted", "replay-model"

        async def fake_stream(tool, model, system, messages, image_b64, meter=None):
            calls.append({"system": system, "messages": messages, "image": image_b64})
            text_ = replies[min(len(calls) - 1, len(replies) - 1)]
            if callable(text_):
                text_ = text_(messages[-1]["content"])
            if meter is not None:
                meter.update(answered_by="", credits=None, usage=usage)
            for i, line in enumerate(text_.splitlines()):
                if stop_after is not None and i == stop_after:
                    session.STATE.stop()  # the user pressed Stop
                await asyncio.sleep(0)
                yield line + "\n"

        self.mp.setattr(brain, "resolve", fake_resolve)
        self.mp.setattr(brain, "stream", fake_stream)

        before = _trace_lines()

        async def go():
            return [ev async for ev in session.run_turn(text=text, voice=False, monitor=None, cursor=None,
                                                        continue_guide=continue_guide, clicked=clicked,
                                                        look=look, mode=mode)]

        events = asyncio.run(go())
        assert trace.flush(), "trace writer didn't finish"
        new = _trace_lines()[len(before):]
        return Result(events=events, trace=new[-1] if new else None, calls=calls)

    # -- OS stand-ins --------------------------------------------------------
    def _install(self, snap: dict) -> None:
        mp = self.mp
        prep_fn = lambda *a, **k: _prepared(snap)  # noqa: E731
        mp.setattr(session, "prepare", prep_fn)
        mon = displays.Monitor.from_dict(snap["monitor"])
        mp.setattr(displays, "monitors", lambda: [mon])
        mp.setattr(displays, "cursor_pos", lambda: tuple(snap.get("cursor") or (0, 0)))
        mp.setattr(displays, "window_at", lambda *a, **k: dict(snap.get("under") or {}))
        mp.setattr(displays, "app_windows", lambda *a, **k: [dict(w) for w in snap.get("app_windows") or []])
        mp.setattr(displays, "popup_windows", lambda *a, **k: [dict(w) for w in snap.get("popup_windows") or []])
        calls: dict[str, int] = {}

        def elements(hwnd, bounds, timeout=0.9, keep_unnamed=False, **kw):
            answers = (snap.get("elements") or {}).get(str(hwnd)) or [[]]
            i = calls.get(str(hwnd), 0)
            calls[str(hwnd)] = i + 1
            return [dict(c) for c in answers[min(i, len(answers) - 1)]]

        mp.setattr(uia, "elements", elements)
        mp.setattr(uia, "clickable_at", lambda px, py, timeout=0.35: _clickable_at(snap, px, py))
        cap = _fake_capture(snap)

        def counted(mon_):
            self.captures += 1
            return cap(mon_)

        mp.setattr(capture, "capture", counted)

    def _install_blind(self) -> None:
        """No snapshot: a question that shouldn't look. Capturing is an error."""
        mon = displays.Monitor(index=0, x=0, y=0, w=1920, h=1080)
        self.mp.setattr(session, "prepare", lambda *a, **k: session.Prepared(window={}, monitor=mon, cursor=(10, 10)))
        self.mp.setattr(displays, "monitors", lambda: [mon])

        def no_capture(m):
            self.captures += 1
            return None

        self.mp.setattr(capture, "capture", no_capture)


def reset_state() -> None:
    st = session.STATE
    st.history.clear()
    st.guide = None
    st.pending_look = ""
    st.last_look_at = 0.0
    st.last_turn_at = 0.0
    st.prepared = None
    st.last_question = ""
    st.last_trail = None
    st.choice = {"companion": "auto", "present": "auto"}


def _prepared(snap: dict) -> session.Prepared:
    mon = displays.Monitor.from_dict(snap["monitor"])
    cur = tuple(snap.get("cursor") or (mon.x + 10, mon.y + 10))
    return session.Prepared(window=dict(snap.get("window") or {}), monitor=mon, cursor=cur,
                            under=dict(snap["under"]) if snap.get("under") else None)


def _fake_capture(snap: dict):
    w, h = (snap.get("shot") or {}).get("w"), (snap.get("shot") or {}).get("h")

    def cap(mon):
        sw, sh = (w, h) if w and h else capture.scaled_size(mon.w, mon.h)
        return capture.Shot(b64="", w=sw, h=sh, monitor=mon)

    return cap


def _clickable_at(snap: dict, px: float, py: float) -> dict | None:
    """The smallest recorded control containing the point (what the OS would hit-test)."""
    best = None
    for answers in (snap.get("elements") or {}).values():
        for c in (answers[-1] if answers else []):
            x, y, w, h = c["rect"]
            if x <= px < x + w and y <= py < y + h and (best is None or w * h < best["rect"][2] * best["rect"][3]):
                best = c
    return {"rect": best["rect"], "kind": best.get("kind", ""), "name": best.get("name", "")} if best else None


def _trace_lines() -> list[dict]:
    p = trace.log_path()
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def controls_in_prompt(prompt: str) -> list[dict]:
    return [{"id": int(m.group(1)), "kind": m.group(2), "name": m.group(3),
             "rect": [int(m.group(4)), int(m.group(5)), int(m.group(6)), int(m.group(7))]}
            for m in _CONTROL_LINE.finditer(prompt)]
