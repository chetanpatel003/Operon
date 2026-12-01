"""Video Studio: turn one sentence into a finished video.

    brief -> AI writes a scene-by-scene script (on-screen caption, narration,
    picture) -> each scene gets an AI picture -> Oculiz's natural voice reads
    the narration -> the pictures are animated (slow zoom and pan, crossfades),
    captions are drawn on, and everything is encoded as an MP4 (H.264 + AAC).

Formats: "reel" (9:16, for Reels, Shorts and TikTok), "wide" (16:9, YouTube)
and "square" (1:1). Rendering happens on this PC; only the script and the
pictures come from the AI. A generative video model (motion from text) can
replace the picture step later without changing anything else.
"""

from __future__ import annotations

import asyncio
import base64
import io
import math
import os
import re
import sys
import time
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

FPS = 30
SIZES = {"reel": (720, 1280), "wide": (1280, 720), "square": (1080, 1080)}
FADE_S = 0.45
MIN_SCENE_S = 2.6
SAMPLE_RATE = 24000

_SCRIPT_SYSTEM = (
    "You write short videos. Reply with ONLY a JSON object, no prose: "
    '{"title": "...", "scenes": [{"caption": "...", "narration": "...", "visual": "..."}]}. '
    "caption: the words shown on screen, at most 8 words, punchy. "
    "narration: what the voiceover says during that scene, 1-2 natural spoken sentences (about 3-6 seconds). "
    "visual: a detailed prompt for an AI image of that scene (subject, setting, lighting, camera, style), no text "
    "or letters in the image. Scene 1 hooks the viewer in the first second; the last scene is a clear call to action "
    "or closing line. Write real, specific content for the brief, never placeholders."
)


class VideoBody(BaseModel):
    prompt: str
    format: str = "reel"     # reel | wide | square
    scenes: int = 6
    voice: bool = True
    captions: bool = True
    style: str = ""          # extra look for every picture (from a template), e.g. "cinematic, warm tones"
    caption_style: str = "kinetic"  # kinetic | bold | lower | minimal
    look: str = "photo"      # photo: an AI picture per scene · motion: Oculiz's own animated art (no AI pictures)
    palette: list[str] | None = None  # motion look: the template's colours
    arts: list[str] | None = None     # motion look: the art styles to cycle through


def _font(size: int, bold: bool = True):
    from PIL import ImageFont

    names = (["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"])
    dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts", Path("/System/Library/Fonts"), Path("/Library/Fonts")]
    for d in dirs:
        for n in names:
            p = d / n
            if p.exists():
                return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def _font_black(size: int):
    """The heaviest UI face available, for kinetic headlines."""
    from PIL import ImageFont

    d = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for n in ("seguibl.ttf", "ariblk.ttf", "segoeuib.ttf"):
        if (d / n).exists():
            return ImageFont.truetype(str(d / n), size)
    return _font(size, bold=True)


def _wrap(draw, text: str, font, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if draw.textlength(cand, font=font) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:4]


