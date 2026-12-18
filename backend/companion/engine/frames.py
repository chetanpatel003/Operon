"""Frames for the planner: downscaled, and sent only when the screen changed since the last frame sent.

A frame the planner already saw is not sent again: the prompt says "screen unchanged" instead, so a task that waits
or retries costs text tokens only. Downscaling keeps the longest edge at MAX_EDGE pixels; the Screenshot's scale is
adjusted so a click_at in the small image still maps to the right logical point.
"""

from __future__ import annotations

import base64
import hashlib
import io
from typing import Optional

from ..autopilot.types import Screenshot

MAX_EDGE = 1024  # pixels, longest edge, sent to the planner
DIGEST_EDGE = 64  # the change test compares a tiny grey copy, so a blinking caret alone doesn't count
SPOT_THRESHOLD = 18  # one cell of the tiny copy this different: a part of the screen changed (a caret changes one by under 12)
CHANGE_THRESHOLD = 2.0  # mean absolute difference (0-255) on the tiny copy that counts as "changed"


def downscale(shot: Screenshot, max_edge: int = MAX_EDGE) -> Screenshot:
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(base64.b64decode(shot.b64))).convert("RGB")
    except Exception:
        return shot
    w, h = img.size
    k = max_edge / max(w, h)
    if k >= 1:
        return shot
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    small = img.resize((nw, nh))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=75)
    return Screenshot(b64=base64.b64encode(buf.getvalue()).decode("ascii"), px=(nw, nh), origin=shot.origin,
                      scale=shot.scale * (nw / w))


def _tiny(shot: Screenshot) -> Optional[bytes]:
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(base64.b64decode(shot.b64))).convert("L")
        return img.resize((DIGEST_EDGE, DIGEST_EDGE)).tobytes()
    except Exception:
        return None


class FrameGate:
    """Decides, per look, whether the planner gets a new frame."""

    def __init__(self, max_edge: int = MAX_EDGE, threshold: float = CHANGE_THRESHOLD) -> None:
        self.max_edge, self.threshold = max_edge, threshold
        self._last_tiny: Optional[bytes] = None
        self._last_digest: str = ""
        self.sent = 0
        self.skipped = 0

    def changed(self, shot: Screenshot) -> bool:
        tiny = _tiny(shot)
        if tiny is None:  # not a readable image: fall back to an exact digest
            d = hashlib.sha1(shot.b64.encode("ascii", "ignore")).hexdigest()
            return d != self._last_digest
        if self._last_tiny is None or len(tiny) != len(self._last_tiny):
            return True
        # Live, 18 Dec: Calculator showed 351 and the planner was told "unchanged" (a few digits hardly move the mean of
        # the whole screen), so it cleared the right answer and started again. One spot that changed is a change.
        diffs = [abs(a - b) for a, b in zip(tiny, self._last_tiny)]
        return sum(diffs) / len(diffs) >= self.threshold or max(diffs) >= SPOT_THRESHOLD

    def pick(self, shot: Optional[Screenshot]) -> Optional[Screenshot]:
        """The frame to send now, or None (no image, or the planner already saw this screen)."""
        if shot is None:
            return None
        if not self.changed(shot):
            self.skipped += 1
            return None
        self._last_tiny = _tiny(shot)
        self._last_digest = hashlib.sha1(shot.b64.encode("ascii", "ignore")).hexdigest()
        self.sent += 1
        return downscale(shot, self.max_edge)

    def forget(self) -> None:
        """The next frame is sent whatever it shows (a new task, or the planner asked to look again)."""
        self._last_tiny, self._last_digest = None, ""
