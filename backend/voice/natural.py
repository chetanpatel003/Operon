"""Oculiz's natural voice: Kokoro (open-source, Apache 2.0), run on this PC.

No key, no cost, works offline. The model ships with the installer
(voice_models/ next to the backend exe; in a dev checkout, voice_models/ at
the repo root). Speech is made phrase by phrase: the first short phrase is
ready in about a second and the rest are made while earlier ones play, so it
never waits for a whole answer.
"""

from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path
from typing import Iterator

from .. import settings as app_settings

MODEL_FILE = "kokoro-v1.0.int8.onnx"
VOICES_FILE = "voices-v1.0.bin"
RATE = 24000

# A short, good-sounding selection (Kokoro has more).
VOICES = {
    "af_heart": "Heart (warm, American)",
    "af_bella": "Bella (bright, American)",
    "af_nicole": "Nicole (soft, American)",
    "am_michael": "Michael (calm, American)",
    "am_fenrir": "Fenrir (deep, American)",
    "bf_emma": "Emma (British)",
    "bm_george": "George (British)",
}
DEFAULT_VOICE = "af_heart"

_kokoro = None
_load_lock = threading.Lock()
_synth_lock = threading.Lock()
_failed = False
# Light (the user, 18 Dec: "use less ram, be a lighter software"): the voice (~170 MB) is no longer loaded at startup.
# It is loaded when the user starts talking (warm_soon: it's ready by the time the answer is), or at the first spoken
# answer, and let go after IDLE_RELEASE_S without speaking.
IDLE_RELEASE_S = 600.0
_last_used = 0.0
_reaper_on = False


def model_dir() -> Path | None:
    candidates = []
    if os.environ.get("OCULIZ_VOICE_DIR"):
        candidates.append(Path(os.environ["OCULIZ_VOICE_DIR"]))
    if getattr(sys, "frozen", False):
        from .. import paths

        candidates.append(paths._frozen_or_source_root() / "voice_models")
    candidates.append(Path(__file__).resolve().parents[2] / "voice_models")
    for d in candidates:
        if (d / MODEL_FILE).is_file() and (d / VOICES_FILE).is_file():
            return d
    return None


def available() -> bool:
    return not _failed and model_dir() is not None


def enabled() -> bool:
    """Use the natural voice (unless switched to the Windows voice in Settings)."""
    pref = (app_settings.load().get("voice_engine") or "natural").lower()
    return pref != "system" and available()


def voice() -> str:
    v = (app_settings.load().get("natural_voice") or DEFAULT_VOICE).strip()
    return v if v in VOICES else DEFAULT_VOICE


def _load():
    global _kokoro, _failed
    if _kokoro is not None:
        return _kokoro
    with _load_lock:
        if _kokoro is not None:
            return _kokoro
        d = model_dir()
        if d is None:
            raise RuntimeError("Natural voice files are missing.")
        try:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            so = ort.SessionOptions()
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(str(d / MODEL_FILE), so, providers=["CPUExecutionProvider"])
            k = Kokoro.from_session(sess, str(d / VOICES_FILE))
            k.create("Hi.", voice=DEFAULT_VOICE, lang="en-us")  # warm up
        except Exception as e:
            _failed = True
            print(f"[natural voice] unavailable: {e!r}", file=sys.stderr)
            raise
        _kokoro = k
        _touch()
        _start_reaper()
        return k


def _touch() -> None:
    global _last_used
    import time

    _last_used = time.monotonic()


def release_if_idle(now: float | None = None) -> bool:
    """Let the voice go when it hasn't spoken for IDLE_RELEASE_S. True if it was let go."""
    global _kokoro
    import time

    now = time.monotonic() if now is None else now
    if _kokoro is None or now - _last_used < IDLE_RELEASE_S:
        return False
    with _load_lock, _synth_lock:
        if _kokoro is None or now - _last_used < IDLE_RELEASE_S:
            return False
        _kokoro = None
    import gc

    gc.collect()
    return True


def _start_reaper() -> None:
    global _reaper_on
    if _reaper_on:
        return
    _reaper_on = True

    def run() -> None:
        import time

        while True:
            time.sleep(60)
            release_if_idle()

    threading.Thread(target=run, name="oculiz-voice-reaper", daemon=True).start()


