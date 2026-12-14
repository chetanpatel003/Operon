"""The two click-only Settings switches of the UI executor (UIX-A step 6). Both ship OFF.

- "Let Oculiz do tasks on screen": `autopilot_enabled` (backend/settings.py, deliberately not in `_DEFAULTS`).
- "Let Oculiz fill forms from my saved details": UIX-C's profile switch (`profile_data.enabled/set_enabled`). UIX-C's
  code isn't merged when this is written, so it is reached through the small `ProfileSwitch` protocol below: UIX-Z
  connects it with `connect_profile(profile_data)`. Until then the row reads "not available yet" and a click changes
  nothing.

The routes in companion/routes.py take the Settings window's key (security.settings_only): only a click in Settings
changes either. No words, model output, page or file can.
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

from ... import settings


@runtime_checkable
class ProfileSwitch(Protocol):
    def enabled(self) -> bool: ...

    def set_enabled(self, on: bool) -> None: ...


_profile: Optional[ProfileSwitch] = None


def connect_profile(switch: Optional[ProfileSwitch]) -> None:
    """UIX-Z: connect UIX-C's profile_data module (or a fake, in tests). None disconnects."""
    global _profile
    _profile = switch


def profile_connected() -> bool:
    return _profile is not None


def profile_enabled() -> bool:
    try:
        return bool(_profile is not None and _profile.enabled())
    except Exception:
        return False


def set_autopilot(on: bool) -> bool:
    return settings.set_autopilot_enabled(bool(on))


def set_browser(on: bool) -> bool:
    """PR B: the "use my own browser" row: on is "yours", off is "own" (Oculiz's window)."""
    want = "yours" if on else "own"
    return settings.set_autopilot_browser(want) == want


def set_profile(on: bool) -> bool:
    """The profile switch, when UIX-C's is connected; False (nothing changed) when it isn't."""
    if _profile is None:
        return False
    _profile.set_enabled(bool(on))
    return True


def listing() -> dict:
    return {
        "autopilot": {"on": settings.autopilot_enabled(), "title": "Let Oculiz do tasks on screen",
                      "line": "Oculiz clicks and types on websites for you, in its own window. It asks before it sends, "
                              "buys or changes anything, and never fills in passwords or card numbers."},
        "browser": {"on": settings.autopilot_browser() == "yours", "title": "Use my own browser for tasks on screen",
                    "line": "Oculiz works in the tab it opened in your browser (Safari, Chrome, Edge, Arc or Brave), "
                            "clicking on screen. Off: it uses its own window."},
        "profile": {"on": profile_enabled(), "available": profile_connected(),
                    "title": "Let Oculiz fill forms from my saved details",
                    "line": "Your name, email, phone and address, typed into forms only after you approve each task."},
    }
