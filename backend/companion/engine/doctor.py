"""The engine's doctor: what the engine needs, checked, in plain English. Read-only: it changes nothing, opens
nothing, clicks nothing and calls no model (so it costs no credits).

    In the app:  GET /api/companion/engine/doctor (Settings → Engine → Check)
    From a CLI:  oculiz-backend --doctor   (or: python run_server.py --doctor)

Each check is {"check", "ok": True | False | None (couldn't tell, or a next step), "line"}. Missing permissions say how
to grant them, and that a new version of the app needs them granted again. Permissions come from P.health() (on a Mac,
macos.permissions(), the one reader) and are worded as Settings → Companion words them; the doctor never asks macOS.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Optional

REGRANT = ("After an update, macOS may need it granted again: turn Oculiz off and on in that list, then restart "
           "Oculiz.")
PANES = {"screen_recording": "System Settings → Privacy & Security → Screen Recording",
         "accessibility": "System Settings → Privacy & Security → Accessibility",
         "microphone": "System Settings → Privacy & Security → Microphone"}
WHAT_FOR = {"screen_recording": "to see the screen", "accessibility": "to read buttons and fields and to act",
            "microphone": "for push-to-talk"}
ASK_BUTTON = "Ask macOS now"  # the Microphone row's button in Settings → Companion


def _row(check: str, ok: Optional[bool], line: str) -> dict:
    return {"check": check, "ok": ok, "line": line}


def _permission(key: str, value) -> dict:
    """One permission's row. `value` is as macos.permissions() gives it; anything that isn't a clear answer couldn't be
    checked, and is never called missing (permState in frontend/extras.js reads it the same way)."""
    name = key.replace("_", " ").capitalize()
    if value is True or value == "allowed":
        return _row(key, True, f"{name}: allowed.")
    if value is False or value == "denied":
        return _row(key, False, f"{name} is missing ({WHAT_FOR[key]}). Turn on Oculiz in {PANES[key]}. {REGRANT}")
    if value == "undecided":  # Oculiz isn't in macOS's list until macOS has asked once
        return _row(key, None, f"{name}: macOS hasn't asked you yet ({WHAT_FOR[key]}). Press '{ASK_BUTTON}' in "
                               "Settings → Companion.")
    return _row(key, None, f"{name}: couldn't check. If something doesn't work, look in {PANES[key]}.")


def all_set(rows: list[dict]) -> bool:
    """Every row is OK: one that couldn't be checked, or is a next step, isn't all set. The check's last line and
    Settings → Companion's permissions heading (GET /api/companion/permissions) both ask here."""
    return bool(rows) and all(r["ok"] is True for r in rows)


def permission_rows(health: Optional[dict]) -> list[dict]:
    return [_permission(key, (health or {}).get(key)) for key in PANES]


def permissions() -> list[dict]:
    try:
        from .. import platform

        P = platform.get()
    except Exception:
        return [_row("permissions", None, "Couldn't read this computer's permissions.")]
    if P.name != "mac":
        return [_row("permissions", True, "No extra permissions are needed on this computer.")]
    try:
        h = P.health() or {}
    except Exception:
        h = {}
    return permission_rows(h)


def drivers() -> list[dict]:
    out: list[dict] = []
    try:
        from ..autopilot.desktop.driver import DesktopDriver  # noqa: F401
        from ..autopilot.browser.driver import BrowserDriver, supported  # noqa: F401

        out.append(_row("drivers", True, "The desktop and browser drivers are installed."))
    except Exception as e:
        out.append(_row("drivers", False, f"A driver failed to load ({type(e).__name__}). Reinstall Oculiz."))
        return out
    try:
        from .. import platform

        front = platform.get().windows().front or {}
        app = str(front.get("app") or front.get("process") or "")
        if front.get("pid"):
            out.append(_row("front_app", True, f"The app in front can be read{(': ' + app) if app else ''}."))
        else:
            out.append(_row("front_app", None, "No app window is in front right now."))
    except Exception:
        out.append(_row("front_app", None, "Couldn't read the app in front (check Accessibility)."))
    return out


