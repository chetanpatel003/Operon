"""Live screen-share context engine — the "Gemini Live for the desktop" core.

While a live session is active, Oculiz needs to know what's on the user's
screen when they speak — but a naive "screenshot every frame" approach is
heavy on memory, CPU and (worst of all) tokens once those frames are sent
to a vision model. This module is the intelligent, memory-light middle
layer that makes it practical:

  * A background thread grabs the screen ~once a second, but only ever
    keeps a full frame when the screen has *meaningfully changed* (the user
    scrolled, switched tabs, or moved Excel -> PowerPoint). Change is
    detected with a cheap 256-bit average-hash on a 16x16 thumbnail; the
    full grab is discarded every tick unless it becomes a keyframe, so
    steady-state memory is just a handful of small JPEGs.

  * Keyframes live in a bounded ring buffer (MAX_KEYFRAMES). Each carries
    the foreground window title and a timestamp, so the model can be told
    "2s ago: Excel", "just now: PowerPoint" — which is exactly the context
    a prompt like "combine the numbers in the sheet with the slide" needs.

  * At the moment the user actually asks something, capture_now() grabs a
    fresh full-resolution frame — the single most relevant image. Whether
    any of the older keyframes are *also* sent is decided per query
    (context_for_query): by default just the current frame goes (token
    light), and prior keyframes are added only when the user's own words
    imply they need more than the current screen.

Nothing here is captured or retained unless a live session is explicitly
running (started by the user clicking the screen-share button); stop()
clears the buffer entirely.
"""

from __future__ import annotations

import base64
import io
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass

from PIL import ImageGrab

# How often the background thread samples the screen for change detection.
POLL_INTERVAL_S = 1.1
# Average-hash Hamming distance (out of 256 bits) above which two screens
# count as "meaningfully different" and a new keyframe is captured.
CHANGE_THRESHOLD = 22
# Distinct screens to remember. Small on purpose: memory- and token-light.
MAX_KEYFRAMES = 5
# The "ask moment" frame goes at full detail; older keyframes are stored a
# bit smaller since several of them may be sent together.
ASK_LONG_EDGE = 1568   # Claude's documented ideal max image dimension
KEYFRAME_LONG_EDGE = 1024

# Words in the user's request that imply they care about more than just the
# single screen in front of them right now — earlier state, a second app, a
# comparison. Only then do we spend tokens on multiple keyframes.
_MULTI_CONTEXT_HINT = re.compile(
    r"\b(both|and the|earlier|previous(ly)?|before|a moment ago|compare|combine|merge|"
    r"other (tab|window|app|screen|one)|the (spreadsheet|excel|powerpoint|slide|deck|doc|document|"
    r"browser|page|email|sheet|chart)|switched|again|last (one|time|screen)|two screens|"
    r"across|between them)\b",
    re.I,
)


def _parse_lsappinfo_name(output: str) -> str:
    """`lsappinfo info -only name <ASN>` prints one line shaped like
    '"LSDisplayName"="iTerm2"' — pull out the value; "" on anything else."""
    _, sep, value = output.strip().partition("=")
    if not sep:
        return ""
    return value.strip().strip('"')


def _active_window_title() -> str:
    """Foreground window title (Windows) or frontmost app name (macOS). Just a
    human label for a keyframe ('Excel', 'PowerPoint', a browser tab title) —
    best-effort, never fatal."""
    if sys.platform == "darwin":
        # lsappinfo needs no Accessibility/Automation permission, unlike the
        # osascript route — so no permission dialog on the first live turn.
        try:
            from backend.companion.platform import proc

            asn = proc.call(
                ["lsappinfo", "front"], capture_output=True, text=True, timeout=1
            ).stdout.strip()
            if not asn:
                return ""
            info = proc.call(
                ["lsappinfo", "info", "-only", "name", asn],
                capture_output=True, text=True, timeout=1,
            ).stdout
            return _parse_lsappinfo_name(info)
        except Exception:
            return ""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buff = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buff, length + 1)
        return (buff.value or "").strip()
    except Exception:
        return ""


