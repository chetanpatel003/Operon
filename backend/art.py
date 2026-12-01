"""Oculiz's own art engine: premium visuals made on this PC, no AI service.

Every picture is drawn from a style, a palette and a seed, so the same
inputs always give the same image. Used for template samples, slide covers,
website pictures when AI photos are off (or fail), and motion videos.

Styles: mesh, orbs, ribbons, landscape, bauhaus, arches, botanical, confetti,
blocks, rings, plus mockups: dashboard, phone, booking.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

STYLES = ("mesh", "orbs", "ribbons", "landscape", "bauhaus", "arches", "botanical", "confetti", "blocks", "rings",
          "dashboard", "phone", "booking")


# ---------------------------------------------------------------- colour helpers
def rgb(h) -> tuple:
    if isinstance(h, (tuple, list)):
        return tuple(int(v) for v in h[:3])
    h = str(h).lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (40, 40, 40)


def mix(a, b, t: float) -> tuple:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def lum(c) -> float:
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255


def _pal(palette) -> list[tuple]:
    p = [rgb(c) for c in (palette or [])][:6]
    while len(p) < 4:
        p.append([(16, 22, 24), (31, 227, 161), (110, 140, 255), (245, 240, 232)][len(p)])
    return p


def _grain(img: Image.Image, amount: float = 6.0, seed: int = 0) -> Image.Image:
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    n = np.random.default_rng(seed).normal(0, amount, a.shape[:2])[..., None]
    return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8))


def _vgrad(w: int, h: int, top, bottom, gamma: float = 1.0) -> Image.Image:
    t = (np.linspace(0, 1, h) ** gamma)[:, None, None]
    a = np.array(top, float)[None, None] * (1 - t) + np.array(bottom, float)[None, None] * t
    return Image.fromarray(np.repeat(a, w, axis=1).astype(np.uint8))


def _blobs(img: Image.Image, colors, rng: random.Random, n: int = 5, alpha=(150, 230), blur: float = 0.16):
    w, h = img.size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(n):
        c = colors[i % len(colors)]
        rx, ry = rng.uniform(0.25, 0.55) * w, rng.uniform(0.25, 0.55) * h
        cx, cy = rng.uniform(-0.1, 1.1) * w, rng.uniform(-0.1, 1.1) * h
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=c + (rng.randint(*alpha),))
    layer = layer.filter(ImageFilter.GaussianBlur(min(w, h) * blur))
    img.paste(layer, (0, 0), layer)
    return img


def _font(size: int, bold: bool = False):
    for name in (("segoeuib.ttf", "seguisb.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ---------------------------------------------------------------- styles
def _mesh(w, h, p, rng):
    """Aurora gradient: a deep base with saturated, softly blended light."""
    light = lum(p[0]) > 0.6
    top = p[0]
    bottom = mix(p[0], p[2], 0.35) if not light else mix(p[0], p[1], 0.18)
    img = _vgrad(w, h, top, bottom)
    cols = [p[1], p[2], mix(p[1], p[2], 0.5), mix(p[1], (255, 255, 255), 0.25)]
    _blobs(img, cols, rng, n=6, alpha=(170, 235), blur=0.11)
    _blobs(img, [mix(p[2], p[1], 0.3), p[1]], rng, n=3, alpha=(110, 170), blur=0.07)
    # a soft diagonal sheen for depth
    sheen = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sheen).polygon([(w * 0.1, 0), (w * 0.45, 0), (w * 0.15, h), (-w * 0.2, h)], fill=(255, 255, 255, 26))
    img.paste(sheen.filter(ImageFilter.GaussianBlur(w * 0.05)), (0, 0), sheen.filter(ImageFilter.GaussianBlur(w * 0.05)))
    return img


def _sphere(size: int, base, rim, light=(-0.55, -0.6, 0.58), glass: bool = False) -> Image.Image:
    """A lit 3D sphere (RGBA): diffuse, specular highlight, fresnel rim."""
    r = size / 2
    y, x = np.mgrid[0:size, 0:size].astype(float)
    dx, dy = (x + 0.5 - r) / r, (y + 0.5 - r) / r
    d2 = dx * dx + dy * dy
    inside = d2 <= 1
    nz = np.sqrt(np.clip(1 - d2, 0, 1))
    L = np.array(light) / np.linalg.norm(light)
    diff = np.clip(dx * L[0] + dy * L[1] + nz * L[2], 0, 1)
    # Blinn-Phong highlight towards the viewer.
    H = L + np.array([0, 0, 1.0])
    H /= np.linalg.norm(H)
    spec = np.clip(dx * H[0] + dy * H[1] + nz * H[2], 0, 1) ** 60
    fres = (1 - nz) ** 2.2
    b, rc = np.array(base, float), np.array(rim, float)
    col = b[None, None] * (0.32 + 0.78 * diff[..., None]) + rc[None, None] * (fres[..., None] * 0.65)
    col = col + 255 * (spec[..., None] * (1.1 if glass else 0.85))
    soft = np.clip((1 - np.sqrt(d2)) * r / 1.2, 0, 1)  # anti-aliased edge
    alpha = soft * (0.55 + 0.45 * fres if glass else 1.0)
    alpha = np.where(inside, alpha, 0)
    out = np.dstack([np.clip(col, 0, 255), alpha * 255]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def _orbs(w, h, p, rng):
    img = _mesh(w, h, [mix(p[0], (0, 0, 0), 0.05), p[1], p[2], p[0]], rng).convert("RGBA")
    m = min(w, h)
    spots = []
    for i in range(rng.randint(4, 6)):
        s = int(m * rng.uniform(0.14, 0.42) * (1.25 if i == 0 else 1))
        cx, cy = rng.uniform(0.12, 0.88) * w, rng.uniform(0.15, 0.85) * h
        spots.append((s, cx, cy))
    spots.sort()
    for i, (s, cx, cy) in enumerate(spots):
        base = p[1 + i % 3] if i % 3 != 2 else mix(p[1], p[2], 0.5)
        rim = mix(p[(i + 2) % 4], (255, 255, 255), 0.3)
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse([cx - s * 0.42, cy + s * 0.38, cx + s * 0.52, cy + s * 0.58], fill=(0, 0, 0, 90))
        shadow = shadow.filter(ImageFilter.GaussianBlur(s * 0.12))
        img.alpha_composite(shadow)
        sp = _sphere(s, base, rim, glass=(i == 1))
        img.alpha_composite(sp, (int(cx - s / 2), int(cy - s / 2)))
    return img.convert("RGB")


def _ribbons(w, h, p, rng):
    img = _vgrad(w, h, mix(p[0], (0, 0, 0), 0.1), mix(p[0], (255, 255, 255), 0.06)).convert("RGBA")
    X = np.arange(w)[None, :].astype(float)
    Y = np.arange(h)[:, None].astype(float)
    for i in range(5):
        c = np.array(p[1 + i % 3] if i < 3 else mix(p[1 + i % 3], p[(i + 1) % 3 + 1], 0.5), float)
        f1, f2 = rng.uniform(0.6, 1.6) * math.pi / w, rng.uniform(1.5, 3.0) * math.pi / w
        ph1, ph2 = rng.uniform(0, 6.28), rng.uniform(0, 6.28)
        mid = h * (0.2 + 0.15 * i) + h * 0.16 * np.sin(X * f1 + ph1) + h * 0.05 * np.sin(X * f2 + ph2)
        thick = h * (0.09 + 0.05 * np.sin(X * f1 * 0.7 + ph2) ** 2)
        top, bot = mid - thick / 2, mid + thick / 2
        t = (Y - top) / np.maximum(bot - top, 1)
        mask = np.clip(np.minimum(Y - top, bot - Y) / 1.5, 0, 1)
        # cylinder shading: bright crest, dark underside, thin sheen
        shade = 0.42 + 0.75 * np.sin(np.clip(t, 0, 1) * math.pi) ** 0.8 - 0.25 * np.clip(t, 0, 1)
        sheen = np.exp(-((t - 0.28) ** 2) / 0.004) * 0.5
        col = c[None, None] * shade[..., None] + 255 * sheen[..., None]
        rgba = np.dstack([np.clip(col, 0, 255), mask * 255]).astype(np.uint8)
        layer = Image.fromarray(rgba, "RGBA")
        sh = Image.fromarray((np.dstack([np.zeros((h, w, 3)), mask * 110])).astype(np.uint8), "RGBA")
        sh = sh.filter(ImageFilter.GaussianBlur(h * 0.025))
        img.alpha_composite(sh, (0, int(h * 0.02)))
        img.alpha_composite(layer)
    return img.convert("RGB")


def _ridge(n: int, rng: random.Random, rough: float = 0.55) -> np.ndarray:
    size = 1
    while size < n:
        size *= 2
    pts = np.zeros(size + 1)
    pts[0], pts[-1] = rng.uniform(-1, 1), rng.uniform(-1, 1)
    step, amp = size, 1.0
    while step > 1:
        half = step // 2
        for i in range(half, size, step):
            pts[i] = (pts[i - half] + pts[i + half]) / 2 + rng.uniform(-amp, amp)
        amp *= rough
        step = half
    return np.interp(np.linspace(0, size, n), np.arange(size + 1), pts)


def _landscape(w, h, p, rng):
    """Layered ranges in morning haze: palette sky, glowing sun, aerial perspective."""
    sky_top = mix(p[0], p[2], 0.45)
    horizon = mix(p[1], (255, 255, 255), 0.45)
    img = _vgrad(w, h, sky_top, horizon, 0.75).convert("RGBA")
    sx, sy, sr = rng.uniform(0.3, 0.7) * w, rng.uniform(0.34, 0.44) * h, min(w, h) * rng.uniform(0.07, 0.1)
    sun = mix(p[1], (255, 250, 238), 0.6)
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([sx - sr * 4, sy - sr * 4, sx + sr * 4, sy + sr * 4], fill=sun + (70,))
    gd.ellipse([sx - sr * 2, sy - sr * 2, sx + sr * 2, sy + sr * 2], fill=sun + (90,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(sr * 1.2)))
    ImageDraw.Draw(img).ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=sun + (255,))
    far = mix(mix(horizon, p[2], 0.35), sky_top, 0.25)
    near = mix(p[0], (0, 0, 0), 0.25)
    layers = 5
    Y = np.arange(h)[:, None]
    for i in range(layers):
        t = i / (layers - 1)
        col = mix(mix(far, near, t ** 0.8), p[2], 0.18 * (1 - t))
        base = h * (0.5 + 0.1 * i)
        amp = h * (0.13 - 0.012 * i)
        ridge = _ridge(w, rng, 0.42 + 0.03 * i)
        k = max(3, w // 90)
        ridge = np.convolve(np.pad(ridge, k, mode="edge"), np.ones(k) / k, mode="same")[k:-k]
        ridge = (ridge - ridge.min()) / max(1e-6, ridge.max() - ridge.min())
        top = base - ridge * amp
        mask = np.clip(Y - top[None, :], 0, 1.0)
        shade = np.clip((Y - top[None, :]) / (h * 0.25), 0, 1) * 0.18  # darker toward the foot
        cc = np.array(col, float)[None, None] * (1 - shade[..., None])
        layer = np.dstack([cc, mask[..., None] * 255])
        img.alpha_composite(Image.fromarray(layer.astype(np.uint8), "RGBA"))
        if i < layers - 1:
            mist = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(mist).rectangle([0, base - h * 0.01, w, base + h * 0.07], fill=horizon + (60,))
            img.alpha_composite(mist.filter(ImageFilter.GaussianBlur(h * 0.035)))
    return img.convert("RGB")


def _bauhaus(w, h, p, rng):
    paper = mix(p[3], (255, 255, 255), 0.25) if lum(p[3]) > 0.5 else (244, 239, 230)
    img = Image.new("RGB", (w, h), paper)
    d = ImageDraw.Draw(img)
    cols, rows = (4, 3) if w >= h else (3, 4)
    cw, ch = w / cols, h / rows
    inks = [p[0], p[1], p[2], mix(p[1], p[2], 0.5), mix(p[0], paper, 0.75)]
    for r in range(rows):
        for c in range(cols):
            x0, y0, x1, y1 = c * cw, r * ch, (c + 1) * cw, (r + 1) * ch
            bgc = rng.choice(inks + [paper, paper])
            fg = rng.choice([k for k in inks if k != bgc] or [p[1]])
            d.rectangle([x0, y0, x1, y1], fill=bgc)
            kind = rng.choice(["circle", "half", "quarter", "arch", "stripes", "tri", "dots", "ring"])
            m = min(cw, ch)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if kind == "circle":
                d.ellipse([cx - m * 0.38, cy - m * 0.38, cx + m * 0.38, cy + m * 0.38], fill=fg)
            elif kind == "ring":
                d.ellipse([cx - m * 0.4, cy - m * 0.4, cx + m * 0.4, cy + m * 0.4], outline=fg, width=int(m * 0.12))
            elif kind == "half":
                start = rng.choice([0, 90, 180, 270])
                d.pieslice([cx - m * 0.45, cy - m * 0.45, cx + m * 0.45, cy + m * 0.45], start, start + 180, fill=fg)
            elif kind == "quarter":
                corner = rng.choice([(x0, y0, 0), (x1, y0, 90), (x1, y1, 180), (x0, y1, 270)])
                ax, ay, a0 = corner
                d.pieslice([ax - m, ay - m, ax + m, ay + m], a0, a0 + 90, fill=fg)
            elif kind == "arch":
                aw = m * 0.6
                d.rectangle([cx - aw / 2, cy, cx + aw / 2, y1], fill=fg)
                d.pieslice([cx - aw / 2, cy - aw / 2, cx + aw / 2, cy + aw / 2], 180, 360, fill=fg)
            elif kind == "stripes":
                n = 5
                for k in range(n):
                    yy = y0 + ch * (0.18 + k * 0.14)
                    d.rectangle([x0 + cw * 0.15, yy, x1 - cw * 0.15, yy + ch * 0.06], fill=fg)
            elif kind == "tri":
                d.polygon([(x0 + cw * 0.15, y1 - ch * 0.15), (x1 - cw * 0.15, y1 - ch * 0.15), (cx, y0 + ch * 0.15)], fill=fg)
            else:
                for i in range(4):
                    for j in range(4):
                        px, py = x0 + cw * (0.2 + i * 0.2), y0 + ch * (0.2 + j * 0.2)
                        rr = m * 0.045
                        d.ellipse([px - rr, py - rr, px + rr, py + rr], fill=fg)
    return img


def _arches(w, h, p, rng):
    """Rainbow arches on a ground line with a sun: calm, modern, warm."""
    bg = mix(p[3], (255, 255, 255), 0.3) if lum(p[3]) > 0.45 else mix(p[0], (255, 255, 255), 0.85)
    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    ground = h * 0.8
    d.rectangle([0, ground, w, h], fill=mix(bg, p[0], 0.08))
    wide = w > h * 1.2
    cols = [p[1], mix(p[1], p[2], 0.5), p[2], mix(p[2], bg, 0.45), mix(p[0], bg, 0.25)]
    sets = [(0.38 if wide else 0.5, min(w * (0.3 if wide else 0.44), h * 0.64), 0)]
    if wide:
        sets.append((0.72, sets[0][1] * 0.66, 2))
    for cxf, R, rot in sets:
        cx = w * cxf
        order = cols[rot:] + cols[:rot]
        for i in range(5):
            rr = R * (1 - i * 0.16)
            d.pieslice([cx - rr, ground - rr, cx + rr, ground + rr], 180, 360, fill=order[i])
        d.pieslice([cx - R * 0.2, ground - R * 0.2, cx + R * 0.2, ground + R * 0.2], 180, 360, fill=bg)
    groups = len(sets)
    sr = min(w, h) * 0.075
    sx = w * (0.82 if groups == 2 else rng.choice([0.2, 0.8]))
    sy = h * 0.2
    d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=p[1])
    return img


def _leaf(d, x, y, length, width, angle, color, vein):
    pts = []
    for s in (1, -1):
        for k in range(21):
            t = k / 20 if s == 1 else 1 - k / 20
            px = t * length
            py = s * width * math.sin(math.pi * t) ** 0.9 * (1 - 0.25 * t)
            pts.append((px, py))
    ca, sa = math.cos(angle), math.sin(angle)
    poly = [(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in pts]
    d.polygon(poly, fill=color)
    d.line([(x, y), (x + length * ca * 0.95, y + length * sa * 0.95)], fill=vein, width=max(1, int(width * 0.08)))


def _botanical(w, h, p, rng):
    bg = mix(p[3], (255, 255, 255), 0.2) if lum(p[3]) > 0.5 else mix(p[0], (250, 248, 242), 0.9)
    img = Image.new("RGBA", (w, h), bg + (255,))
    greens = [p[2], mix(p[2], p[0], 0.35), mix(p[2], (255, 255, 255), 0.25), p[1]]
    m = min(w, h)
    for layer in range(3):
        lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        for _ in range(5 + layer * 3):
            # a stem with leaves
            sx, sy = rng.uniform(-0.1, 1.1) * w, rng.choice([h * 1.05, rng.uniform(0.6, 1.1) * h])
            ang = rng.uniform(-math.pi * 0.8, -math.pi * 0.2)
            length = m * rng.uniform(0.35, 0.7)
            col = rng.choice(greens)
            vein = mix(col, (255, 255, 255), 0.25)
            ex, ey = sx + math.cos(ang) * length, sy + math.sin(ang) * length
            d.line([(sx, sy), (ex, ey)], fill=mix(col, (0, 0, 0), 0.2), width=max(2, int(m * 0.006)))
            for k in range(7):
                t = 0.18 + k * 0.12
                px, py = sx + (ex - sx) * t, sy + (ey - sy) * t
                side = 1 if k % 2 else -1
                _leaf(d, px, py, m * rng.uniform(0.09, 0.15) * (1.1 - t * 0.5), m * 0.035 * (1.1 - t * 0.4),
                      ang + side * rng.uniform(0.6, 1.0), col, vein)
            _leaf(d, ex, ey, m * 0.1, m * 0.03, ang, col, vein)
        shadow = lay.split()[3].filter(ImageFilter.GaussianBlur(m * 0.012))
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sh.putalpha(shadow.point(lambda v: int(v * 0.35)))
        img.alpha_composite(sh, (int(m * 0.01), int(m * 0.015)))
        img.alpha_composite(lay)
    return img.convert("RGB")


def _confetti(w, h, p, rng):
    img = _mesh(w, h, [p[0], mix(p[1], p[0], 0.4), mix(p[2], p[0], 0.4), p[0]], rng).convert("RGBA")
    m = min(w, h)
    bokeh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bokeh)
    for _ in range(26):
        r = m * rng.uniform(0.02, 0.07)
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        c = mix(rng.choice(p[1:]), (255, 255, 255), 0.4)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=c + (rng.randint(40, 110),))
    img.alpha_composite(bokeh.filter(ImageFilter.GaussianBlur(m * 0.01)))
    conf = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(conf)
    for _ in range(170):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        c = rng.choice(p[1:] + [mix(p[1], (255, 255, 255), 0.5), (255, 214, 120)])
        s = m * rng.uniform(0.008, 0.02)
        a = rng.uniform(0, math.pi)
        if rng.random() < 0.6:
            dx, dy = math.cos(a) * s * 1.8, math.sin(a) * s * 1.8
            ex, ey = -math.sin(a) * s * 0.7, math.cos(a) * s * 0.7
            cd.polygon([(x - dx - ex, y - dy - ey), (x + dx - ex, y + dy - ey), (x + dx + ex, y + dy + ey), (x - dx + ex, y - dy + ey)], fill=c + (255,))
        else:
            cd.ellipse([x - s, y - s, x + s, y + s], fill=c + (255,))
    img.alpha_composite(conf)
    return img.convert("RGB")


def _blocks(w, h, p, rng):
    img = _vgrad(w, h, mix(p[0], (255, 255, 255), 0.05), mix(p[0], (0, 0, 0), 0.15)).convert("RGBA")
    d = ImageDraw.Draw(img)
    s = min(w, h) * 0.075
    cols, rows = int(w / (s * 1.73)) + 3, int(h / s) + 4
    cells = []
    for gy in range(rows):
        for gx in range(cols):
            if rng.random() < 0.38:
                cells.append((gx, gy, rng.uniform(0.4, 2.6), rng.choice(p[1:4])))
    cells.sort(key=lambda c: (c[1], c[0]))
    for gx, gy, hgt, base in cells:
        cx = gx * s * 1.73 + (s * 0.866 if gy % 2 else 0) - s
        cy = gy * s * 0.5 * 1.0 * 1.0 + gy * s * 0.5 - s
        top = [(cx, cy - s * hgt), (cx + s * 0.866, cy - s * 0.5 - s * hgt), (cx + s * 1.732, cy - s * hgt), (cx + s * 0.866, cy + s * 0.5 - s * hgt)]
        left = [(cx, cy - s * hgt), (cx + s * 0.866, cy + s * 0.5 - s * hgt), (cx + s * 0.866, cy + s * 0.5), (cx, cy)]
        right = [(cx + s * 0.866, cy + s * 0.5 - s * hgt), (cx + s * 1.732, cy - s * hgt), (cx + s * 1.732, cy), (cx + s * 0.866, cy + s * 0.5)]
        d.polygon(left, fill=mix(base, (0, 0, 0), 0.28))
        d.polygon(right, fill=mix(base, (0, 0, 0), 0.5))
        d.polygon(top, fill=mix(base, (255, 255, 255), 0.18))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    _blobs(glow, [p[1]], rng, n=2, alpha=(40, 70), blur=0.2)
    img.alpha_composite(glow)
    return img.convert("RGB")


def _rings(w, h, p, rng):
    bg = mix(p[0], (0, 0, 0), 0.35) if lum(p[0]) < 0.5 else (12, 14, 18)
    img = Image.new("RGBA", (w, h), bg + (255,))
    _blobs(img, [p[1], p[2]], rng, n=3, alpha=(40, 80), blur=0.22)
    cx, cy = w * rng.uniform(0.55, 0.7), h * rng.uniform(0.4, 0.6)
    m = min(w, h)
    line = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(line)
    for i in range(9):
        r = m * (0.12 + i * 0.075)
        c = mix(p[1], p[2], i / 8)
        ld.ellipse([cx - r, cy - r * 0.92, cx + r, cy + r * 0.92], outline=c + (int(220 - i * 18),), width=max(2, int(m * 0.004)))
        a = rng.uniform(0, math.tau)
        dx, dy = cx + r * math.cos(a), cy + r * 0.92 * math.sin(a)
        dr = m * 0.012
        ld.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=mix(c, (255, 255, 255), 0.5) + (255,))
    img.alpha_composite(line.filter(ImageFilter.GaussianBlur(m * 0.012)))
    img.alpha_composite(line)
    core = _sphere(int(m * 0.2), p[1], p[2])
    img.alpha_composite(core, (int(cx - m * 0.1), int(cy - m * 0.1)))
    return img.convert("RGB")


# ---------------------------------------------------------------- mockups
def _rr(d, box, r, fill=None, outline=None, width=1):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def _dashboard(w, h, p, rng):
    """A product UI on a soft backdrop: sidebar, KPI cards, a chart and a board."""
    img = _mesh(w, h, [mix(p[1], (255, 255, 255), 0.82), mix(p[1], (255, 255, 255), 0.5), mix(p[2], (255, 255, 255), 0.55), (255, 255, 255)], rng)
    d = ImageDraw.Draw(img)
    m = min(w, h)
    x0, y0, x1, y1 = w * 0.07, h * 0.1, w * 0.93, h * 0.98
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + m * 0.02, x1, y1 + m * 0.02], radius=m * 0.03, fill=(10, 20, 40, 70))
    img.paste(sh.filter(ImageFilter.GaussianBlur(m * 0.03)), (0, 0), sh.filter(ImageFilter.GaussianBlur(m * 0.03)))
    d = ImageDraw.Draw(img)
    _rr(d, [x0, y0, x1, y1], m * 0.03, fill=(255, 255, 255))
    ink, sub, line = (15, 23, 42), (120, 130, 150), (232, 235, 241)
    # window bar
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        r = m * 0.009
        d.ellipse([x0 + m * 0.03 + i * m * 0.028 - r, y0 + m * 0.03 - r, x0 + m * 0.03 + i * m * 0.028 + r, y0 + m * 0.03 + r], fill=c)
    # sidebar
    sbw = (x1 - x0) * 0.2
    d.rectangle([x0, y0 + m * 0.06, x0 + sbw, y1 - m * 0.03], fill=(248, 249, 252))
    f, fb, fs = _font(int(m * 0.026)), _font(int(m * 0.03), True), _font(int(m * 0.022))
    d.text((x0 + m * 0.03, y0 + m * 0.085), "Taskflow", font=fb, fill=ink)
    for i, lab in enumerate(["Home", "My tasks", "Projects", "Calendar", "Reports"]):
        yy = y0 + m * (0.15 + i * 0.055)
        if i == 2:
            _rr(d, [x0 + m * 0.018, yy - m * 0.012, x0 + sbw - m * 0.018, yy + m * 0.038], m * 0.012, fill=mix(p[1], (255, 255, 255), 0.85))
        d.ellipse([x0 + m * 0.03, yy + m * 0.004, x0 + m * 0.046, yy + m * 0.02], fill=p[1] if i == 2 else (200, 205, 215))
        d.text((x0 + m * 0.058, yy - m * 0.002), lab, font=f, fill=ink if i == 2 else sub)
    cx0 = x0 + sbw + m * 0.035
    d.text((cx0, y0 + m * 0.08), "Q4 launch", font=_font(int(m * 0.042), True), fill=ink)
    # KPI cards
    kw = (x1 - cx0 - m * 0.035 - m * 0.04) / 3
    for i, (lab, val, ch) in enumerate([("Tasks done", "128", "+18%"), ("On track", "92%", "+4%"), ("Cycle time", "2.4d", "-12%")]):
        kx = cx0 + i * (kw + m * 0.02)
        _rr(d, [kx, y0 + m * 0.15, kx + kw, y0 + m * 0.27], m * 0.016, fill=(248, 249, 252), outline=line)
        d.text((kx + m * 0.02, y0 + m * 0.165), lab, font=fs, fill=sub)
        d.text((kx + m * 0.02, y0 + m * 0.195), val, font=_font(int(m * 0.045), True), fill=ink)
        d.text((kx + kw - m * 0.075, y0 + m * 0.21), ch, font=fs, fill=p[2] if ch.startswith("+") else p[1])
    # chart
    gx0, gy0, gx1, gy1 = cx0, y0 + m * 0.3, cx0 + (x1 - cx0 - m * 0.035) * 0.58, y1 - m * 0.05
    _rr(d, [gx0, gy0, gx1, gy1], m * 0.016, outline=line, fill=(255, 255, 255))
    d.text((gx0 + m * 0.02, gy0 + m * 0.015), "Weekly progress", font=_font(int(m * 0.026), True), fill=ink)
    n = 8
    vals = [rng.uniform(0.35, 0.95) for _ in range(n)]
    vals.sort()
    bw = (gx1 - gx0 - m * 0.06) / n
    for i, v in enumerate(vals):
        bx = gx0 + m * 0.03 + i * bw
        top = gy1 - m * 0.03 - v * (gy1 - gy0 - m * 0.09)
        _rr(d, [bx + bw * 0.18, top, bx + bw * 0.82, gy1 - m * 0.03], bw * 0.2, fill=mix(p[1], (255, 255, 255), 0.55 - 0.5 * i / n))
    # board
    bx0 = gx1 + m * 0.02
    for j, (lab, col) in enumerate([("In progress", p[1]), ("Review", p[2])]):
        by = gy0 + j * (gy1 - gy0) / 2
        d.text((bx0, by + m * 0.005), lab, font=_font(int(m * 0.024), True), fill=ink)
        for k in range(2):
            cy = by + m * (0.045 + k * 0.075)
            _rr(d, [bx0, cy, x1 - m * 0.035, cy + m * 0.062], m * 0.012, fill=(248, 249, 252), outline=line)
            d.rectangle([bx0 + m * 0.015, cy + m * 0.016, bx0 + m * 0.015 + (x1 - bx0) * rng.uniform(0.35, 0.6), cy + m * 0.026], fill=(210, 214, 222))
            _rr(d, [bx0 + m * 0.015, cy + m * 0.036, bx0 + m * 0.07, cy + m * 0.05], m * 0.007, fill=mix(col, (255, 255, 255), 0.7))
    return img


def _phone(w, h, p, rng):
    img = _mesh(w, h, [mix(p[0], (255, 255, 255), 0.0), p[1], p[2], mix(p[1], p[2], 0.5)], rng).convert("RGBA")
    m = min(w, h)
    ph = m * 0.86
    pw = ph * 0.49
    cx, cy = w / 2 + rng.uniform(-0.05, 0.05) * w, h / 2 + m * 0.04
    x0, y0, x1, y1 = cx - pw / 2, cy - ph / 2, cx + pw / 2, cy + ph / 2
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0 + m * 0.02, y0 + m * 0.04, x1 + m * 0.02, y1 + m * 0.04], radius=pw * 0.16, fill=(0, 0, 0, 120))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(m * 0.04)))
    d = ImageDraw.Draw(img)
    _rr(d, [x0, y0, x1, y1], pw * 0.16, fill=(18, 18, 22))
    sx0, sy0, sx1, sy1 = x0 + pw * 0.04, y0 + pw * 0.04, x1 - pw * 0.04, y1 - pw * 0.04
    _rr(d, [sx0, sy0, sx1, sy1], pw * 0.13, fill=(250, 250, 252))
    _rr(d, [cx - pw * 0.15, sy0 + pw * 0.03, cx + pw * 0.15, sy0 + pw * 0.09], pw * 0.03, fill=(18, 18, 22))
    sw = sx1 - sx0
    ink, sub = (17, 20, 28), (128, 134, 148)
    d.text((sx0 + sw * 0.08, sy0 + sw * 0.2), "Good morning", font=_font(int(sw * 0.05)), fill=sub)
    d.text((sx0 + sw * 0.08, sy0 + sw * 0.27), "$12,480.50", font=_font(int(sw * 0.1), True), fill=ink)
    # card
    _rr(d, [sx0 + sw * 0.08, sy0 + sw * 0.45, sx1 - sw * 0.08, sy0 + sw * 0.95], sw * 0.06, fill=p[1])
    d.text((sx0 + sw * 0.14, sy0 + sw * 0.52), "Savings goal", font=_font(int(sw * 0.045)), fill=(255, 255, 255) if lum(p[1]) < 0.6 else ink)
    pts = [(sx0 + sw * (0.14 + i * 0.07), sy0 + sw * (0.86 - 0.22 * (i / 10) - 0.05 * math.sin(i))) for i in range(11)]
    d.line(pts, fill=(255, 255, 255) if lum(p[1]) < 0.6 else ink, width=max(2, int(sw * 0.012)), joint="curve")
    # list
    for i, (lab, amt) in enumerate([("Groceries", "-$64.20"), ("Salary", "+$4,200"), ("Coffee", "-$4.50"), ("Gym", "-$29.00")]):
        yy = sy0 + sw * (1.08 + i * 0.2)
        d.ellipse([sx0 + sw * 0.08, yy, sx0 + sw * 0.2, yy + sw * 0.12], fill=mix(p[2 if i % 2 else 1], (255, 255, 255), 0.7))
        d.text((sx0 + sw * 0.25, yy + sw * 0.02), lab, font=_font(int(sw * 0.05), True), fill=ink)
        d.text((sx1 - sw * 0.3, yy + sw * 0.02), amt, font=_font(int(sw * 0.048)), fill=p[2] if amt.startswith("+") else sub)
    return img.convert("RGB")


def _booking(w, h, p, rng):
    img = _mesh(w, h, [mix(p[1], (255, 255, 255), 0.85), mix(p[1], (255, 255, 255), 0.55), mix(p[2], (255, 255, 255), 0.6), (255, 255, 255)], rng).convert("RGBA")
    m = min(w, h)
    cw, chh = m * 0.95, m * 0.68
    x0, y0 = (w - cw) / 2, (h - chh) / 2
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + m * 0.03, x0 + cw, y0 + chh + m * 0.03], radius=m * 0.04, fill=(20, 40, 70, 60))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(m * 0.035)))
    d = ImageDraw.Draw(img)
    _rr(d, [x0, y0, x0 + cw, y0 + chh], m * 0.04, fill=(255, 255, 255))
    ink, sub = (15, 30, 50), (120, 135, 150)
    d.text((x0 + m * 0.05, y0 + m * 0.045), "Book an appointment", font=_font(int(m * 0.045), True), fill=ink)
    d.text((x0 + m * 0.05, y0 + m * 0.105), "Choose a day and time that suits you", font=_font(int(m * 0.028)), fill=sub)
    days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    dw = (cw - m * 0.1 - m * 0.06) / 5
    for i, dd in enumerate(days):
        bx = x0 + m * 0.05 + i * (dw + m * 0.015)
        on = i == 2
        _rr(d, [bx, y0 + m * 0.17, bx + dw, y0 + m * 0.29], m * 0.02, fill=p[1] if on else (244, 247, 251))
        tc = (255, 255, 255) if on and lum(p[1]) < 0.6 else ink
        d.text((bx + dw * 0.28, y0 + m * 0.185), dd, font=_font(int(m * 0.026)), fill=tc)
        d.text((bx + dw * 0.3, y0 + m * 0.225), str(12 + i), font=_font(int(m * 0.038), True), fill=tc)
    for i, t in enumerate(["9:00", "10:30", "11:15", "14:00", "15:30", "17:00"]):
        bx = x0 + m * 0.05 + (i % 3) * ((cw - m * 0.1) / 3)
        by = y0 + m * 0.33 + (i // 3) * m * 0.085
        on = i == 4
        _rr(d, [bx, by, bx + (cw - m * 0.1) / 3 - m * 0.02, by + m * 0.065], m * 0.03,
            fill=mix(p[1], (255, 255, 255), 0.85) if on else None, outline=p[1] if on else (225, 230, 238), width=2)
        d.text((bx + m * 0.06, by + m * 0.014), t, font=_font(int(m * 0.03), on), fill=ink)
    _rr(d, [x0 + m * 0.05, y0 + chh - m * 0.11, x0 + cw - m * 0.05, y0 + chh - m * 0.04], m * 0.035, fill=p[1])
    d.text((x0 + cw / 2 - m * 0.1, y0 + chh - m * 0.097), "Confirm booking", font=_font(int(m * 0.03), True),
           fill=(255, 255, 255) if lum(p[1]) < 0.6 else ink)
    return img.convert("RGB")


_FN = {"mesh": _mesh, "orbs": _orbs, "ribbons": _ribbons, "landscape": _landscape, "bauhaus": _bauhaus, "arches": _arches,
       "botanical": _botanical, "confetti": _confetti, "blocks": _blocks, "rings": _rings, "dashboard": _dashboard,
       "phone": _phone, "booking": _booking}


def make(style: str, palette, size=(1600, 1000), seed: int = 1, grain: bool = True) -> Image.Image:
    """One picture. Drawn at 1.5x and scaled down, so edges are clean."""
    fn = _FN.get(style, _mesh)
    w, h = int(size[0]), int(size[1])
    ss = 1.5 if style not in ("mesh", "landscape", "ribbons") else 1.0
    W, H = int(w * ss), int(h * ss)
    img = fn(W, H, _pal(palette), random.Random(f"{style}:{seed}"))
    if (W, H) != (w, h):
        img = img.resize((w, h), Image.LANCZOS)
    if grain and style not in ("dashboard", "phone", "booking"):
        img = _grain(img, 4.5, seed)
    return img.convert("RGB")


@lru_cache(maxsize=48)
def webp(style: str, palette: tuple, w: int, h: int, seed: int = 1, quality: int = 82) -> bytes:
    from io import BytesIO

    buf = BytesIO()
    make(style, list(palette), (w, h), seed).save(buf, "WEBP", quality=quality, method=4)
    return buf.getvalue()


def png(style: str, palette, w: int, h: int, seed: int = 1) -> bytes:
    from io import BytesIO

    buf = BytesIO()
    make(style, palette, (w, h), seed).save(buf, "PNG", optimize=True)
    return buf.getvalue()
