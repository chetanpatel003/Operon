"""F120: how long a click on the ringed control takes to get the next ring, in the Guide replay.

    .venv/Scripts/python.exe tests/guide_click_timing.py [--model-delay 1.0] [--out file.json]

Runs the 30 replay tasks (offline, the recorded screens, a scripted model) and times each *click* turn: from the
turn's start to the first `target` event (the next ring), whether the model was called, and how the target was
found. The fake platform captures instantly, so this is the pipeline's own cost plus the fixed settle after a click;
a real PC adds its screenshot and screen-read time. `--model-delay` adds a delay to every model call (seconds), to
show what a model call costs against one that isn't made."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guide_eval as G  # noqa: E402

ROWS: list[dict] = []
_FIRST: list[float | None] = []


def _install(delay: float, mp=None) -> None:
    """Wrap session.run_turn, Sim.turn and Sim._install_brain with the timers. A test passes its `monkeypatch` as `mp`,
    so all three come back when the test ends (F220: without it they stayed patched for the rest of the run, because
    these are plain assignments that monkeypatch.undo() doesn't know). The command line passes nothing: the process
    ends after the run."""
    from backend.companion import brain, session

    def put(obj, name, value):
        mp.setattr(obj, name, value) if mp is not None else setattr(obj, name, value)

    real_run_turn = session.run_turn

    def run_turn(**kw):
        async def gen():
            t0 = time.perf_counter()
            first = None
            async for ev in real_run_turn(**kw):
                if first is None and ev.get("type") == "target":
                    first = (time.perf_counter() - t0) * 1000
                yield ev
            _FIRST.append(first)
        return gen()

    put(session, "run_turn", run_turn)
    real_turn = G.Sim.turn
    real_install = G.Sim._install_brain

    def install(self, calls):
        real_install(self, calls)
        if delay:
            inner = brain.stream

            async def slow(*a, **kw):
                await asyncio.sleep(delay)
                async for chunk in inner(*a, **kw):
                    yield chunk

            self.mp.setattr(brain, "stream", slow)

    def turn(self, text, **kw):
        n = len(_FIRST)
        events, rec, calls = real_turn(self, text, **kw)
        clicked = kw.get("clicked")
        if kw.get("continue_guide") and isinstance(clicked, dict) and clicked.get("on_target") and not kw.get("do_it"):
            ROWS.append({"task": self.task["id"], "first_target_ms": _FIRST[n] if len(_FIRST) > n else None,
                         "model_called": bool(calls), "find_path": (rec or {}).get("find_path") or "model",
                         "tool": (rec or {}).get("tool", ""), "trace": (rec or {}).get("guide_click")})
        return events, rec, calls

    put(G.Sim, "turn", turn)
    put(G.Sim, "_install_brain", install)


def _expected(ops: set) -> str:
    """What a step's click does to the screen, from the effects the task's recording gives it."""
    if ops <= {"select", "check", "value"}:
        return "value_changed"
    if "drop_window" in ops:
        return "window_opened"
    if "focus" in ops:
        return "focus_changed"
    return "control_appeared"


def _structured_plans() -> None:
    """The reference replies, with the first reply's plan written the way the step-b prompt asks for it: each step an
    object that names its control. This is what a model that follows the new plan format would send; the recorded
    replies are all the old format (plain sentences), which the instant path can't use."""
    import re

    real = G.reference

    def reference(task):
        r = real(task)
        calls = r["calls"]
        names = [c["refs"][0]["name"] for c in calls if c["refs"]]
        m = re.search(r"plan\((\[.*?\])\)(?=\n)", calls[0]["text"])
        if m:
            labels = json.loads(m.group(1))
            ops = [{e["op"] for e in st.get("effects", [])} for st in G.routes_of(task)[0]["steps"]]
            objs = []
            for lab, n, o in zip(labels, names, ops):
                d = {"step": lab}
                if n:
                    d["name"] = n
                d["expected_change"] = _expected(o)
                objs.append(d)
            calls[0]["text"] = calls[0]["text"].replace(m.group(0), "plan(" + json.dumps(objs) + ")", 1)
        return r

    G.reference = reference
    G.load_replies = lambda *a, **k: None


def _pct(xs, q):
    xs = sorted(x for x in xs if x is not None)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))]) if xs else None


def summary(rows: list[dict]) -> dict:
    out = {"click_turns": len(rows), "model_called": sum(r["model_called"] for r in rows)}
    for name, sel in (("all", rows), ("no_model", [r for r in rows if not r["model_called"]]),
                      ("model", [r for r in rows if r["model_called"]])):
        ms = [r["first_target_ms"] for r in sel]
        out[name] = {"n": len(sel), "p50_ms": _pct(ms, .5), "p95_ms": _pct(ms, .95),
                     "mean_ms": round(statistics.mean(x for x in ms if x is not None)) if any(x is not None for x in ms) else None}
    out["find_path"] = {k: sum(1 for r in rows if r["find_path"] == k) for k in sorted({r["find_path"] for r in rows})}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-delay", type=float, default=0.0)
    ap.add_argument("--out", default="")
    ap.add_argument("--structured-plans", action="store_true",
                    help="write each reply's plan in the new object format (step + control name), as a model following the prompt would")
    ap.add_argument("--no-instant", action="store_true", help="switch the instant path off: today's full turn (the 'before')")
    a = ap.parse_args(argv)
    if a.no_instant:
        from backend.companion import guide_advance

        guide_advance.INSTANT = False
    if a.structured_plans:
        _structured_plans()
    _install(a.model_delay)
    runs = G.run_tasks("replay")
    ok = sum(1 for r in runs if r.status == "ok")
    s = summary(ROWS)
    s["tasks_ok"] = f"{ok}/{len(runs)}"
    s["model_delay_s"] = a.model_delay
    print(json.dumps(s, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": s, "rows": ROWS}, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