def _ahash(img) -> int:
    """256-bit average hash of a 16x16 grayscale reduction — cheap enough to
    run every tick, robust to tiny changes (a blinking cursor) but sensitive
    to real ones (a scroll, a new window)."""
    small = img.convert("L").resize((16, 16))
    pixels = list(small.getdata())
    avg = sum(pixels) / len(pixels)
    bits = 0
    for i, p in enumerate(pixels):
        if p >= avg:
            bits |= 1 << i
    return bits


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _encode_jpeg_b64(img, long_edge: int, quality: int) -> str:
    w, h = img.size
    scale = min(1.0, long_edge / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _relative_time(ts: float, now: float) -> str:
    delta = max(0.0, now - ts)
    if delta < 2:
        return "just now"
    if delta < 60:
        return f"{int(delta)}s ago"
    return f"{int(delta / 60)}m ago"


@dataclass
class Keyframe:
    image_b64: str
    label: str
    ts: float
    ahash: int


class LiveSession:
    """One-at-a-time (single desktop user) live screen-share session."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keyframes: deque[Keyframe] = deque(maxlen=MAX_KEYFRAMES)
        self._thread: threading.Thread | None = None
        self._running = False
        self._last_hash: int | None = None

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._keyframes.clear()
            self._last_hash = None
            self._running = True
            self._thread = threading.Thread(target=self._capture_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        # Clearing the buffer on stop is deliberate: nothing about the user's
        # screen is retained once they end sharing.
        with self._lock:
            self._running = False
            self._keyframes.clear()
            self._last_hash = None

    def _capture_loop(self) -> None:
        while self._running:
            start = time.perf_counter()
            try:
                grab = ImageGrab.grab()
                h = _ahash(grab)
                is_new = self._last_hash is None or _hamming(h, self._last_hash) >= CHANGE_THRESHOLD
                if is_new:
                    kf = Keyframe(
                        image_b64=_encode_jpeg_b64(grab, KEYFRAME_LONG_EDGE, 72),
                        label=_active_window_title(),
                        ts=time.time(),
                        ahash=h,
                    )
                    with self._lock:
                        if self._running:
                            self._keyframes.append(kf)
                    self._last_hash = h
            except Exception:
                # A transient grab failure (screen locked, display asleep)
                # shouldn't kill the loop — just skip this tick.
                pass
            elapsed = time.perf_counter() - start
            time.sleep(max(0.0, POLL_INTERVAL_S - elapsed))

    def capture_now(self) -> tuple[str | None, str]:
        """The 'ask moment' frame — a fresh full-resolution screenshot taken
        the instant the user finishes speaking. Returns (image_b64, label)."""
        try:
            grab = ImageGrab.grab()
        except Exception:
            return None, ""
        label = _active_window_title()
        return _encode_jpeg_b64(grab, ASK_LONG_EDGE, 82), label

    def context_for_query(self, transcript: str) -> tuple[list[str], list[str]]:
        """Decide which images this specific request needs.

        Returns (images_b64, labels) ordered oldest -> newest, with the
        current 'ask moment' frame always last. Token-light by default: just
        the current screen, unless the user's words imply they also need
        earlier / other-app context, in which case up to a couple of distinct
        recent keyframes are prepended.
        """
        now = time.time()
        current_b64, current_label = self.capture_now()
        current_hash = None
        try:
            # Recompute a hash of the current frame so we can drop keyframes
            # that are just near-duplicates of what's already on screen.
            if current_b64:
                current_hash = _ahash(ImageGrab.grab())
        except Exception:
            current_hash = None

        images: list[str] = []
        labels: list[str] = []

        if _MULTI_CONTEXT_HINT.search(transcript):
            with self._lock:
                keyframes = list(self._keyframes)
            # Newest distinct-from-current keyframes first, then reverse to
            # chronological. Cap at 2 extra so we never blow up tokens.
            extras: list[Keyframe] = []
            for kf in reversed(keyframes):
                if current_hash is not None and _hamming(kf.ahash, current_hash) < 12:
                    continue  # basically the same as the current screen
                extras.append(kf)
                if len(extras) >= 2:
                    break
            for kf in reversed(extras):
                images.append(kf.image_b64)
                labels.append(f"{_relative_time(kf.ts, now)}: {kf.label or 'screen'}")

        if current_b64:
            images.append(current_b64)
            labels.append(f"now: {current_label or 'screen'}")

        return images, labels


# Module-level singleton — one live session for the one desktop user.
session = LiveSession()
