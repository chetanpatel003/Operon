"""Text on the screen, read by the computer itself (Windows.Media.Ocr, or Apple's Vision on a Mac).

For things UI Automation or Accessibility doesn't list (spreadsheet cells, words in a page or picture, custom-drawn buttons): the
model says WHAT it means by its label, the computer says WHERE that text is. The picture is the full-size capture
kept in memory on this computer (Shot.full); nothing is uploaded and nothing is stored. Elsewhere, or without
the packages, this finds nothing and callers carry on.
"""

from __future__ import annotations

import concurrent.futures
import math
import re
import sys
import threading

# Words a label adds around the thing's own text: "Click the Export button".
_FILLER = {"click", "press", "tap", "select", "choose", "open", "the", "a", "an", "button", "icon", "link", "tab",
           "menu", "option", "field", "box", "here", "this", "that", "column", "cell", "row", "header", "text"}
_WORD = re.compile(r"[a-z0-9]+")
MAX_WAIT_S = 1.0
SCALE = 2  # recognition at twice the size finds small UI text far more often

_pool: concurrent.futures.ThreadPoolExecutor | None = None
_lock = threading.Lock()


def available() -> bool:
    try:
        if sys.platform == "win32":
            import winrt.windows.media.ocr  # noqa: F401
        elif sys.platform == "darwin":
            import Vision  # noqa: F401
        else:
            return False
    except ImportError:
        return False
    return True


def upright(box, angle_deg: float, width: float, height: float) -> tuple[float, float, float, float]:
    """A box from Windows' de-tilted frame back onto the picture.

    When the engine decides the text is slightly tilted it reports boxes as if the picture had been straightened
    first (OcrResult.text_angle, degrees, about the picture's centre). A screen with little text can be read as
    tilted by a few degrees, which moves a word far from the middle by more than its own height.
    """
    x, y, w, h = box
    if not angle_deg:
        return box
    a = math.radians(angle_deg)
    dx, dy = x + w / 2 - width / 2, y + h / 2 - height / 2
    cx = width / 2 + dx * math.cos(a) - dy * math.sin(a)
    cy = height / 2 + dx * math.sin(a) + dy * math.cos(a)
    return (cx - w / 2, cy - h / 2, w, h)


def read_words(image) -> list[tuple[str, tuple[float, float, float, float], int]]:
    """[(word, (x, y, w, h) in the image's own pixels, line number)] of a PIL image."""
    return _read_mac(image) if sys.platform == "darwin" else _read_windows(image)


def _utf16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2  # an NSRange counts UTF-16 units


def vision_words(observations, width: int, height: int) -> list:
    """Vision's lines as words in picture pixels. Its boxes run 0 to 1 from the bottom left corner."""
    out = []
    for n, observation in enumerate(observations):
        best = observation.topCandidates_(1)
        if not best:
            continue
        text = str(best[0].string())
        for m in re.finditer(r"\S+", text):
            span = (_utf16(text[:m.start()]), _utf16(m.group()))
            box, _error = best[0].boundingBoxForRange_error_(span, None)
            if box is None:
                continue
            r = box.boundingBox()
            out.append((m.group(), (r.origin.x * width, (1 - r.origin.y - r.size.height) * height,
                                    r.size.width * width, r.size.height * height), n))
    return out


def _read_mac(image) -> list:
    import io

    import objc
    import Vision
    from Foundation import NSData

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG", compress_level=1)
    raw = buf.getvalue()
    with objc.autorelease_pool():  # a background thread: Cocoa's objects are freed here
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
            NSData.dataWithBytes_length_(raw, len(raw)), None)
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(False)  # button labels, not prose
        done, _error = handler.performRequests_error_([request], None)
        return vision_words(request.results() or [], image.width, image.height) if done else []


def _read_windows(image) -> list:
    import asyncio

    from PIL import Image
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return []
    scale = SCALE
    longest = max(image.size) * scale
    if longest > OcrEngine.max_image_dimension:
        scale = OcrEngine.max_image_dimension / max(image.size)
    big = image.convert("RGBA").resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    r, g, b, a = big.split()
    writer = DataWriter()
    writer.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes())
    bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, big.width,
                                                    big.height, BitmapAlphaMode.PREMULTIPLIED)

    async def recognise():
        return await engine.recognize_async(bitmap)

    result = asyncio.run(recognise())
    angle = result.text_angle or 0.0
    out = []
    for n, line in enumerate(result.lines):
        for word in line.words:
            r = word.bounding_rect
            x, y, w, h = upright((r.x, r.y, r.width, r.height), angle, big.width, big.height)
            out.append((word.text, (x / scale, y / scale, w / scale, h / scale), n))
    return out


def _words_of(label: str) -> list[str]:
    words = _WORD.findall((label or "").lower())
    kept = [w for w in words if w not in _FILLER]
    return kept or words


def phrases(words, want: list[str]) -> list[tuple[float, float, float, float]]:
    """The boxes of every run of neighbouring words, on one line, that reads exactly `want`."""
    target = "".join(want)
    if len(target) < 2:
        return []
    out = []
    lines: dict[int, list] = {}
    for text, box, n in words:
        norm = "".join(_WORD.findall(text.lower()))
        if norm:
            lines.setdefault(n, []).append((norm, box))
    for line in lines.values():
        for i in range(len(line)):
            joined, boxes = "", []
            for norm, box in line[i:]:
                if boxes and box[0] - (boxes[-1][0] + boxes[-1][2]) > 2.5 * box[3]:
                    break  # a wide gap: another column, not the same label
                joined += norm
                boxes.append(box)
                if len(joined) >= len(target):
                    break
            if joined == target:
                x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
                x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
                out.append((x0, y0, x1 - x0, y1 - y0))
    return out


def pick(boxes: list, near: tuple[float, float] | None) -> tuple | None:
    """One box, or None when it's anyone's guess which was meant (the same rule as control names)."""
    if len(boxes) == 1:
        return boxes[0]
    if not boxes or near is None:
        return None

    def distance(b):
        return ((b[0] + b[2] / 2 - near[0]) ** 2 + (b[1] + b[3] / 2 - near[1]) ** 2) ** 0.5

    a, b = sorted(boxes, key=distance)[:2]
    return a if distance(a) < 0.5 * distance(b) else None


class TextIndex:
    """The text of one screenshot, read once in the background."""

    def __init__(self, image, shot_w: int, shot_h: int) -> None:
        global _pool
        self.sx, self.sy = shot_w / image.width, shot_h / image.height
        with _lock:
            if _pool is None:
                _pool = concurrent.futures.ThreadPoolExecutor(1, "oculiz-ocr")
        self.job = _pool.submit(read_words, image)

    def find(self, label: str, near: tuple[float, float] | None = None) -> tuple[float, float, float, float] | None:
        """Where the label's own text is, in screenshot pixels, or None."""
        want = _words_of(label)
        try:
            words = self.job.result(timeout=MAX_WAIT_S)
        except Exception:  # noqa: BLE001 - slow or unavailable: the mark stays a guess
            return None
        words = [(t, (b[0] * self.sx, b[1] * self.sy, b[2] * self.sx, b[3] * self.sy), n) for t, b, n in words]
        return pick(phrases(words, want), near)


def for_shot(shot) -> TextIndex | None:
    """The shot's text index, started on first use; None where there is nothing to read."""
    if shot is None or getattr(shot, "full", None) is None or not available():
        return None
    if getattr(shot, "text_index", None) is None:
        shot.text_index = TextIndex(shot.full, shot.w, shot.h)
    return shot.text_index
