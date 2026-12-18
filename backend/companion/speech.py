"""The companion's voice, line by line, with timing the drawing follows.

A turn's spoken lines go into a LineSpeaker. It reports when each line
actually starts and ends playing, which is what paces the drawing: the
marks that belong to a line appear as that line is heard, not when the
text arrived.

Three voices:
  * OpenAI (gpt-4o-mini-tts) when an OpenAI key is connected — natural,
    expressive. Each line streams as raw PCM and starts playing on its first
    chunk; the next line is already being fetched while this one plays.
  * Oculiz's natural voice (Kokoro, on this PC; see voice/natural.py)
    otherwise — free, offline, made phrase by phrase ahead of playback.
  * The old Windows voice (SAPI, via pyttsx3) as the last resort, using the
    same per-utterance COM apartment cycling as the main app's tts.py.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from .. import config, model_config
from .. import settings as app_settings
from ..voice import natural

OPENAI_TTS_URL = "https://api.openai.com/v1/audio/speech"
OPENAI_TTS_MODEL = model_config.get("tts_openai")  # PR E2: backend/model_config.py
OPENAI_VOICES = ("marin", "cedar", "coral", "sage", "verse", "alloy", "ash", "ballad", "echo", "fable", "nova", "onyx", "shimmer")
DEFAULT_OPENAI_VOICE = "marin"
PCM_RATE = 24000
VOICE_STYLE = (
    "Warm, relaxed and clear, like a capable friend sitting next to them helping out. "
    "Natural pace, a little upbeat; never announcer-like."
)

Callback = Callable[[str, str], None]  # (event "start"|"end"|"error", line_id)


def replies_on() -> bool:
    """Oculiz answers out loud (Settings → Companion → Voice replies). Off by default."""
    return bool(app_settings.load().get("companion_voice_replies", False))


def provider() -> str:
    """The voice that speaks this answer, or "off" (voice replies are off: lines show on screen, with no sound)."""
    return voice_provider() if replies_on() else "off"


def voice_provider() -> str:
    """The voice Oculiz would speak with (the Settings choice), whether or not voice replies are on."""
    pref = (app_settings.load().get("companion_voice_provider") or "auto").lower()
    if pref == "system":
        return "system"
    if pref in ("auto", "openai") and config.get_key("openai"):
        return "openai"
    if natural.enabled() or (pref == "natural" and natural.available()):
        return "natural"
    return "system"


def describe() -> dict:
    p = voice_provider()
    s = app_settings.load()
    voice = {"openai": s.get("companion_voice") or DEFAULT_OPENAI_VOICE,
             "natural": natural.voice()}.get(p, s.get("voice_id") or "system")
    return {
        "provider": p,
        "voice": voice,
        "openai_voices": list(OPENAI_VOICES),
        "replies": replies_on(),
        "natural_available": natural.available(),
        "natural_voices": [{"id": k, "name": v} for k, v in natural.VOICES.items()],
    }


@dataclass
class _Line:
    line_id: str
    text: str
    chunks: "queue.Queue[bytes | None]" = field(default_factory=queue.Queue)
    failed: bool = False


class LineSpeaker:
    """Speak lines in order; call `on_event(kind, line_id)` as they play."""

    def __init__(self, on_event: Callback) -> None:
        self.on_event = on_event
        self.provider = provider()
        self._lines: "queue.Queue[_Line | None]" = queue.Queue()
        self._stopped = threading.Event()
        self._finished = threading.Event()
        self._done = threading.Event()
        self._active_engine = None
        self._active_lock = threading.Lock()
        from ..voice import mute

        if mute.muted():  # test-only switch (voice.mute, with the fake brain): lines play silently
            self.provider = "muted"
        # "off": voice replies are off; each line shows at once, with no sound (and no voice is loaded)
        target = {"system": self._run_system, "muted": self._run_muted, "off": self._run_muted}.get(
            self.provider, self._run_streamed)
        self._thread = threading.Thread(target=target, daemon=True, name="oculiz-voice")
        self._thread.start()

    # -- public -------------------------------------------------------------
    def say(self, line_id: str, text: str) -> None:
        if not self._stopped.is_set() and text.strip():
            self._lines.put(_Line(line_id, text.strip()))

    def finish(self) -> None:
        """No more lines are coming."""
        if not self._finished.is_set():
            self._finished.set()
            self._lines.put(None)

    def wait(self, timeout: float | None = None) -> bool:
        return self._done.wait(timeout)

    def stop(self) -> None:
        """Stop talking now and drop everything queued."""
        self._stopped.set()
        self.finish()
        with self._active_lock:
            engine = self._active_engine
        if engine is not None:
            _sapi_stop(engine)

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def busy(self) -> bool:
        """Still talking (or about to)."""
        return not self._done.is_set() and not self._stopped.is_set()

    def _emit(self, kind: str, line_id: str) -> None:
        try:
            self.on_event(kind, line_id)
        except Exception:
            pass

    # -- OpenAI ----------------------------------------------------------------
    def _fetch(self, line: _Line, api_key: str, voice: str) -> None:
        import httpx

        body = {
            "model": OPENAI_TTS_MODEL, "voice": voice, "input": line.text,
            "instructions": VOICE_STYLE, "response_format": "pcm",
        }
        speed = float(app_settings.load().get("companion_speech_speed") or 1.0)
        if speed != 1.0:
            body["speed"] = max(0.5, min(speed, 2.0))
        try:
            with httpx.stream("POST", OPENAI_TTS_URL, json=body, timeout=30.0,
                              headers={"Authorization": f"Bearer {api_key}"}) as r:
                if r.status_code != 200:
                    r.read()
                    raise RuntimeError(f"OpenAI voice HTTP {r.status_code}: {r.text[:200]}")
                pending = b""
                for chunk in r.iter_bytes():
                    if self._stopped.is_set():
                        break
                    pending += chunk
                    # Whole 16-bit samples only.
                    cut = len(pending) - (len(pending) % 2)
                    if cut:
                        line.chunks.put(pending[:cut])
                        pending = pending[cut:]
        except Exception as e:
            line.failed = True
            print(f"[companion voice] {e!r}", file=sys.stderr)
        finally:
            line.chunks.put(None)

    # -- Natural voice (Kokoro, on this PC) --------------------------------------
    def _fetch_natural(self, line: _Line) -> None:
        try:
            for pcm in natural.stream_pcm(line.text, self._stopped):
                line.chunks.put(pcm)
        except Exception as e:
            line.failed = True
            print(f"[companion voice] natural voice: {e!r}", file=sys.stderr)
        finally:
            line.chunks.put(None)

    def _run_streamed(self) -> None:
        import sounddevice as sd

        from ..voice import pa

        if self.provider == "natural":
            fetch = self._fetch_natural
        else:
            api_key = config.get_key("openai") or ""
            voice = (app_settings.load().get("companion_voice") or DEFAULT_OPENAI_VOICE).lower()
            if voice not in OPENAI_VOICES:
                voice = DEFAULT_OPENAI_VOICE

            def fetch(ln: _Line) -> None:
                self._fetch(ln, api_key, voice)
        fetchers: list[threading.Thread] = []
        ready: "queue.Queue[_Line | None]" = queue.Queue()

        def prefetch() -> None:
            # Starts each line's download as soon as its text arrives, at most
            # two ahead of playback, so line N+1 is ready when N ends.
            in_flight = threading.Semaphore(2)
            while True:
                line = self._lines.get()
                if line is None or self._stopped.is_set():
                    ready.put(None)
                    return
                in_flight.acquire()

                def job(ln=line):
                    try:
                        fetch(ln)
                    finally:
                        in_flight.release()

                t = threading.Thread(target=job, daemon=True)
                fetchers.append(t)
                t.start()
                ready.put(line)

        threading.Thread(target=prefetch, daemon=True).start()
        stream = None
        from .. import priority

        boost = priority.interactive()
        boost.__enter__()
        try:
            # A slightly bigger output buffer: no clicks or gaps when the PC is busy.
            stream = pa.open_stream(
                lambda: sd.RawOutputStream(samplerate=PCM_RATE, channels=1, dtype="int16", latency="high"))
            while True:
                line = ready.get()
                if line is None or self._stopped.is_set():
                    break
                started = False
                while not self._stopped.is_set():
                    try:
                        data = line.chunks.get(timeout=15)
                    except queue.Empty:
                        break
                    if data is None:
                        break
                    if not started:
                        started = True
                        self._emit("start", line.line_id)
                    # Write in small slices so stop() takes effect quickly.
                    for i in range(0, len(data), 4800):
                        if self._stopped.is_set():
                            break
                        stream.write(data[i:i + 4800])
                if line.failed and not started:
                    # This line's audio never came: fall back to the system voice
                    # for it so the answer isn't silently skipped.
                    self._emit("start", line.line_id)
                    self._speak_sapi(line.text)
                if started or line.failed:
                    self._emit("end", line.line_id)
                    # A natural breath between sentences: easier to follow
                    # (especially while things are being pointed at).
                    if not self._stopped.wait(0.28):
                        pass
            # Let the device play out what's buffered before declaring done.
            if not self._stopped.is_set():
                time.sleep(0.15)
        except Exception as e:
            print(f"[companion voice] output failed: {e!r}", file=sys.stderr)
            # Couldn't open the audio device: drain with the system voice.
            self._drain_with_sapi(ready)
        finally:
            pa.close_stream(stream, abort=self._stopped.is_set())
            boost.__exit__(None, None, None)
            self._done.set()

    def _drain_with_sapi(self, ready: "queue.Queue[_Line | None]") -> None:
        while not self._stopped.is_set():
            line = ready.get()
            if line is None:
                return
            self._emit("start", line.line_id)
            self._speak_sapi(line.text)
            self._emit("end", line.line_id)

    # -- Windows voice ----------------------------------------------------------
    def _run_muted(self) -> None:
        """Each line starts and ends at once, with no sound (voice.mute)."""
        try:
            while True:
                line = self._lines.get()
                if line is None or self._stopped.is_set():
                    break
                self._emit("start", line.line_id)
                self._emit("end", line.line_id)
        finally:
            self._done.set()

    def _run_system(self) -> None:
        try:
            while True:
                line = self._lines.get()
                if line is None or self._stopped.is_set():
                    break
                self._emit("start", line.line_id)
                self._speak_sapi(line.text)
                self._emit("end", line.line_id)
                self._stopped.wait(0.25)
        finally:
            self._done.set()

    def _speak_sapi(self, text: str) -> None:
        if self._stopped.is_set():
            return
        if sys.platform == "darwin":
            from .platform import proc

            proc.call(["say", text], check=False)
            return
        try:
            import pythoncom
        except ImportError:
            pythoncom = None
        import pyttsx3

        settings = app_settings.load()
        if pythoncom:
            pythoncom.CoInitialize()
        try:
            engine = pyttsx3.init()
            engine.setProperty("rate", int(settings.get("voice_rate") or 185))
            if settings.get("voice_id"):
                try:
                    engine.setProperty("voice", settings["voice_id"])
                except Exception:
                    pass
            with self._active_lock:
                self._active_engine = engine
            if not self._stopped.is_set():
                engine.say(text)
                engine.runAndWait()
            engine.stop()
            with self._active_lock:
                self._active_engine = None
            del engine
        except Exception as e:
            print(f"[companion voice] system voice failed: {e!r}", file=sys.stderr)
        finally:
            with self._active_lock:
                self._active_engine = None
            if pythoncom:
                pythoncom.CoUninitialize()


def _sapi_stop(engine) -> None:
    try:
        import pythoncom

        pythoncom.CoInitialize()
        have_com = True
    except ImportError:
        have_com = False
    try:
        engine.stop()
    except Exception:
        pass
    finally:
        if have_com:
            pythoncom.CoUninitialize()
