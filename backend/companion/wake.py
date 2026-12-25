"""'Hey Oculiz' — a wake word that runs entirely on this PC.

While it's switched on (Settings → Companion), a small loop keeps the
microphone open, finds short bursts of speech with a simple energy detector,
and runs only those bursts through the local Whisper model. Nothing is
recorded to disk and no audio leaves the machine; anything that isn't
"Hey Oculiz" is thrown away immediately.

When it hears the wake phrase it tells the companion overlays, which start a
hands-free turn: either with the question the user already said in the same
breath ("Hey Oculiz, what's this error?") or by listening for one.

The loop pauses itself while Oculiz is listening through the hold-to-talk
recorder or speaking, so it never hears its own voice.
"""

from __future__ import annotations

import asyncio
import collections
import difflib
import queue
import re
import threading
import time

import numpy as np

from .. import settings as app_settings

SAMPLE_RATE = 16000
BLOCK = 480  # 30 ms
PRE_ROLL_BLOCKS = 10  # 300 ms of audio kept from before speech starts
START_BLOCKS = 3  # 90 ms above threshold starts a burst
END_SILENCE_BLOCKS = 22  # ~660 ms of quiet ends it
MAX_BURST_S = 9.0
MIN_BURST_S = 0.35
HEAD_S = 2.6  # how much of a burst is checked for the wake phrase
COOLDOWN_S = 2.5
# Smooth (the user, 18 Dec: "neither the app jitters, nor my PC"): with speech or music nearby (a meeting, a video),
# every pause ran speech recognition on several cores. After BUSY_MISSES checks in a row that weren't "Hey Oculiz"
# within BUSY_WINDOW_S, checks are spaced BUSY_GAP_S apart until one matches or it goes quiet. The hotkey always works.
QUIET_GAP_S = 0.8
BUSY_MISSES = 3
BUSY_WINDOW_S = 30.0
BUSY_GAP_S = 3.0

GREETINGS = {"hey", "hi", "hay", "heh", "he", "ok", "okay", "a", "yo", "hello", "hej", "ay", "eh", "oi"}
NAMES = ("oculiz", "oculus", "oculis", "okulis", "oculise", "occulus", "ocular", "ocoolis", "okcoolis", "oculles", "ocullis", "okulles", "ocules")


def _norm(word: str) -> str:
    return re.sub(r"[^a-z]", "", word.lower())


def match_wake(text: str) -> tuple[bool, str]:
    """Is `text` someone saying "Hey Oculiz"? Returns (matched, the rest of
    what they said after it)."""
    words = [w for w in (text or "").split() if _norm(w)]
    norms = [_norm(w) for w in words]
    # The name may come out as one word ("Oculus") or split ("O cool is").
    for start in range(0, min(4, len(norms))):
        # The span of words that sounds most like the name (longer wins ties).
        best = (0.0, 0)
        for span in (1, 2, 3):
            if start + span > len(norms):
                break
            joined = "".join(norms[start:start + span])
            if len(joined) < 4:
                continue
            score = max(difflib.SequenceMatcher(None, joined, n).ratio() for n in NAMES)
            if score >= best[0]:
                best = (score, span)
        score, span = best
        if score < 0.76:
            continue
        greeted = start > 0 and norms[start - 1] in GREETINGS
        # Without "hey", only a name said on its own counts ("Oculiz, open
        # my mail" yes; "Oculus makes headsets" no).
        called = start == 0 and score >= 0.86 and (start + span == len(words) or words[start + span - 1][-1:] in ",.!?")
        if not (greeted or called):
            continue
        rest = " ".join(words[start + span:]).lstrip(" ,.!?;:-—").strip()
        return True, rest
    return False, ""