def route() -> list[dict]:
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return [_row("oculiz_ai", None, "Test mode: the scripted model answers; Oculiz AI isn't checked.")]
    try:
        from ... import oculiz_account

        signed = oculiz_account.has_token()
    except Exception:
        signed = False
    if not signed:
        return [_row("oculiz_ai", False, "Not signed in to Oculiz AI. Sign in from Settings.")]
    rows = [_row("oculiz_ai", True, "Signed in to Oculiz AI.")]
    st = _account_status()
    if st is None:
        rows.append(_row("oculiz_ai_status", None, "Couldn't reach Oculiz AI's server just now (no model was called)."))
    elif st.get("offline"):
        rows.append(_row("oculiz_ai_status", False, "Oculiz AI's server can't be reached. Check the internet "
                                                   "connection, then run this check again."))
    elif not st.get("ai_ready"):
        rows.append(_row("oculiz_ai_status", False, "Your Oculiz sign-in expired. Sign in again in Settings."))
    else:
        left = st.get("credits_left", st.get("daily_left"))
        rows.append(_row("oculiz_ai_status", True if left is None or float(left) > 0 else False,
                         "Oculiz AI is reachable" + (f": {left:g} credits left." if isinstance(left, (int, float))
                                                     else ".") + " (No model was called; this check is free.)"))
    return rows


def _account_status() -> Optional[dict]:
    """Oculiz AI's account status (GET /ai/status: no model call, no credits), or None when it can't be read here."""
    import asyncio

    try:
        from ... import oculiz_account

        return asyncio.run(asyncio.wait_for(oculiz_account.status(force=True), 8))
    except Exception:
        return None


def engine_state() -> list[dict]:
    from . import config, modes
    from .trace import trace_dir

    out = []
    m = modes.listing()
    eff = m["effective"]
    line = {"dry_run": "Mode: dry run. It plans and shows the plan; it clicks nothing.",
            "background": "Mode: Background. It acts without moving your pointer.",
            "drive": "Mode: Drive. It uses the real mouse and keyboard."}[eff]
    if m["chosen"] != eff:
        line += f" ({m['chosen'].replace('_', ' ').capitalize()} is chosen but not allowed in Settings yet.)"
    out.append(_row("mode", True, line))
    out.append(_row("disclosure", True if config.disclosure_seen() else None,
                    "You've read what leaves your computer." if config.disclosure_seen() else
                    "Next: read 'What leaves your computer' in Settings → Engine. Until then the engine sends "
                    "nothing."))
    out.append(_row("legacy", True, "The old companion is on instead of the engine." if config.legacy_on() else
                    "The engine answers new requests (the old companion is parked)."))
    try:
        files = sorted(trace_dir().glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if files:
            last = [json.loads(x) for x in files[-1].read_text(encoding="utf-8").splitlines() if x.strip()]
            end = next((r for r in reversed(last) if r.get("event") == "end"), None)
            if end:
                out.append(_row("last_task", True, f"Last task: {end.get('outcome')} after {end.get('looks', 0)} "
                                                   f"look(s), {end.get('acted', 0)} action(s). Log: {files[-1]}"))
    except Exception:
        pass
    return out


def run() -> dict:
    checks = permissions() + drivers() + route() + engine_state()
    return {"ok": not any(c["ok"] is False for c in checks), "checks": checks}


def text(result: Optional[dict] = None) -> str:
    r = result or run()
    mark = {True: "OK  ", False: "FIX ", None: "?   "}
    lines = ["Oculiz engine doctor"] + [f"{mark[c['ok']]}{c['line']}" for c in r["checks"]]
    lines.append("All set." if all_set(r["checks"]) else "Nothing to fix. Read the lines marked ?." if r["ok"] else
                 "Fix the lines marked FIX, then run the doctor again.")
    return "\n".join(lines)


def main() -> int:
    print(text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
