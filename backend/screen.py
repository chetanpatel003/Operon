"""On-demand screen capture — never continuous, never background. A
screenshot is only ever taken at the moment a query is actually being
made (voice session start, or a user-checked "include screen" box on a
typed query), and only ever sent to a model if the request's own wording
indicates it's needed (see router.NEEDS_SCREEN). Nothing is captured
silently in between. Matches PRD 8.2 / 9.6 / Engineering Spec 3.3-3.4.
"""

from __future__ import annotations

import base64
import io

from PIL import ImageGrab

MAX_LONG_EDGE = 1568  # matches Claude's documented ideal max image dimension


def capture_screenshot_b64() -> str | None:
    """Returns a base64-encoded JPEG of the primary screen, or None if
    capture fails (e.g. no display available)."""
    try:
        img = ImageGrab.grab()
    except Exception:
        return None

    w, h = img.size
    scale = min(1.0, MAX_LONG_EDGE / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)))

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=82)
    return base64.b64encode(buf.getvalue()).decode("ascii")
