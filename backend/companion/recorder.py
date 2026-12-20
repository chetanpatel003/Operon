"""Hold-to-talk microphone capture: starts on key-down, stops on key-up.

Unlike voice/audio.py's record_until_silence (which ends on its own after a
pause), this records exactly while the key is held, so the user can pause
mid-thought. It also keeps a live level for the overlay's waveform.
"""

from __future__ import annotations

import threading
import time

import numpy as np

SAMPLE_RATE = 16000
MAX_SECONDS = 120
MIN_SPEECH_SECONDS = 0.25


class HoldRecorder:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frames: list[np.ndarray] = []
        self._stream = None
        self._started_at = 0.0
        self._level = 0.0
        self._peak = 0.0
        self.error: str | None = None

    @property
    def active(self) -> bool:
        return self._stream is not None

    def level(self) -> float:
        """0..1, smoothed: drives the listening waveform. Scaled to the mic's
        own background level, so a quiet laptop mic looks as lively as a headset."""
        floor = getattr(self, "_floor", None) or 0.002  # None until the first sound block (start() resets it)
        return round(min(1.0, max(self._level * 9.0, (self._level / max(floor, 0.0008) - 1.0) * 0.12)), 3)

    def speaking(self) -> bool:
        """Is someone talking right now (well above this mic's background)?"""
        floor = getattr(self, "_floor", None) or 0.002  # None until the first sound block (start() resets it)
        return self._level > max(0.0045, floor * 3.2)

    def start(self) -> bool:
        import sounddevice as sd

        from ..voice import pa

        with self._lock:
            if self._stream is not None:
                return True
            self._frames = []
            self._level = self._peak = 0.0
            self._floor = None
            self.error = None

            def callback(indata, _frames, _time, _status):
                chunk = indata[:, 0].copy()
                with self._lock:
                    if len(self._frames) * len(chunk) < SAMPLE_RATE * MAX_SECONDS:
                        self._frames.append(chunk)
                rms = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
                self._level = 0.6 * self._level + 0.4 * rms
                # Background level: follows quiet moments quickly, loud ones slowly.
                f = getattr(self, "_floor", None)
                self._floor = rms if f is None else (0.9 * f + 0.1 * rms if rms < f else 0.995 * f + 0.005 * rms)
                self._peak = max(self._peak, rms)

            def open_stream():
                from ..voice import devices

                # The built-in mic while Bluetooth earphones are in use, so
                # their audio doesn't drop to call quality.
                # Picked inside the gate: the device number stays valid until opened.
                return pa.open_stream(lambda: sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                                             blocksize=800, callback=callback,
                                                             device=devices.pick_input("talk")[0]))

            try:
                self._stream = open_stream()
            except Exception:
                # A headset that connected after Oculiz started isn't in
                # PortAudio's device list yet: re-read it and try once more.
                # (Skipped while Oculiz is speaking: that stream must survive.)
                try:
                    pa.restart()
                    self._stream = open_stream()
                except Exception as e:
                    self._stream = None
                    self.error = _mic_error(e)
                    return False
            self._started_at = time.monotonic()
            return True

    def stop(self) -> np.ndarray:
        """Stop and return the audio (float32 mono, 16 kHz). Empty if the
        press was too short or nothing above background noise was heard."""
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is not None:
            from ..voice import pa

            # Keep the last ~150 ms — people release the key as they finish the word.
            time.sleep(0.15)
            pa.close_stream(stream)
        with self._lock:
            frames, self._frames = self._frames, []
        if not frames:
            return np.array([], dtype="float32")
        audio = np.concatenate(frames)
        if audio.size < SAMPLE_RATE * MIN_SPEECH_SECONDS or self._peak < 0.006:
            return np.array([], dtype="float32")
        return audio

    def cancel(self) -> None:
        self.stop()


def _mic_error(e: Exception) -> str:
    text = str(e).lower()
    if "invalid device" in text or "no default" in text or "-9996" in text:
        return "No microphone found. Plug one in or pick it in Windows sound settings."
    if "unanticipated host error" in text or "access" in text:
        return "Oculiz can't open your microphone. Check Windows Settings → Privacy & security → Microphone."
    return f"Couldn't start the microphone ({e})."


_shared: HoldRecorder | None = None


def shared() -> HoldRecorder:
    global _shared
    if _shared is None:
        _shared = HoldRecorder()
    return _shared
