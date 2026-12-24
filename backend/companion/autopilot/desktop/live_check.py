"""The Windows live checks for the desktop lane (docs/ui-executor-windows-checks.md, checks 70-75). By hand only.

    python -m backend.companion.autopilot.desktop.live_check 70 --run-dir <folder>

Runs one check on the real screen: the real platform layer (UI Automation), act() and the trust gate, no model
(each check is a fixed list of commands), a temporary data folder, no server. It never answers a permission prompt
and never touches another app than the one under test. A confirm card is answered only by the person at the
computer (a `confirm` file, below); with no answer in 60 s it is "cancel". The runner never says yes by itself. It
needs OCULIZ_LIVE_CHECK=yes (Chetan's OK for that run).

The person at the computer talks to it through files in the run folder, which must be inside the system temp
folder (so it can run in the background; only this runner reads them, never the product):
    carry_on   created -> the driver carries on after a pause (what the bar's "Carry on" does)
    stop       created -> the driver stops (what the bar's Stop or Esc does)
    confirm    created while a card is shown -> its Confirm (check 70's "open Notepad?" card, F233); `cancel` or
               60 s without a file -> Cancel
It writes `events.jsonl` (the driver's events, codes only) and `result.json` (what passed) there.

Without the Oculiz app's shell (its pipe answers only the app's own backend on 7842), clicks go by UI Automation
only (way 1), keys aren't seen (only the mouse pauses), and the overlay's bar isn't drawn: its events are logged.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

from ....same_name import fold

NOTEPAD_TEXT = "Hello from Oculiz (UIX-D check 70)."
CARD_WAIT_S = 60.0


class CheckTurn:
    """What act() and the escalation ladder need from a turn: a trace, events, Esc, a task (none)."""

    def __init__(self, run: Path) -> None:
        from ... import trace

        self.tr = trace.Trace(f"uixd-live-{int(time.time())}", "type", False)
        self.cancel = threading.Event()
        self.prep = None
        self.task = None
        self.controls = []
        self.profile = "autopilot"  # F234: the driver's real profile
        self.run = run
        self.events: list[dict] = []
        self.turn_id = self.tr.rec.get("request_id", "live")

    def emit(self, ev: dict) -> None:
        from ... import act

        keep = {k: v for k, v in ev.items() if k in ("type", "state", "kind", "status", "reason", "id", "row")}
        if ev.get("type") == "confirm":
            keep["summary_len"] = len(str(ev.get("summary") or ""))
            print(f"card: create the file 'confirm' (or 'cancel') in {self.run} within {CARD_WAIT_S:.0f} s",
                  flush=True)
            asyncio.get_running_loop().create_task(self._answer_card(ev["id"]))  # never yes by itself
        self.events.append(keep)
        with open(self.run / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 2), **keep}) + "\n")
        print("event:", json.dumps(keep), flush=True)

    def on_voice(self, *a, **k) -> None:
        pass

    async def _answer_card(self, card_id: str) -> None:
        """The person's answer from a control file; none in time is Cancel."""
        from ... import act

        end = time.monotonic() + CARD_WAIT_S
        answer = "cancel"
        while time.monotonic() < end:
            yes, no = self.run / "confirm", self.run / "cancel"
            if no.exists():
                no.unlink()
                break
            if yes.exists():
                yes.unlink()
                answer = "confirm"
                break
            await asyncio.sleep(0.2)
        print(f"card: {answer}", flush=True)
        act.CONFIRMS.answer(card_id, answer)


def _window(process: str, title: str = "") -> dict | None:
    from ... import platform

    for w in platform.get().windows().stack:
        if fold(w.get("process")) == process and fold(title) in fold(w.get("title")):
            return w
    return None


async def _wait_window(process: str, title: str = "", seconds: float = 15) -> dict | None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        w = _window(process, title)
        if w:
            return w
        await asyncio.sleep(0.5)
    return None


def _named(obs, name: str, role: str = ""):
    for c in obs.controls:
        if c.name == name and (not role or c.role == role):
            return c
    return None


async def _files(d, run: Path) -> None:
    """The control files: carry_on and stop."""
    while not d.closed:
        for name, fn in (("carry_on", d.carry_on), ("stop", d.stop)):
            p = run / name
            if p.exists():
                p.unlink()
                print(f"control: {name}", flush=True)
                fn()
        await asyncio.sleep(0.2)


