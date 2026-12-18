"""The engine's own settings, each changed only by a click on its Settings row (settings_only routes); none is in
settings._DEFAULTS, so the generic save drops them, and no words, model output, page or file can change them.

    companion_legacy        the old companion (Guide, Files, Answer, Autopilot routing) instead of the engine for a
                            new request. OFF by default (Chetan, 16 Dec 2026: the engine replaces the old companion;
                            nothing is deleted, the old one is parked behind this flag).
    engine_live             E6, live mode: an acting task keeps watching the front window and plans again when the screen
                            changes, until it's done, stopped, idle 2 minutes or at a limit. OFF by default.
    engine_disclosure_seen  the user read "What leaves your computer". Until then the engine sends nothing: no frame,
                            no screen text, no model call.
"""

from __future__ import annotations

from ... import settings

# Jarvis (17 Dec 2026): a new key. "companion_legacy", saved by earlier builds' Settings → More row, was left on and sent
# every request past the engine to the old intent routes (scroll → "next track", "No browser is in front", "I can't
# do that on your screen"). That saved value is ignored now, and the row is gone from Settings: Oculiz has one way of
# working. The flag stays for the suite (FORCE_LEGACY) and for a developer's settings.json.
OLD_LEGACY_KEY = "companion_legacy"
LEGACY_KEY = "companion_legacy_dev"
DISCLOSURE_KEY = "engine_disclosure_seen"
DISCLOSURE_VERSION = 1  # a new version of the screen is shown again
LIVE_DISCLOSURE_VERSION = 2  # E8: with live talk on, the screen names the audio stream: it must be read again

# Tests: the suite runs the old companion's tests with the legacy flag on (tests/conftest.py); an engine routing test
# turns this off. None: read settings.json.
FORCE_LEGACY = None


def legacy_on() -> bool:
    if FORCE_LEGACY is not None:
        return bool(FORCE_LEGACY)
    return settings.load().get(LEGACY_KEY) is True


def set_legacy(on: bool) -> bool:
    settings.save_raw({LEGACY_KEY: bool(on)})
    return settings.load().get(LEGACY_KEY) is True


def required_disclosure() -> int:
    from . import live

    return LIVE_DISCLOSURE_VERSION if live.enabled() else DISCLOSURE_VERSION


def disclosure_seen() -> bool:
    v = settings.load().get(DISCLOSURE_KEY)
    return isinstance(v, int) and not isinstance(v, bool) and v >= required_disclosure()


def set_disclosure_seen() -> bool:
    settings.save_raw({DISCLOSURE_KEY: required_disclosure()})
    return disclosure_seen()


LIVE_KEY = "engine_live"


def live_on() -> bool:
    return settings.load().get(LIVE_KEY) is True


def set_live(on: bool) -> bool:
    settings.save_raw({LIVE_KEY: bool(on)})
    return live_on() is bool(on)
