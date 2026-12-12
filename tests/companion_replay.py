"""Replay harness: run a real companion turn against a recorded snapshot,
with the model call replaced by a scripted (or recorded) reply.

Nothing touches the OS or the network: the platform layer is a recorded
one (a macOS snapshot runs through the real MacPlatform, fed by
RecordedMacSource; others through FakePlatform), so windows, the
accessibility tree, the screenshot and "what's under this point" all come
from the snapshot (`backend/companion/snapshot.py` records them), and the
model is a stub that yields the reply text. The turn itself (session.run_turn: deciding to look,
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
import base64
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from backend.companion import brain, guide_check, session, snapshot, trace
from backend.companion import platform as platform_mod
from backend.companion.platform.base import NoPlatform
from backend.companion.platform.fake import FakePlatform
from backend.companion.platform.mac import MacPlatform
from backend.companion.platform.recorded import RecordedMacSource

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
    """Point everything that writes to the app's data folder at `tmp_path`.
    Every data path (Activity log, routing log, Library, conversations,
    projects, the trace) is resolved from OCULIZ_DATA_DIR when it is used
    (F6), so setting the variable is enough. Without this, tests write into
    the repo's data/."""
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    return tmp_path


class Replay:
    def __init__(self, monkeypatch, tmp_path: Path) -> None:
        self.mp = monkeypatch
        self.tmp = tmp_path
        isolate_data_dir(monkeypatch, tmp_path)
        monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
        monkeypatch.delenv(snapshot.ENV_FLAG, raising=False)
        monkeypatch.setattr(session.speech, "LineSpeaker", _Speaker)
        # F31: the router's fallback never reaches a real model here; a test sets fallback_label.
        self.fallback_label: str | None = None
        self.fallback_calls: list[str] = []

        async def light_model():
            return ("replay-light", "") if self.fallback_label is not None else None

        async def ask(text, walkthrough):
            self.fallback_calls.append(text)
            return router_fallback.parse(self.fallback_label or "")

        from backend.companion import router_fallback

        monkeypatch.setattr(router_fallback, "_light_model", light_model)
        monkeypatch.setattr(router_fallback, "_ask", ask)
        self.platform = None
        self._earlier_captures = 0
        reset_state()

    @property
    def captures(self) -> int:
        """Screenshots taken so far, over every turn this Replay ran."""
        return self._earlier_captures + _captures_of(self.platform)

    def _use(self, plat) -> None:
        self._earlier_captures += _captures_of(self.platform)
        self.platform = plat
        self.mp.setattr(platform_mod, "_current", plat)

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
        prep = session.prepare(snap["monitor"], snap.get("cursor"))
        shot = self.platform.capture(prep.monitor)
        return session._controls_for(prep, shot, session._raw_controls(prep, query))

    # -- running a turn ------------------------------------------------------
    def run(self, snap: dict | None, text: str | None, reply, *, continue_guide: bool = False,
            clicked: dict | None = None, look: bool = False, mode: str = "companion",
            usage: dict | None = None, stop_after: int | None = None, do_it: bool = False,
            skill: str = "", auto: bool = False) -> Result:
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

        async def fake_stream(tool, model, system, messages, image_b64, meter=None, kind=""):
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
                                                        look=look, mode=mode, do_it=do_it, skill=skill,
                                                        auto=auto)]

        events = asyncio.run(go())
        assert trace.flush(), "trace writer didn't finish"
        new = _trace_lines()[len(before):]
        return Result(events=events, trace=new[-1] if new else None, calls=calls)

    # -- OS stand-ins ----------------------------------------------------------
    def _install(self, snap: dict) -> None:
        self._use(platform_for(snap))

    def _install_blind(self) -> None:
        """No snapshot: a question that shouldn't look. Capturing is an error."""
        self._use(_Blind())


def _captures_of(p) -> int:
    if p is None:
        return 0
    src = getattr(p, "src", None)
    return src.captures if src is not None and hasattr(src, "captures") else getattr(p, "captures", 0)


def platform_for(snap: dict, scale: float | None = None):
    """The recorded platform for a snapshot: macOS snapshots go through the
    real MacPlatform, Windows snapshots through the real WinPlatform (W1:
    physical pixels in, logical points out); others through FakePlatform."""
    s = float(scale or (snap.get("monitor") or {}).get("scale") or 1.0)
    kind = str(snap.get("platform", ""))
    if kind.startswith("darwin"):
        return MacPlatform(RecordedMacSource(snap, scale=s, shot_b64=SCREENSHOT_B64))
    if kind == "win32":
        from backend.companion.platform.recorded import RecordedWinSource
        from backend.companion.platform.win import WinPlatform

        return WinPlatform(RecordedWinSource(snap, scale=scale, shot_b64=SCREENSHOT_B64))
    return FakePlatform(snap, scale=s, shot_b64=SCREENSHOT_B64)


class _Blind(NoPlatform):
    def __init__(self) -> None:
        self.captures = 0

    def cursor(self):
        return (10, 10)

    def capture(self, display):
        self.captures += 1
        return None


def reset_state() -> None:
    st = session.STATE
    st.history.clear()
    guide_check.stop(st.guide)  # F221: dropping the walkthrough doesn't stop its watch thread
    st.guide = None
    st.tasks = session.tasks.Store()  # phase 3: no task, pending question or summary carries over
    session.task_file._reset_for_tests()
    session.scope_mod._reset_for_tests()
    st.pending_look = ""
    st.last_look_at = 0.0
    st.last_front = {}  # Part B: the last turn's front app (hashed)
    st.running_autopilot = None  # follow-ups PR 2
    from backend.companion import convlog

    convlog.LOG.clear()  # follow-ups PR 1: the conversation log is per process
    st.last_turn_at = 0.0
    st.prepared = None
    st.last_question = ""
    st.last_trail = None
    st.choice = {"companion": "auto", "present": "auto"}


# The stand-in screenshot every replayed look "captures": distinctive bytes, so
# a test can check the real data never reaches the trace or a saved file.
SCREENSHOT_B64 = base64.b64encode(b"OCULIZ-REPLAY-SCREENSHOT-" + bytes(range(256))).decode("ascii")


def acted_on(snap: dict, name: str, state: str = "selected") -> dict:
    """The snapshot after a click on the control named `name`: a copy with
    that state on it, so a step's check (phase 6 c, F24) sees it took."""
    import copy

    out = copy.deepcopy(snap)
    for answers in (out.get("elements") or {}).values():
        for c in answers[-1]:
            if c.get("name") == name:
                c["state"] = sorted(set(c.get("state") or []) | {state})
    return out


def _trace_lines() -> list[dict]:
    p = trace.log_path()
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def controls_in_prompt(prompt: str) -> list[dict]:
    return [{"id": int(m.group(1)), "kind": m.group(2), "name": m.group(3),
             "rect": [int(m.group(4)), int(m.group(5)), int(m.group(6)), int(m.group(7))]}
            for m in _CONTROL_LINE.finditer(prompt)]
