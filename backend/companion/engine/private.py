"""Private mode (Freefall parity, engine/freefall-parity): the engine sees and works in ONE app the user picked.

    off (default)  the engine reads the window in front, as before
    on             the engine reads only the shared app's windows: any other app in front gets one line and no look;
                   a picture of the screen is blacked out outside the shared window before it goes anywhere; the
                   engine opens only the shared app (and pages, only when the shared app is a browser)

The shared app is chosen by a click on its Settings row (settings_only route), never by words, a model, a page or a
file. The key is deliberately not in settings._DEFAULTS, so the generic save drops it. It is stored as the app's
identity (macOS bundle id, Windows process name) and the name the user saw.
"""

from __future__ import annotations

import base64
import io
from typing import Optional

from ... import settings

KEY = "engine_private_app"


def _norm(s: str) -> str:
    s = (s or "").strip().lower()
    return s[:-4] if s.endswith(".exe") else s


def shared() -> Optional[dict]:
    """{"id", "name"} of the shared app, or None when Private mode is off."""
    v = settings.load().get(KEY)
    if isinstance(v, dict) and str(v.get("id") or "").strip():
        return {"id": _norm(str(v["id"]))[:120], "name": str(v.get("name") or v["id"]).strip()[:60]}
    return None


def on() -> bool:
    return shared() is not None


def set_shared(app_id: str, name: str = "") -> Optional[dict]:
    """Settings row only. An empty id turns Private mode off."""
    app_id = _norm(app_id)[:120]
    settings.save_raw({KEY: {"id": app_id, "name": (name or app_id).strip()[:60]} if app_id else None})
    return shared()


def identity(window: dict) -> str:
    """A window's app identity, as Private mode stores it."""
    w = window or {}
    return _norm(str(w.get("bundle_id") or w.get("process") or w.get("app") or ""))


def allows(window: dict) -> bool:
    """Private mode off, or this window belongs to the shared app."""
    s = shared()
    if s is None:
        return True
    w = window or {}
    names = {_norm(str(w.get(k) or "")) for k in ("bundle_id", "process", "app")} - {""}
    return s["id"] in names


def line() -> str:
    s = shared()
    name = s["name"] if s else "the app you shared"
    return (f"Private mode is on, so I only see {name}. Bring it to the front, or turn Private mode off in Settings "
            f"→ Engine.")


def allows_app(name: str) -> bool:
    """The engine may open this app: Private mode off, or it is the shared app (by its identity or its name)."""
    s = shared()
    if s is None:
        return True
    n = _norm(name)
    return bool(n) and n in (s["id"], _norm(s["name"]))


def allows_pages() -> bool:
    """The engine may open a page: Private mode off, or the shared app is a browser it drives."""
    s = shared()
    if s is None:
        return True
    from ..autopilot.browser.driver import supported

    return bool(supported(s["id"]))


def mask(b64: str, origin: tuple, scale: float, rect) -> Optional[str]:
    """The screenshot (base64 PNG or JPEG of a display whose top-left is `origin`, `scale` pixels a point) with
    everything outside `rect` (x, y, w, h in logical points) painted black, in the same format. None when it can't be
    done: the caller then sends no picture at all (fail closed)."""
    try:
        from PIL import Image, ImageDraw

        raw = base64.b64decode(b64)
        img = Image.open(io.BytesIO(raw))
        fmt = (img.format or "PNG").upper()
        img = img.convert("RGB")
        x, y, w, h = (float(v) for v in rect)
        left = int(max(0, (x - origin[0]) * scale))
        top = int(max(0, (y - origin[1]) * scale))
        right = int(min(img.width, (x + w - origin[0]) * scale))
        bottom = int(min(img.height, (y + h - origin[1]) * scale))
        if right <= left or bottom <= top:
            return None
        d = ImageDraw.Draw(img)
        black = (0, 0, 0)
        if top > 0:
            d.rectangle([0, 0, img.width, top - 1], fill=black)
        if bottom < img.height:
            d.rectangle([0, bottom, img.width, img.height], fill=black)
        if left > 0:
            d.rectangle([0, top, left - 1, bottom], fill=black)
        if right < img.width:
            d.rectangle([right, top, img.width, bottom], fill=black)
        out = io.BytesIO()
        if fmt in ("JPEG", "JPG"):
            img.save(out, "JPEG", quality=85)
        else:
            img.save(out, "PNG")
        return base64.b64encode(out.getvalue()).decode("ascii")
    except Exception:
        return None


def shield(shot, window: Optional[dict]):
    """A platform Shot (base.Shot) as it may be used while Private mode is on: unchanged when it is off; else masked
    outside the shared window, with its full-size copy (on-device text reading) dropped. None when the window isn't
    the shared app's or the mask can't be made (fail closed)."""
    if shot is None or not on():
        return shot
    w = window or {}
    if not allows(w) or not w.get("rect"):
        return None
    mon = getattr(shot, "monitor", None)
    if mon is None or not getattr(mon, "w", 0):
        return None
    b64 = mask(shot.b64, (float(mon.x), float(mon.y)), float(shot.w) / float(mon.w), w["rect"])
    if not b64:
        return None
    import dataclasses

    return dataclasses.replace(shot, b64=b64, full=None)
