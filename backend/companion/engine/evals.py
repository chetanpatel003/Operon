"""The live checks (architecture item 6, 18 Dec 2026): real requests, run unattended on the real desktop, judged by
code.

    oculiz-backend.exe --eval cases.json [report.json]        (from source: python run_server.py --eval ...)

Each case is the user's words, sent the way the type box sends them (session.handle, the same path as
/companion/turn), and checks that read the result without a model:

    {"id": "A7", "words": "make an Excel of sales by region with a pivot", "wait_s": 240,
     "checks": [{"said": "pivot|saved"}, {"not_said": "can't|couldn't"}, {"cards_at_most": 0},
                {"file": "~/Documents/*.xlsx", "zip_has": "xl/pivotTables/"}, {"front": "excel"}]}

    said / not_said   a regex over everything Oculiz said in the case (lines, answers, errors)
    cards_at_most     how many confirm cards may appear (each one is answered No by the runner: never Yes)
    file              a glob (~ allowed) that must match a file made or changed during the case; zip_has: a part
                      that file must hold (an Office file is a zip: a pivot is "xl/pivotTables/"); min_bytes
    front             a regex the window in front must match afterwards (its title or app)

A case passes when every check does. The report (JSON) holds each case's checks, what was said, how many cards, the
time it took and the engine's outcome when it ran. Nothing here clicks or types: the engine does, under every check
it always has. A Windows Sandbox would isolate the runs from the user's own files and windows; it isn't on Windows Home,
so the cases are written to work in folders made for them (see the shipped cases' folder).
"""

from __future__ import annotations

import asyncio
import glob
import json
import os
import re
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Callable, Optional

SAID_KEYS = ("text", "line", "answer", "summary", "message")


@dataclass
class CaseRun:
    id: str
    words: str
    said: list[str] = field(default_factory=list)
    cards: list[str] = field(default_factory=list)
    events: int = 0
    seconds: float = 0.0
    checks: list[dict] = field(default_factory=list)
    passed: bool = False
    error: str = ""


def _said_of(ev: dict) -> list[str]:
    if ev.get("type") in ("confirm", "confirm_end", "shot", "screen", "mark", "target", "status", "model", "driving"):
        return []
    return [str(ev[k]) for k in SAID_KEYS if isinstance(ev.get(k), str) and ev.get(k).strip()]


def _made_since(pattern: str, t0: float) -> list[Path]:
    out = []
    for p in glob.glob(os.path.expanduser(pattern)):
        try:
            if os.path.getmtime(p) >= t0 - 1:
                out.append(Path(p))
        except OSError:
            pass
    return out


def _front_window() -> str:
    if sys.platform != "win32":
        return ""
    try:
        from ..platform import win  # noqa: F401
        import ctypes

        user32 = ctypes.WinDLL("user32")
        h = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(h, buf, 512)
        return buf.value
    except Exception:
        return ""


def judge(check: dict, run: CaseRun, t0: float, front: Callable[[], str] = _front_window) -> dict:
    """One check against one finished case: {"check": ..., "ok": bool, "why": str}."""
    said = "\n".join(run.said)
    if "said" in check:
        ok = re.search(check["said"], said, re.I) is not None
        return {"check": check, "ok": ok, "why": "" if ok else f"not said: /{check['said']}/"}
    if "not_said" in check:
        m = re.search(check["not_said"], said, re.I)
        return {"check": check, "ok": m is None, "why": "" if m is None else f'said "{m.group(0)}"'}
    if "cards_at_most" in check:
        ok = len(run.cards) <= int(check["cards_at_most"])
        return {"check": check, "ok": ok, "why": "" if ok else f"{len(run.cards)} card(s): {run.cards[:3]}"}
    if "file" in check:
        files = _made_since(check["file"], t0)
        if not files:
            return {"check": check, "ok": False, "why": f"no file made: {check['file']}"}
        f = max(files, key=lambda p: p.stat().st_mtime)
        if check.get("min_bytes") and f.stat().st_size < int(check["min_bytes"]):
            return {"check": check, "ok": False, "why": f"{f.name} is only {f.stat().st_size} bytes"}
        if check.get("zip_has"):
            try:
                names = zipfile.ZipFile(f).namelist()
            except (OSError, zipfile.BadZipFile):
                return {"check": check, "ok": False, "why": f"{f.name} isn't an Office file"}
            if not any(n.startswith(check["zip_has"]) for n in names):
                return {"check": check, "ok": False, "why": f"{f.name} has no {check['zip_has']}"}
        return {"check": check, "ok": True, "why": str(f)}
    if "front" in check:
        title = front()
        ok = re.search(check["front"], title, re.I) is not None
        return {"check": check, "ok": ok, "why": "" if ok else f'in front: "{title[:80]}"'}
    return {"check": check, "ok": False, "why": "unknown check"}


async def run_case(case: dict, events: Callable[[str], AsyncIterator[dict]], answer_card: Callable[[str], None],
                   front: Callable[[], str] = _front_window) -> CaseRun:
    """Send the words, read every event until the turn ends (or wait_s), answer each card No, then judge."""
    run = CaseRun(str(case.get("id") or "?"), str(case.get("words") or ""))
    t0 = time.time()
    wait_s = float(case.get("wait_s") or 180)

    async def read() -> None:
        async for ev in events(run.words):
            run.events += 1
            if ev.get("type") == "confirm":
                run.cards.append(str(ev.get("summary") or "")[:160])
                answer_card(str(ev.get("id") or ""))  # never yes: a card in a check run is a finding
                continue
            run.said += _said_of(ev)

    try:
        await asyncio.wait_for(read(), timeout=wait_s)
    except asyncio.TimeoutError:
        run.error = f"still running after {int(wait_s)} s"
    except Exception as e:  # the case failed to run: the report says so, and the next case runs
        run.error = f"{type(e).__name__}: {e}"[:200]
    run.seconds = round(time.time() - t0, 1)
    await asyncio.sleep(float(case.get("settle_s") or 2))
    run.checks = [judge(c, run, t0, front) for c in case.get("checks") or []]
    run.passed = not run.error and all(c["ok"] for c in run.checks)
    return run


async def _session_events(words: str) -> AsyncIterator[dict]:
    from .. import session

    async for ev in session.handle(session.TurnInput(text=words)):
        yield ev


def _decline(cid: str) -> None:
    from .. import act

    if cid:
        act.CONFIRMS.answer(cid, "cancel")


async def run_all(cases: list[dict], events=_session_events, answer_card=_decline,
                  front: Callable[[], str] = _front_window) -> dict:
    runs = []
    for case in cases:
        r = await run_case(case, events, answer_card, front)
        runs.append(r)
        print(f'{"PASS" if r.passed else "FAIL"}  {r.id:<6} {r.seconds:>6.1f}s  {r.words[:60]}'
              + "".join(f'\n        - {c["why"]}' for c in r.checks if not c["ok"])
              + (f"\n        - {r.error}" if r.error else ""), flush=True)
    return {"at": time.time(), "passed": sum(r.passed for r in runs), "total": len(runs),
            "cases": [r.__dict__ for r in runs]}


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: --eval cases.json [report.json]")
        return 2
    cases = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    report = asyncio.run(run_all(cases if isinstance(cases, list) else cases.get("cases") or []))
    out = Path(argv[1]) if len(argv) > 1 else Path(argv[0]).with_suffix(".report.json")
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f'{report["passed"]}/{report["total"]} passed. Report: {out}')
    return 0 if report["passed"] == report["total"] else 1