def _caption_layer(text: str, size: tuple[int, int], style: str):
    """A transparent layer with the scene's caption drawn on it."""
    from PIL import Image, ImageDraw

    W, H = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    if not text.strip():
        return layer
    d = ImageDraw.Draw(layer)
    big = style != "minimal"
    fs = int(min(W, H) * (0.075 if big else 0.05))
    font = _font(fs, bold=True)
    lines = _wrap(d, text.upper() if style == "bold" else text, font, int(W * 0.82))
    lh = int(fs * 1.22)
    block_h = lh * len(lines)
    y0 = int(H * (0.62 if style == "bold" and H > W else 0.74)) - block_h // 2
    if style == "lower":
        y0 = H - block_h - int(H * 0.09)
    for i, line in enumerate(lines):
        tw = d.textlength(line, font=font)
        x = (W - tw) / 2
        y = y0 + i * lh
        if style == "lower":
            pad = int(fs * 0.35)
            d.rounded_rectangle([x - pad, y - pad * 0.4, x + tw + pad, y + lh - pad * 0.2], radius=pad, fill=(0, 0, 0, 165))
            d.text((x, y), line, font=font, fill=(255, 255, 255, 255))
        else:
            # A soft shadow then the text: readable on any picture.
            for dx, dy in ((0, 3), (2, 2), (-2, 2), (0, 5)):
                d.text((x + dx, y + dy), line, font=font, fill=(0, 0, 0, 150))
            d.text((x, y), line, font=font, fill=(255, 255, 255, 255), stroke_width=max(2, fs // 18),
                   stroke_fill=(0, 0, 0, 200))
    return layer


def _fit(img, size: tuple[int, int], over: float = 1.18):
    """The picture cropped to the video's shape, a little larger than the
    frame so it can zoom and pan."""
    from PIL import Image

    W, H = size
    tw, th = int(W * over), int(H * over)
    iw, ih = img.size
    scale = max(tw / iw, th / ih)
    img = img.resize((max(tw, int(iw * scale)), max(th, int(ih * scale))), Image.LANCZOS)
    iw, ih = img.size
    left, top = (iw - tw) // 2, (ih - th) // 2
    return img.crop((left, top, left + tw, top + th)).convert("RGB")


def _scene_frames(big, size, n_frames: int, k: int):
    """Slow zoom and pan over a picture: alternates direction scene to scene."""
    from PIL import Image

    W, H = size
    bw, bh = big.size
    for f in range(n_frames):
        t = f / max(1, n_frames - 1)
        e = t * t * (3 - 2 * t)  # ease in-out
        zoom = 1.0 + 0.10 * (e if k % 2 == 0 else 1 - e)  # 1.0 .. 1.10: in on even scenes, out on odd
        cw, ch = bw / zoom, bh / zoom
        dx = (bw - cw) * (0.5 + (0.35 if k % 3 == 0 else -0.35 if k % 3 == 1 else 0) * (e - 0.5))
        dy = (bh - ch) * (0.5 + (0.25 if k % 2 == 0 else -0.25) * (e - 0.5))
        frame = big.crop((int(dx), int(dy), int(dx + cw), int(dy + ch))).resize((W, H), Image.BILINEAR)
        yield frame


class _Kinetic:
    """Kinetic typography for one scene: words rise in one by one, an accent
    bar grows under them, story-style progress segments run along the top."""

    def __init__(self, text: str, size, accent, k: int, total: int):
        from PIL import Image, ImageDraw, ImageFilter

        W, H = size
        self.size, self.k, self.total, self.accent = size, k, total, tuple(accent)
        fs = int(min(W, H) * (0.112 if H > W else 0.085))
        font = _font_black(fs)
        probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(probe, (text or "").strip(), font, int(W * 0.8))
        lh = int(fs * 1.12)
        block = lh * len(lines)
        y0 = int(H * (0.44 if H > W else 0.46)) - block // 2
        self.words = []  # (sprite, x, y)
        for li, line in enumerate(lines):
            ws = line.split()
            space = probe.textlength(" ", font=font)
            total_w = probe.textlength(line, font=font)
            x = (W - total_w) / 2
            for w in ws:
                tw = int(probe.textlength(w, font=font)) + 8
                spr = Image.new("RGBA", (tw, lh + 12), (0, 0, 0, 0))
                d = ImageDraw.Draw(spr)
                sh = Image.new("RGBA", spr.size, (0, 0, 0, 0))
                ImageDraw.Draw(sh).text((4, 6), w, font=font, fill=(0, 0, 0, 150))
                spr.alpha_composite(sh.filter(ImageFilter.GaussianBlur(fs * 0.08)))
                d.text((4, 2), w, font=font, fill=(255, 255, 255, 255))
                self.words.append((spr, int(x), y0 + li * lh))
                x += probe.textlength(w, font=font) + space
        self.bar_y = y0 + block + int(fs * 0.35)
        self.fs = fs
        # a soft scrim so words read on any art
        scrim = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(scrim).ellipse([W * 0.02, y0 - fs * 1.4, W * 0.98, y0 + block + fs * 1.4], fill=(0, 0, 0, 105))
        self.scrim = scrim.filter(ImageFilter.GaussianBlur(fs * 1.1))

    def frame(self, img, t: float, scene_p: float):
        from PIL import ImageDraw

        W, H = self.size
        img = img.convert("RGBA")
        img.alpha_composite(self.scrim)
        for i, (spr, x, y) in enumerate(self.words):
            a = min(1.0, max(0.0, (t - 0.1 - i * 0.07) / 0.38))
            if a <= 0:
                continue
            e = 1 - (1 - a) ** 3
            s2 = spr if a >= 1 else spr.copy()
            if a < 1:
                s2.putalpha(s2.getchannel("A").point(lambda v, f=e: int(v * f)))
            img.alpha_composite(s2, (x, int(y + (1 - e) * self.fs * 0.55)))
        d = ImageDraw.Draw(img)
        g = min(1.0, max(0.0, (t - 0.25) / 0.5))
        bw = int(W * 0.16 * (1 - (1 - g) ** 3))
        if bw > 2:
            d.rounded_rectangle([W / 2 - bw / 2, self.bar_y, W / 2 + bw / 2, self.bar_y + max(4, self.fs // 9)],
                                radius=self.fs // 18, fill=self.accent + (255,))
        # progress segments
        n, gap, top = self.total, max(4, W // 160), int(H * 0.03)
        seg = (W * 0.9 - gap * (n - 1)) / n
        for j in range(n):
            x0 = W * 0.05 + j * (seg + gap)
            d.rounded_rectangle([x0, top, x0 + seg, top + max(3, H // 360)], radius=2, fill=(255, 255, 255, 80))
            fill = 1.0 if j < self.k else scene_p if j == self.k else 0.0
            if fill > 0:
                d.rounded_rectangle([x0, top, x0 + seg * fill, top + max(3, H // 360)], radius=2, fill=(255, 255, 255, 235))
        return img.convert("RGB")


def _pcm_silence(seconds: float) -> bytes:
    return b"\x00\x00" * int(SAMPLE_RATE * max(0.0, seconds))


def render(scenes: list[dict], images: list[bytes], size: tuple[int, int], *, voice: bool, captions: bool,
           caption_style: str, title: str, progress=None, accent=(31, 227, 161), crf: int = 21) -> bytes:
    """Make the MP4 (bytes)."""
    import av
    import numpy as np
    from PIL import Image

    W, H = size
    # 1. Narration per scene (the scene lasts as long as its voice, plus a breath).
    audio_parts, durations = [], []
    for sc in scenes:
        pcm = b""
        if voice and (sc.get("narration") or "").strip():
            try:
                from .voice import natural

                pcm = b"".join(natural.stream_pcm(sc["narration"]))
            except Exception as e:
                print(f"[video] voice failed: {e!r}", file=sys.stderr)
                pcm = b""
        secs = len(pcm) / 2 / SAMPLE_RATE
        dur = max(MIN_SCENE_S, secs + 0.55)
        audio_parts.append(pcm + _pcm_silence(dur - secs))
        durations.append(dur)

    # 2. Pictures, ready to move.
    bigs = []
    for raw in images:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        bigs.append(_fit(img, size))
    kinetic = caption_style == "kinetic"
    layers = [(_Kinetic(sc.get("caption") or "", size, accent, k, len(scenes)) if kinetic else
               _caption_layer(sc.get("caption") or "", size, caption_style)) if captions else None
              for k, sc in enumerate(scenes)]

    # 3. Encode.
    out = io.BytesIO()
    container = av.open(out, mode="w", format="mp4")
    vstream = container.add_stream("libx264", rate=FPS)
    vstream.width, vstream.height = W, H
    vstream.pix_fmt = "yuv420p"
    vstream.options = {"crf": str(crf), "preset": "veryfast", "movflags": "+faststart"}
    astream = container.add_stream("aac", rate=SAMPLE_RATE)
    astream.layout = "mono"

    fade_n = int(FADE_S * FPS)
    prev_tail: list | None = None
    total = sum(durations)
    done_s = 0.0
    for k, (big, dur) in enumerate(zip(bigs, durations)):
        n = int(round(dur * FPS))
        layer = layers[k]
        tail: list = []
        for i, frame in enumerate(_scene_frames(big, size, n, k)):
            if isinstance(layer, _Kinetic):
                frame = layer.frame(frame, i / FPS, i / max(1, n - 1))
            elif layer is not None:
                frame = frame.convert("RGBA")
                # Caption fades in over the first 8 frames.
                if i < 8:
                    a = layer.copy()
                    a.putalpha(a.getchannel("A").point(lambda v, f=(i + 1) / 8: int(v * f)))
                    frame.alpha_composite(a)
                else:
                    frame.alpha_composite(layer)
                frame = frame.convert("RGB")
            if prev_tail and i < len(prev_tail):
                # Dissolve from the previous scene's last moment into this one.
                frame = Image.blend(prev_tail[i], frame, (i + 1) / (len(prev_tail) + 1))
            if i >= n - fade_n:
                tail.append(frame)
            vf = av.VideoFrame.from_image(frame)
            for pkt in vstream.encode(vf):
                container.mux(pkt)
        prev_tail = tail
        done_s += dur
        if progress:
            progress(done_s / total)
    for pkt in vstream.encode():
        container.mux(pkt)

    # Audio track.
    pcm = b"".join(audio_parts)
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    chunk = 1024
    pts = 0
    for s in range(0, len(samples), chunk):
        block = samples[s:s + chunk]
        af = av.AudioFrame.from_ndarray(block.reshape(1, -1), format="flt", layout="mono")
        af.sample_rate = SAMPLE_RATE
        af.pts = pts
        pts += len(block)
        for pkt in astream.encode(af):
            container.mux(pkt)
    for pkt in astream.encode():
        container.mux(pkt)
    container.close()
    return out.getvalue()


async def make_video(body: VideoBody) -> dict:
    """The whole pipeline: script, pictures, voice, MP4 in the Library."""
    import httpx

    from . import hub, oculiz_account

    prompt = body.prompt.strip()
    if len(prompt) < 5:
        raise HTTPException(400, "Describe your video: what it's about, who it's for and the mood.")
    if not oculiz_account.signed_in():
        raise HTTPException(401, "Sign in to Oculiz to make videos.")
    fmt = body.format if body.format in SIZES else "reel"
    n = max(3, min(body.scenes, 10))
    started = time.perf_counter()

    text, tool, model = await hub._ask_ai(
        f"Make a {n}-scene {'vertical short-form' if fmt == 'reel' else 'video'} script.\nBrief: {prompt}",
        _SCRIPT_SYSTEM, kind="slides", max_tokens=2500)
    try:
        script = hub._json_from(text)
        scenes = [s for s in script.get("scenes") or [] if isinstance(s, dict)][:n]
        if len(scenes) < 2:
            raise ValueError("too few scenes")
    except ValueError:
        raise HTTPException(502, "The AI's script came back garbled. Try again.")

    token = oculiz_account.get_token()
    look = (", " + body.style.strip()) if body.style.strip() else ", cinematic, high detail"
    images: list[bytes] = []
    motion = body.look == "motion"
    accent = (31, 227, 161)
    if motion:
        from . import art

        pal = [c for c in (body.palette or []) if re.fullmatch(r"#?[0-9a-fA-F]{6}", str(c))][:4] or ["#0B1216", "#1FE3A1", "#6E8CFF", "#F2F5F4"]
        arts = [a for a in (body.arts or []) if a in art.STYLES and a not in ("dashboard", "phone", "booking")] or ["mesh", "orbs", "ribbons", "rings"]
        accent = art.rgb(pal[1])
        W, H = SIZES[fmt]

        def draw(i):
            buf = io.BytesIO()
            art.make(arts[i % len(arts)], pal, (int(W * 1.2), int(H * 1.2)), seed=7 + i, grain=False).save(buf, "JPEG", quality=92)
            return buf.getvalue()
        images = await asyncio.to_thread(lambda: [draw(i) for i in range(len(scenes))])
    async with httpx.AsyncClient(timeout=120) as c:
        async def one(sc):
            r = await c.post(f"{oculiz_account.server_url()}/ai/image",
                             json={"prompt": (sc.get("visual") or sc.get("caption") or prompt)[:600] + look},
                             headers={"Authorization": f"Bearer {token}"})
            data = r.json() if r.content else {}
            if r.status_code >= 400:
                raise HTTPException(429 if r.status_code == 429 else 503,
                                    data.get("detail") or f"Couldn't make the pictures ({r.status_code}).")
            return base64.b64decode(data["image"])
        # A few at a time: quick, without hammering the server.
        for i in range(0, len(scenes) if not motion else 0, 3):
            images += await asyncio.gather(*(one(sc) for sc in scenes[i:i + 3]))

    data = await asyncio.to_thread(render, scenes, images, SIZES[fmt], voice=body.voice, captions=body.captions,
                                   caption_style="kinetic" if motion else body.caption_style,
                                   title=script.get("title") or "", accent=accent)
    title = script.get("title") or prompt
    entry = hub.lib_save(f"{hub._slug(title)}.mp4", data, source="generated", origin="video_studio", prompt=prompt)
    hub.log_activity("app", question=prompt, tool=tool, model=model, kind="video", files=[entry],
                     duration_ms=(time.perf_counter() - started) * 1000)
    return {"item": entry, "script": {"title": title, "scenes": scenes}, "tool": tool, "model": model}
