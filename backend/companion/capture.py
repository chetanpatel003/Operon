"""One screenshot of one monitor, at the size the model looks at.

The model answers in the screenshot's own pixel space ("ring the button at
612, 40, 88, 30"), so a Shot carries everything needed to turn those numbers
back into real screen positions: the monitor it came from (physical pixels on
the virtual desktop) and the scaled image size.

Oculiz's own overlay windows are left out by the shell while a picture is
taken (platform/unseen.py, used by the platforms' capture and capture_area),
so the model never sees its own rings and companion on the user's screen.
"""

from __future__ import annotations

import base64
import io

from .displays import Monitor, enable_dpi_awareness

from .platform.base import MAX_EDGE, Shot, scaled_size  # noqa: F401  (kept importable from here)

JPEG_QUALITY = 80


def capture_area(rect) -> object | None:
    """A PIL picture of one small area (x, y, w, h), without the pointer; kept by the caller only. None if unreadable."""
    enable_dpi_awareness()
    try:
        from PIL import ImageGrab

        x, y, w, h = (round(v) for v in rect)
        return ImageGrab.grab(bbox=(x, y, x + w, y + h), include_layered_windows=True, all_screens=True).convert("RGB")
    except Exception:
        return None


def capture(monitor: Monitor, max_edge: int = MAX_EDGE, quality: int = JPEG_QUALITY) -> Shot | None:
    """Grab `monitor`. Returns None if the screen can't be read."""
    enable_dpi_awareness()
    try:
        from PIL import ImageGrab

        bbox = (monitor.x, monitor.y, monitor.x + monitor.w, monitor.y + monitor.h)
        # include_layered_windows: menus, tooltips and dropdowns are layered
        # windows on Windows — without this a question about an open menu
        # would be answered from a screenshot that doesn't show the menu.
        img = ImageGrab.grab(bbox=bbox, include_layered_windows=True, all_screens=True)
    except Exception:
        return None
    full = img.convert("RGB")
    w, h = scaled_size(*img.size, max_edge=max_edge)
    if (w, h) != img.size:
        from PIL import Image

        img = img.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return Shot(base64.b64encode(buf.getvalue()).decode("ascii"), w, h, monitor, full=full)