class WakeListener:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._bursts: "queue.Queue[np.ndarray | None]" = queue.Queue(maxsize=4)
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._pause_until = 0.0
        self.error: str | None = None
        self.running = False
        self.last_heard = ""
        self.last_wake_at = 0.0
        self.note = ""          # why it isn't listening right now (shown in Settings)
        self.device = ""        # the microphone it listens with
        self._opened_default = ""
        self.checks = 0         # sounds that went through speech recognition
        self.not_speech = 0     # sounds that had no voice in them, so they didn't

    # -- control ----------------------------------------------------------------
    def wanted(self) -> bool:
        s = app_settings.load()
        return (bool(s.get("wake_word_enabled", True)) and bool(s.get("companion_enabled", True))
                and bool(app_settings.load_all().get("onboarding_done")))

    def apply(self) -> None:
        """Start or stop to match the settings."""
        if self.wanted():
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="oculiz-wake")
            self._thread.start()
            threading.Thread(target=self._process, daemon=True, name="oculiz-wake-stt").start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._bursts.put_nowait(None)
        except queue.Full:
            pass

    def pause(self, seconds: float) -> None:
        self._pause_until = max(self._pause_until, time.monotonic() + seconds)

    def status(self) -> dict:
        return {"enabled": self.wanted(), "running": self.running, "error": self.error, "note": self.note,
                "device": self.device, "checks": self.checks, "not_speech": self.not_speech}

    def _paused(self) -> bool:
        if time.monotonic() < self._pause_until:
            return True
        from . import session
        from .recorder import shared

        if shared().active:
            return True
        sp = session.STATE.speaker
        return bool(sp is not None and sp.busy)

    # -- events -------------------------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        self._subscribers.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers = [(lp, s) for lp, s in self._subscribers if s is not q]

    def publish(self, ev: dict) -> None:
        for loop, q in list(self._subscribers):
            try:
                loop.call_soon_threadsafe(q.put_nowait, ev)
            except (RuntimeError, asyncio.QueueFull):
                pass

    # -- capture: find bursts of speech -------------------------------------------
    def _run(self) -> None:
        blocks: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=400)

        def callback(indata, _frames, _time, _status):
            try:
                blocks.put_nowait(indata[:, 0].copy())
            except queue.Full:
                pass

        from ..voice import devices, fake_input, pa

        test_file = fake_input.path()  # test-only: a file instead of the mic
        self._fake = bool(test_file)
        if test_file:
            self._run_file(test_file, blocks, callback)
            return
        import sounddevice as sd

        failures = 0
        while not self._stop.is_set():
            # Never the Bluetooth headset's mic: that switches the earphones to
            # call-quality audio. The built-in mic instead, or not at all.
            dev, why = devices.pick_input("wake")
            if why == "bluetooth-only":
                self.running = False
                self.error = None
                self.device = ""
                self.note = ("Paused while your only microphone is a Bluetooth headset, so your music and videos keep "
                             "their full sound. Hold Ctrl+O to talk, or pick a microphone below.")
                self._opened_default = devices.default_input_name()
                if self._stop.wait(15):
                    break
                devices.refresh()
                continue
            self.note = ""
            self._dev_index = dev
            stream = None
            try:
                stream = pa.open_stream(lambda: sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                                               blocksize=BLOCK, callback=callback, device=dev))
                self.device = (next((m.get("label") or m["name"] for m in devices.inputs() if m["index"] == dev), None)
                               or pa.query(dev)["name"]) if dev is not None else "Windows default microphone"
                self._opened_default = devices.default_input_name()
            except Exception as e:
                pa.close_stream(stream)  # no mic, mic busy, or mic access off in Windows privacy settings
                from .recorder import _mic_error

                failures += 1
                text = str(e).lower()
                if "unavailable" in text or "-9985" in text:
                    self.error = "The microphone is busy or unplugged — Oculiz will keep trying."
                else:
                    self.error = _mic_error(e)
                self.running = False
                # Quick retries first (a mic often frees up within seconds), then calmer ones.
                if self._stop.wait(4 if failures <= 8 else 30):
                    break
                _refresh_devices()
                continue
            failures = 0
            self.error = None
            self.running = True
            self._reopen = False
            try:
                self._detect(blocks)
            finally:
                self.running = False
                pa.close_stream(stream)
            devices.stop_watching(getattr(self, "_dev_index", None))
            if getattr(self, "_reopen", False):
                devices.refresh()  # see the newly connected/disconnected device

    def _run_file(self, file: str, blocks: "queue.Queue[np.ndarray]", callback) -> None:
        """Test-only (voice/fake_input.py): listen to a file, no microphone."""
        from ..voice import fake_input, pa

        stream = pa.open_stream(lambda: fake_input.FileStream(file, callback, BLOCK))
        self.device = "test audio file"
        self.error = None
        self.note = ""
        self.running = True
        try:
            while not self._stop.is_set():
                self._detect(blocks)
        finally:
            self.running = False
            pa.close_stream(stream)

    def _detect(self, blocks: "queue.Queue[np.ndarray]") -> None:
        pre: collections.deque = collections.deque(maxlen=PRE_ROLL_BLOCKS)
        burst: list[np.ndarray] = []
        loud_run = 0
        quiet_run = 0
        floor = 0.004
        max_blocks = int(MAX_BURST_S * SAMPLE_RATE / BLOCK)
        empties = 0
        from ..voice import devices

        checked = time.monotonic()
        while not self._stop.is_set():
            if time.monotonic() - checked > 12 and not getattr(self, "_fake", False):
                checked = time.monotonic()
                # Earphones connected or disconnected: pick the microphone again.
                now_default = devices.default_input_name()
                if now_default and now_default != self._opened_default:
                    self._opened_default = now_default
                    self._reopen = True
                    return
            try:
                chunk = blocks.get(timeout=0.5)
                empties = 0

            except queue.Empty:
                empties += 1
                if empties >= 6:
                    return  # no audio for 3 s: the stream died (device gone/reset) — reopen it
                continue
            if self._paused():
                burst.clear()
                pre.clear()
                loud_run = quiet_run = 0
                continue
            rms = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
            # Relative to this mic's own background level: a laptop mic across
            # the desk (often with noise suppression) is far quieter than a
            # headset at your mouth.
            threshold = max(0.0042, floor * 3.4)
            if not burst:
                floor = 0.985 * floor + 0.015 * min(rms, 0.05)
                pre.append(chunk)
                loud_run = loud_run + 1 if rms > threshold else 0
                if loud_run >= START_BLOCKS:
                    burst = list(pre)
                    quiet_run = 0
                continue
            burst.append(chunk)
            quiet_run = quiet_run + 1 if rms < threshold * 0.75 else 0
            if quiet_run >= END_SILENCE_BLOCKS or len(burst) >= max_blocks:
                audio = np.concatenate(burst)
                burst = []
                pre.clear()
                loud_run = quiet_run = 0
                if audio.size >= SAMPLE_RATE * MIN_BURST_S:
                    try:
                        self._bursts.put_nowait(audio)
                    except queue.Full:
                        pass  # still busy with earlier speech; drop this one

    # -- recognise: is it "Hey Oculiz"? --------------------------------------------
    def _process(self) -> None:
        last_done = 0.0
        misses: collections.deque = collections.deque(maxlen=BUSY_MISSES)
        while not self._stop.is_set():
            audio = self._bursts.get()
            if audio is None:
                break
            if self._paused():
                continue
            # Endless speech nearby (a video on speakers): don't run speech
            # recognition back to back; a real "Hey Oculiz" follows a pause.
            if time.monotonic() - last_done < check_gap(misses, time.monotonic()):
                continue
            if not has_speech(audio[: int(HEAD_S * SAMPLE_RATE)]):
                self.not_speech += 1
                continue
            try:
                self.checks += 1
                heard = self._check(audio)
                last_done = time.monotonic()
                if heard:
                    misses.clear()
                else:
                    misses.append(last_done)
            except Exception as e:  # never let a bad burst kill the listener
                from .session import log

                log(f"wake: error {e!r}")

    def _check(self, audio: np.ndarray) -> bool:
        """True when the burst was "Hey Oculiz"."""
        from ..voice import stt

        model = stt._get_model()
        head = audio[: int(HEAD_S * SAMPLE_RATE)]
        text = _transcribe(model, head)
        if not text:
            return False
        matched, rest = match_wake(text)
        if not matched:
            return False
        if time.monotonic() - self.last_wake_at < COOLDOWN_S:
            return True
        if audio.size > head.size + SAMPLE_RATE * 0.4:
            # They kept talking: the question is in the same breath.
            full = _transcribe(model, audio) or text
            ok, rest_full = match_wake(full)
            if ok:
                rest = rest_full
        if len(rest.split()) < 2:
            rest = ""
        self.last_wake_at = time.monotonic()
        self.last_heard = text
        from .session import _warm_voice

        _warm_voice()
        from . import platform
        from .session import log

        log(f"wake: heard {text!r} -> command {rest!r}")
        x, y = platform.get().cursor()
        self.pause(COOLDOWN_S)
        self.publish({"type": "wake", "command": rest, "x": x, "y": y})
        return True


