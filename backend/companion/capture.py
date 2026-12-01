"""One screenshot of one monitor, at the size the model looks at.

The model answers in the screenshot's own pixel space ("ring the button at
612, 40, 88, 30"), so a Shot carries everything needed to turn those numbers
back into real screen positions: the monitor it came from (physical pixels on
the virtual desktop) and the scaled image size.

Oculiz's own overlay windows are excluded from capture by the shell
(SetWindowDisplayAffinity WDA_EXCLUDEFROMCAPTURE), so the model never sees
its own rings and companion drawn on top of the user's screen.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass, field

from .displays import Monitor, enable_dpi_awareness

# Long edge of the image the model sees. 1280 keeps a 1080p screen at
# 1280x720: small text is still legible and the request stays fast.
MAX_EDGE = 1280
JPEG_QUALITY = 80


@dataclass
class Shot:
    b64: str
    w: int  # scaled image size — the model's coordinate space
    h: int
    monitor: Monitor
    taken_at: float = field(default_factory=time.time)

    @property
    def sx(self) -> float:
        """Physical pixels per screenshot pixel, horizontally."""
        return self.monitor.w / self.w

    @property
    def sy(self) -> float:
        return self.monitor.h / self.h

    def to_shot(self, px: float, py: float) -> tuple[float, float]:
        """Physical screen point -> screenshot coordinates."""
        return ((px - self.monitor.x) / self.sx, (py - self.monitor.y) / self.sy)

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        """Screenshot coordinates -> physical screen point."""
        return (self.monitor.x + x * self.sx, self.monitor.y + y * self.sy)

    def meta(self) -> dict:
        return {"w": self.w, "h": self.h, "monitor": self.monitor.to_dict()}


def scaled_size(w: int, h: int, max_edge: int = MAX_EDGE) -> tuple[int, int]:
    scale = min(1.0, max_edge / max(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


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
    w, h = scaled_size(*img.size, max_edge=max_edge)
    if (w, h) != img.size:
        from PIL import Image

        img = img.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return Shot(base64.b64encode(buf.getvalue()).decode("ascii"), w, h, monitor)