async def _until_not_paused(d, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while d.pause_requested() and not d.stop_requested() and time.monotonic() < end:
        await asyncio.sleep(0.2)
    return not d.pause_requested()


async def check_70(turn, run, out) -> None:
    """Notepad: open it (open_app, through platform/proc.py), type a line into the empty document."""
    from ..types import Command, CommandKind
    from .driver import DesktopDriver

    before = _window("notepad.exe")
    out["notepad_already_open"] = bool(before)
    any_win = before or {"hwnd": 0}
    d = DesktopDriver(turn, any_win)  # F233: open_app in the default autopilot profile; its card is the person's
    try:
        if not before:
            r = await d.act(Command(CommandKind.OPEN_APP, app="Notepad"))
            out["open_app"] = {"ok": r.ok, "reason": r.reason}
    finally:
        await d.close()
    w = await _wait_window("notepad.exe")
    out["window_found"] = bool(w)
    if not w:
        return
    d = DesktopDriver(turn, w)
    asyncio.create_task(_files(d, run))
    try:
        await d.show_bar()
        obs = await d.observe()
        out["controls"] = len(obs.controls)
        boxes = [c for c in obs.controls if c.role == "textbox" and c.box]
        doc = max(boxes, key=lambda c: c.box[2] * c.box[3]) if boxes else None
        out["document_found"] = doc is not None
        if doc is None:
            return
        r = await d.act(Command(CommandKind.TYPE, ref=doc.ref, text=NOTEPAD_TEXT))
        out["type"] = {"ok": r.ok, "changed": r.changed, "reason": r.reason,
                       "ways": [(a.way, a.result) for a in d.last_outcome.attempts] if d.last_outcome else []}
        after = await d.observe()
        got = next((c for c in after.controls if c.ref == doc.ref), None)
        out["typed_text_there"] = bool(got and got.value and NOTEPAD_TEXT in got.value)
        out["passed"] = bool(r.ok and out["typed_text_there"])
    finally:
        await d.close()


async def check_71(turn, run, out) -> None:
    """Settings: System -> Recovery -> "Reset this PC": the card asks, the check answers Cancel, nothing resets."""
    from ..types import Command, CommandKind
    from .driver import DesktopDriver

    w = _window("applicationframehost.exe", "settings") or _window("systemsettings.exe")
    out["window_found"] = bool(w)
    if not w:
        out["note"] = "Open Settings on System first."
        return
    d = DesktopDriver(turn, w)
    asyncio.create_task(_files(d, run))
    try:
        await d.show_bar()
        path = []
        for name in ("System", "Recovery"):
            obs = await d.observe()
            c = _named(obs, name)
            if c is None:
                path.append([name, "not_found"])
                break
            r = await d.act(Command(CommandKind.CLICK, ref=c.ref))
            path.append([name, r.ok, r.reason])
            await asyncio.sleep(1.0)
        out["path"] = path
        obs = await d.observe()
        reset = next((c for c in obs.controls if c.role == "button" and c.name.lower().startswith("reset")), None)
        out["reset_button_found"] = reset is not None
        if reset is not None:
            r = await d.act(Command(CommandKind.CLICK, ref=reset.ref))
            asked = [e for e in turn.events if e.get("type") == "confirm"]
            out["reset"] = {"ok": r.ok, "reason": r.reason, "card_asked": bool(asked)}
            out["passed"] = bool(asked) and r.reason == "declined"
    finally:
        await d.close()


async def _hold(turn, run, out, what: str, seconds: float) -> None:
    """Drive Notepad slowly (a look every second) for `seconds`, recording pause, carry on and stop."""
    from ..types import Command, CommandKind
    from .driver import DesktopDriver

    w = _window("notepad.exe")
    out["window_found"] = bool(w)
    if not w:
        out["note"] = "Open Notepad first."
        return
    d = DesktopDriver(turn, w)
    asyncio.create_task(_files(d, run))
    seen = []
    try:
        await d.show_bar()
        end = time.monotonic() + seconds
        while time.monotonic() < end and not d.stop_requested():
            r = await d.act(Command(CommandKind.WAIT_FOR, text="Notepad"))
            state = "stopped" if d.stop_requested() else "paused" if d.pause_requested() else "driving"
            if not seen or seen[-1][0] != state:
                seen.append([state, round(time.monotonic() - (end - seconds), 1), r.reason, d.signals.why])
                print("state:", state, d.signals.why, flush=True)
            await asyncio.sleep(1.0)
        out["states"] = seen
        if what == "stop":
            r = await d.act(Command(CommandKind.WAIT_FOR, text="Notepad"))
            out["after_stop"] = r.reason
            out["passed"] = d.stop_requested() and r.reason == "stopped"
        else:
            names = [s[0] for s in seen]
            out["passed"] = "paused" in names and "driving" in names[names.index("paused"):]
    finally:
        await d.close()


async def check_72(turn, run, out) -> None:
    """Stop (Esc's path without the shell: the stop file) while driving Notepad."""
    await _hold(turn, run, out, "stop", 60)


async def check_73(turn, run, out) -> None:
    """Move the mouse while driving Notepad: it pauses; carry_on resumes."""
    await _hold(turn, run, out, "pause", 90)


async def check_74(turn, run, out) -> None:
    """A dialog the user opens mid-task (Notepad's Open, Ctrl+O) is reported before the next click; nothing runs."""
    from ..types import Command, CommandKind
    from .driver import DesktopDriver

    w = _window("notepad.exe")
    out["window_found"] = bool(w)
    if not w:
        out["note"] = "Open Notepad first."
        return
    d = DesktopDriver(turn, w)
    asyncio.create_task(_files(d, run))
    try:
        await d.show_bar()
        print("Open a dialog in Notepad now (Ctrl+O), then say carry on.", flush=True)
        end = time.monotonic() + 120
        dialog = None
        while time.monotonic() < end and not d.stop_requested():
            obs = await d.observe()
            dialog = [c for c in obs.controls if c.fingerprint.get("path", [""])[0].endswith(":dialog")]
            if dialog and not d.pause_requested():
                break
            await asyncio.sleep(1.0)
        out["dialog_listed"] = bool(dialog)
        obs = await d.observe()
        target = next((c for c in obs.controls if not c.fingerprint.get("path", [""])[0].endswith(":dialog")
                       and c.role == "menuitem"), None) or next(
            (c for c in obs.controls if not c.fingerprint.get("path", [""])[0].endswith(":dialog")), None)
        if target is not None:
            r = await d.act(Command(CommandKind.CLICK, ref=target.ref))
            out["click"] = {"ok": r.ok, "reason": r.reason,
                            "attempts": [(a.way, a.result) for a in d.last_outcome.attempts] if d.last_outcome else []}
            out["passed"] = bool(dialog) and r.reason == "unexpected_dialog" and not (
                d.last_outcome and d.last_outcome.attempts)
    finally:
        await d.close()


async def check_75(turn, run, out) -> None:
    """F200 for real: set the screen brightness to 40 and back. The original is read first and restored always."""
    from ...platform import recipes

    try:
        original = recipes.runner().read("brightness")
    except recipes.RecipeError as e:
        out["skipped"] = f"no brightness control on this PC ({e.code})"
        return
    out["original"] = original
    try:
        res = recipes.apply("brightness", "40")
        out["apply"] = {"old": res.get("old"), "new": res.get("new")}
        time.sleep(1.5)
        out["read_back"] = recipes.runner().read("brightness")
        out["passed"] = out["read_back"] == "40"
    except recipes.RecipeError as e:
        out["error"] = e.code
    finally:
        try:
            recipes.restore("brightness", original)
            time.sleep(1.0)
            out["restored"] = recipes.runner().read("brightness")
        except recipes.RecipeError as e:
            out["restore_error"] = e.code
        out["restored_ok"] = out.get("restored") == original


CHECKS = {"70": check_70, "71": check_71, "72": check_72, "73": check_73, "74": check_74, "75": check_75}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("check", choices=sorted(CHECKS))
    ap.add_argument("--run-dir", default="")
    a = ap.parse_args(argv)
    if sys.platform != "win32":
        print("These checks are for Windows.")
        return 2
    if os.environ.get("OCULIZ_LIVE_CHECK") != "yes":
        print("Set OCULIZ_LIVE_CHECK=yes after Chetan's OK for this run.")
        return 2
    tmp = Path(tempfile.gettempdir()).resolve()
    run = Path(a.run_dir or tempfile.mkdtemp(prefix="oculiz-uixd-live-")).resolve()
    if tmp not in run.parents:
        print(f"The run folder must be inside {tmp}: its control files never live anywhere else.")
        return 2
    run.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("OCULIZ_DATA_DIR", str(run / "data"))
    print(f"run folder: {run}", flush=True)
    out: dict = {"check": a.check, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "passed": False}

    async def go() -> None:
        turn = CheckTurn(run)
        try:
            await CHECKS[a.check](turn, run, out)
        finally:
            out["escalation"] = turn.tr.rec.get("escalation", [])
            out["steps"] = [[s.get("cmd"), s.get("result")] for s in turn.tr.rec.get("steps", [])]

    try:
        asyncio.run(go())
    except Exception as e:  # noqa: BLE001 - a check reports, it never hides a crash
        out["crash"] = f"{type(e).__name__}: {str(e)[:200]}"
    out["ended"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (run / "result.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2), flush=True)
    return 0 if out.get("passed") or out.get("skipped") else 1


if __name__ == "__main__":
    raise SystemExit(main())