def has_speech(audio: np.ndarray) -> bool:
    """Is there a voice in this sound at all? A fan, typing, a door or music without singing is loud enough to be picked
    up, and each one cost about 3 s of processor time in speech recognition (18 Dec: measured on an idle PC). The voice
    detector that comes with it answers in 0.02 s, and let through every "Hey Oculiz" that recognition understands
    (85 of 85, tests/wake_clips at three noise levels). Any doubt or error counts as speech."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        return bool(get_speech_timestamps(loudness_fix(audio), VadOptions(threshold=0.4, min_speech_duration_ms=150)))
    except Exception:
        return True


def check_gap(misses, now: float) -> float:
    """Seconds that must pass after a check before the next one: longer while the sound nearby keeps not being
    "Hey Oculiz" (misses: the times of the last checks that weren't, newest last)."""
    if len(misses) >= BUSY_MISSES and now - misses[0] < BUSY_WINDOW_S:
        return BUSY_GAP_S
    return QUIET_GAP_S


def _refresh_devices() -> None:
    """PortAudio reads the list of microphones once, when it starts. A headset
    that (re)connects later (Bluetooth buds, a USB mic) then shows up as
    "Device unavailable" until the list is re-read — so re-read it, but never
    while anything (the recorder, Oculiz's voice) has a stream open."""
    from ..voice import devices

    devices.refresh()


def loudness_fix(audio: np.ndarray) -> np.ndarray:
    """Quiet speech (a far-away or noise-suppressed mic) brought up to a level
    speech recognition handles well."""
    if audio.size == 0:
        return audio
    peak = float(np.max(np.abs(audio)))
    if 0.0005 < peak < 0.35:
        audio = audio * min(25.0, 0.5 / peak)
    return audio.astype(np.float32)


def _transcribe(model, audio: np.ndarray) -> str:
    audio = loudness_fix(audio)
    from . import hearing

    lang = hearing.whisper_language(app_settings.load().get("companion_language"))
    segments, _info = model.transcribe(
        audio, language=lang, beam_size=1, vad_filter=False,
        without_timestamps=True, condition_on_previous_text=False,
    )
    out = []
    for seg in segments:
        # Whisper invents words on noise; trust only confident speech.
        if seg.no_speech_prob > 0.6 or seg.avg_logprob < -1.1:
            continue
        out.append(seg.text.strip())
    return " ".join(out).strip()


LISTENER = WakeListener()