def warm_soon() -> None:
    """The user started talking: get the voice ready in the background (nothing if it's ready or not this voice)."""
    if _kokoro is not None or not enabled():
        return
    threading.Thread(target=warm, name="oculiz-voice-warm", daemon=True).start()


def warm() -> None:
    """Load the model ahead of the first answer (call from a background thread)."""
    if available():
        try:
            _load()
        except Exception:
            pass


_WORD = re.compile(r"\S+")
_JOINERS = {"and", "but", "so", "who", "which", "that", "because", "while", "known", "with", "where", "when", "then"}


def phrases(text: str, first_max: int = 9, max_words: int = 34) -> list[str]:
    """Split into speakable pieces: whole sentences, so each keeps its
    natural rise and fall (cutting at every comma made the voice sound
    choppy and robotic). Only the very first piece is kept short when the
    opening sentence is long, so the voice starts quickly; very long
    sentences are split at a comma near the middle."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    sentences = [x for x in re.split(r"(?<=[.!?;])\s+", text) if x]
    out: list[str] = []
    for s in sentences:
        n = len(_WORD.findall(s))
        if not out and n > first_max + 4:
            # Long opening sentence: speak up to its first natural break now.
            m = re.search(r"[,—–:]\s+", s)
            if m and 3 <= len(_WORD.findall(s[: m.start()])) <= first_max + 4:
                out.append(s[: m.end()].strip())
                s = s[m.end():].strip()
                n = len(_WORD.findall(s))
            else:
                # No early comma: break before a joining word ("and", "who",
                # "known for"...) a few words in, where a speaker would breathe.
                words = s.split(" ")
                for i in range(5, min(len(words) - 4, first_max + 4)):
                    if words[i].lower() in _JOINERS:
                        out.append(" ".join(words[:i]))
                        s = " ".join(words[i:])
                        n = len(_WORD.findall(s))
                        break
        if n <= max_words:
            if s:
                out.append(s)
            continue
        parts = re.split(r"(?<=[,—–])\s+", s)
        cur = ""
        for part in parts:
            cand = f"{cur} {part}".strip()
            if cur and len(_WORD.findall(cand)) > max_words:
                out.append(cur)
                cur = part
            else:
                cur = cand
        if cur:
            out.append(cur)
    # Fold scraps of one or two words into the piece before.
    merged: list[str] = []
    for piece in out:
        if merged and len(_WORD.findall(piece)) < 3:
            merged[-1] = f"{merged[-1]} {piece}"
        else:
            merged.append(piece)
    return merged


def synth(text: str, voice_id: str | None = None, speed: float | None = None) -> bytes:
    """16-bit mono PCM at 24 kHz for one phrase."""
    import numpy as np

    k = _load()
    _touch()
    v = voice_id or voice()
    sp = speed if speed is not None else float(app_settings.load().get("companion_speech_speed") or 1.0)
    sp = max(0.6, min(sp, 1.6))
    with _synth_lock:
        samples, _sr = k.create(text, voice=v, speed=sp, lang="en-gb" if v.startswith("b") else "en-us")
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def stream_pcm(text: str, stop: threading.Event | None = None) -> Iterator[bytes]:
    for p in phrases(text):
        if stop is not None and stop.is_set():
            return
        yield synth(p)


def play(text: str, stop: threading.Event) -> None:
    """Speak `text` now, blocking until done or `stop` is set. The next phrase
    is made while the current one plays."""
    import queue

    from . import mute

    if mute.muted():  # test-only switch: no sound
        return

    import sounddevice as sd

    q: "queue.Queue[bytes | None]" = queue.Queue()

    def make() -> None:
        try:
            for pcm in stream_pcm(text, stop):
                q.put(pcm)
        except Exception as e:
            print(f"[natural voice] {e!r}", file=sys.stderr)
        finally:
            q.put(None)

    from .. import priority
    from . import pa

    threading.Thread(target=make, daemon=True).start()
    with priority.interactive(), pa.stream(lambda: sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16",
                                                                      latency="high")) as out:
        while not stop.is_set():
            pcm = q.get()
            if pcm is None:
                break
            for i in range(0, len(pcm), 4800):
                if stop.is_set():
                    break
                out.write(pcm[i:i + 4800])
