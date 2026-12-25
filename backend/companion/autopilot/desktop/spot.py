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


# A picture that may hold Oculiz's own drawings (bug 151: its windows couldn't be left out). Its mint is left out of
# the comparison, and every other piece of a wider area has to match, so what closed or moved still shows.
WIDER = 2.0
TILE = 32.0  # points: a small dialog's edge or button fills one. With 48 a closed one was missed; with these three
             # values none of 1,400 on drawn screens was, nor with SEEN 0.25 or SAME_TILE 0.35
SAME_TILE = 0.45  # one piece is smaller than the area SAME_EDGES was measured on, so JPEG costs it more
SEEN = 0.35  # the share of each piece that must not be under our own drawings
MINT = (140, 175)  # the hue (degrees) of everything the overlay draws: companion.css, --accent and --accent-2


def planned(frame, x: float, y: float, window, wider: float = 1.0) -> Optional[tuple]:
    """((x, y, w, h) in screen points, the picture there): the area around the point, inside the window and the frame."""
    try:
        from PIL import Image

        hw, hh = HALF_W * wider, HALF_H * wider
        x0, y0, x1, y1 = x - hw, y - hh, x + hw, y + hh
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


def _ours(img, size):
    """Where the picture may be Oculiz's own drawing: its mint, and the outline and glow right beside it."""
    import numpy as np
    from PIL import Image, ImageFilter

    h, s, v = (np.asarray(c, dtype="float32") for c in img.convert("RGB").resize(size).convert("HSV").split())
    h = h * 360 / 255
    mint = (h >= MINT[0]) & (h <= MINT[1]) & (s >= 70) & (v >= 70)
    return np.asarray(Image.fromarray((mint * 255).astype("uint8")).filter(ImageFilter.MaxFilter(7))) > 0


def same_beside_ours(before, now, scale: float) -> bool:
    """same(), when Oculiz's own drawings may be in either picture: only what is not under them counts, every piece of
    it must agree, and some of it must have shapes. When too little can be seen, no: then nothing is clicked."""
    import numpy as np

    size = before.size
    (g1, e1), (g2, e2) = _edges(before, size), _edges(now, size)
    seen = ~(_ours(before, size) | _ours(now, size))
    # cut evenly: a sliver left at the edge would be all ring
    xs, ys = (np.linspace(0, d, max(1, round(d / (TILE * scale))) + 1).astype(int) for d in size)
    shapes = False
    for y, y2 in zip(ys, ys[1:]):
        for x, x2 in zip(xs, xs[1:]):
            at = (slice(y, y2), slice(x, x2))
            m = seen[at]
            if m.mean() < SEEN:
                return False  # more than a pointer and a ring cover: this green is the app's
            a, b = e1[at][m], e2[at][m]
            if max(a.mean(), b.mean()) < FLAT:
                if abs(g1[at][m].mean() - g2[at][m].mean()) > SHADE:
                    return False
                continue
            if np.minimum(a, b).sum() / np.maximum(a, b).sum() < SAME_TILE:
                return False
            shapes = True
    return shapes
