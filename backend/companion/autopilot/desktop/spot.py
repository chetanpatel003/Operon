"""Does the screen still show, at the point about to be clicked, what the planner saw there? (bug 5)

Only for a click the planner aimed at a picture, when Accessibility can't say what is at the point. The planner's own
picture around the point is compared with a fresh capture of that small area. What counts is shapes (edges), not
colours: a button that lights up under the pointer is the same button, a caret is a speck, and a dialog that closed
leaves other shapes. Nothing is stored, traced or sent.
"""

from __future__ import annotations

import base64
import io
from typing import Optional

HALF_W, HALF_H = 60.0, 24.0  # points around the click: about a button and its label
SAME_EDGES = 0.55  # the share of the edges both have, above which it is the same thing. Measured on two real screens, 600
                   # spots: the same spot 0.63 or more (JPEG and resizing cost the rest), another spot 0.50 at most
FLAT = 3.0  # mean edge strength (0 to 255) below which an area has no shapes: then only its shade can be compared
SHADE = 40.0  # how far apart two flat areas' mean shade (0 to 255) may be: a lit button, not another surface


def planned(frame, x: float, y: float, window) -> Optional[tuple]:
    """((x, y, w, h) in screen points, the picture there): the area around the point, inside the window and the frame."""
    try:
        from PIL import Image

        x0, y0, x1, y1 = x - HALF_W, y - HALF_H, x + HALF_W, y + HALF_H
        if window:
            x0, y0 = max(x0, window[0]), max(y0, window[1])
            x1, y1 = min(x1, window[0] + window[2]), min(y1, window[1] + window[3])
        (ox, oy), s = frame.origin, frame.scale
        a, b = max(0, round((x0 - ox) * s)), max(0, round((y0 - oy) * s))
        c, d = min(frame.px[0], round((x1 - ox) * s)), min(frame.px[1], round((y1 - oy) * s))
        if c - a < 4 or d - b < 4:
            return None
        img = Image.open(io.BytesIO(base64.b64decode(frame.b64))).crop((a, b, c, d))
        return (ox + a / s, oy + b / s, (c - a) / s, (d - b) / s), img
    except Exception:
        return None


def _edges(img, size):
    import numpy as np
    from PIL import ImageFilter

    g = np.asarray(img.convert("L").resize(size).filter(ImageFilter.GaussianBlur(0.8)), dtype="float32")
    e = np.zeros_like(g)
    e[:, 1:] += np.abs(np.diff(g, axis=1))
    e[1:, :] += np.abs(np.diff(g, axis=0))
    return g, e


def same(before, now) -> bool:
    """Two pictures of one area show the same thing."""
    import numpy as np

    (g1, e1), (g2, e2) = _edges(before, before.size), _edges(now, before.size)
    if max(e1.mean(), e2.mean()) < FLAT:
        return bool(abs(g1.mean() - g2.mean()) <= SHADE)
    if min(e1.mean(), e2.mean()) <= 0:
        return False
    e1, e2 = e1 / e1.mean(), e2 / e2.mean()  # a lit or dimmed button: the same shapes, stronger or weaker
    return bool(np.minimum(e1, e2).sum() / np.maximum(e1, e2).sum() >= SAME_EDGES)
