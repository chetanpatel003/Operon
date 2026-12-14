"""Small non-secret app settings (voice choice, speech rate, ...) — plain
JSON under the writable data dir, unlike config.py's API keys which go
through the OS credential store. Nothing sensitive lives here.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from .paths import data_dir

# Two saves at once (e.g. a toggle and "Reset position") must not undo each
# other: each read-modify-write of settings.json happens under this lock.
_write_lock = threading.RLock()

_DEFAULTS = {
    "voice_id": "",  # "" = OS default voice
    "voice_rate": 185,
    # On-screen companion (backend/companion/).
    "companion_enabled": True,
    "companion_show_buddy": True,
    "companion_voice_provider": "auto",  # auto (OpenAI if connected, else natural) | natural | system
    "companion_voice": "marin",  # OpenAI voice
    "natural_voice": "af_heart",  # Oculiz's natural voice (Kokoro), see voice/natural.py
    "voice_engine": "natural",  # main window's spoken replies: natural | system
    "mic_device": "auto",  # "auto" (never a Bluetooth mic for always-on listening) or a microphone's name
    "companion_model": "",  # "" = automatic; "tool:model" pins one
    # F49: Gemini's thinking on screen turns: "" (off: the model's default) or none/low/medium/high.
    "screen_thinking": "",
    # Phase 7: folders the Files profile may work in ("Always" on its card). Nothing by default.
    "files_approved_folders": [],
    "companion_language": "en",  # speech recognition; "auto" detects
    "companion_speech_speed": 1.0,
    # The O beside the cursor: "animated" (dreamy), "static", or "off"
    # (it then only appears while Oculiz is answering).
    "companion_cursor_style": "animated",
    # After a spoken answer, keep listening for the next thing (like a phone
    # assistant) until the user says they're done or goes quiet.
    "companion_conversation": True,
    # The floating Oculiz orb: shown or not, and whether it opens on hover or click.
    "orb_enabled": True,
    "orb_open_on": "hover",  # hover | click
    # "Hey Oculiz" (local wake word; works while the window is closed).
    "wake_word_enabled": True,
    # Closing the window keeps Oculiz running in the tray; start with Windows.
    "run_in_background": True,
    "start_at_login": True,
}


def _settings_path() -> Path:
    return data_dir() / "settings.json"


def load() -> dict:
    path = _settings_path()
    if not path.exists():
        return dict(_DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return dict(_DEFAULTS)
    merged = dict(_DEFAULTS)
    merged.update(data)
    return merged


def save(partial: dict) -> dict:
    return _write({k: v for k, v in partial.items() if k in _DEFAULTS})


def _write(partial: dict) -> dict:
    with _write_lock:
        current = load()
        current.update(partial)
        path = _settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        tmp.replace(path)  # never leave a half-written file behind
        return current


def load_all() -> dict:
    """Everything in settings.json, including keys other modules own."""
    return load()


def save_raw(partial: dict) -> dict:
    """Write keys that aren't user-facing settings (ids, internal state)."""
    return _write(partial)


# UIX-A: the UI executor's switch. Deliberately NOT in _DEFAULTS, so the generic save() drops it: only a click in
# Settings (its own route, routes.py) turns it on, never words, a model, a page or a file. Missing means off.
AUTOPILOT_KEY = "autopilot_enabled"


def autopilot_enabled() -> bool:
    return load().get(AUTOPILOT_KEY) is True


# Part A (F262): with Autopilot off, what a website task gets after the code's "Autopilot is off" line. "files"
# (default, pending Chetan's decision 4): Files does what it can without clicking inside pages; "line": the line only.
# Only settings.json changes it: no words, model output, page or file can.
AUTOPILOT_OFF_MODE_KEY = "autopilot_off_mode"
AUTOPILOT_OFF_MODES = ("files", "line")


def autopilot_off_mode() -> str:
    v = load().get(AUTOPILOT_OFF_MODE_KEY)
    return v if v in AUTOPILOT_OFF_MODES else "files"


# PR B (uix/own-browser): which browser Autopilot drives. "own" (Oculiz's own window, the default until Chetan's manual
# checks pass) or "yours" (the user's default browser, through the screen). Not in _DEFAULTS: the generic save drops
# it; only its Settings row (switches.set_browser) changes it. No words, model, page or file can.
AUTOPILOT_BROWSER_KEY = "autopilot_browser"
AUTOPILOT_BROWSERS = ("own", "yours")


def autopilot_browser() -> str:
    v = load().get(AUTOPILOT_BROWSER_KEY)
    return v if v in AUTOPILOT_BROWSERS else "own"


def set_autopilot_browser(value: str) -> str:
    if value in AUTOPILOT_BROWSERS:
        save_raw({AUTOPILOT_BROWSER_KEY: value})
    return autopilot_browser()


# PR D1: the "Connect <Service> to play without using credits" card. Local only, never in _DEFAULTS (the generic save
# drops them): nudge_<service>_last (when it was last shown, epoch seconds) and nudge_<service>_never (Don't ask again).
NUDGE_EVERY_S = 7 * 24 * 3600


def _nudge_key(service: str, what: str) -> str:
    return f"nudge_{''.join(ch for ch in str(service).lower() if ch.isalnum())}_{what}"


def nudge_due(service: str, now: float) -> bool:
    s = load()
    if s.get(_nudge_key(service, "never")):
        return False
    try:
        last = float(s.get(_nudge_key(service, "last")) or 0)
    except (TypeError, ValueError):
        last = 0.0
    return now - last >= NUDGE_EVERY_S


def nudge_answered(service: str, answer: str, now: float) -> None:
    """The card was shown (any answer, a timeout too); "never" is Don't ask again: permanent for that service."""
    data = {_nudge_key(service, "last"): float(now)}
    if answer == "never":
        data[_nudge_key(service, "never")] = True
    save_raw(data)


def set_autopilot_enabled(on: bool) -> bool:
    save_raw({AUTOPILOT_KEY: bool(on)})
    return autopilot_enabled()
