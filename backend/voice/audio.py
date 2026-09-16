"""Push-to-talk microphone capture with silence-based auto-stop.

No wake-word, no continuous background listening — recording only starts
when the user explicitly triggers it (global hotkey or the mic button),
matching the Engineering Spec's Decision 03 (push-to-talk by default) and
the PRD's privacy stance (11.4: always-listening must be opt-in and
visibly indicated — not built here at all yet).

This uses simple RMS energy thresholding rather than Silero VAD to avoid
pulling in torch/onnxruntime as a dependency for a first working version.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_MS = 100
SILENCE_RMS_THRESHOLD = 0.012
SILENCE_MS_TO_STOP = 1100
MAX_RECORD_SECONDS = 25


def record_until_silence(should_stop: Callable[[], bool] | None = None) -> np.ndarray:
    """Blocking. Starts recording immediately, and stops automatically
    once speech has been heard and then trails off into silence (or after
    MAX_RECORD_SECONDS as a hard cap so a stuck mic can't hang forever).
    Returns float32 mono audio at SAMPLE_RATE. Returns an empty array if
    no speech was detected at all (e.g. the user never spoke, or there's
    no working input device).

    `should_stop`, if given, is polled every chunk (~every CHUNK_MS): when
    it returns True the recording ends immediately. Used by the live
    screen-share loop so "Stop sharing" (or a page reload) ends an
    in-progress listen right away instead of waiting out the silence timer.
    """
    chunk_samples = int(SAMPLE_RATE * CHUNK_MS / 1000)
    silence_chunks_needed = int(SILENCE_MS_TO_STOP / CHUNK_MS)
    max_chunks = int(MAX_RECORD_SECONDS * 1000 / CHUNK_MS)

    frames: list[np.ndarray] = []
    speech_started = False
    silence_chunks = 0

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
        for _ in range(max_chunks):
            if should_stop is not None and should_stop():
                break
            chunk, _ = stream.read(chunk_samples)
            chunk = chunk[:, 0].copy()
            frames.append(chunk)

            rms = float(np.sqrt(np.mean(np.square(chunk))))
            if rms > SILENCE_RMS_THRESHOLD:
                speech_started = True
                silence_chunks = 0
            elif speech_started:
                silence_chunks += 1
                if silence_chunks >= silence_chunks_needed:
                    break

    if not speech_started:
        return np.array([], dtype="float32")
    return np.concatenate(frames)


# Higher than SILENCE_RMS_THRESHOLD, and requires several consecutive loud
# chunks before it counts — without dedicated acoustic echo cancellation,
# Operon's own voice can leak back into the mic if the user isn't on
# headphones, and this is the only real defense against that being
# mistaken for the user talking over it. Not a guarantee, just the best
# achievable with plain RMS thresholding and no AEC library.
INTERRUPT_RMS_THRESHOLD = 0.022
INTERRUPT_SUSTAINED_CHUNKS = 3  # ~300ms of continuously loud input


def monitor_for_speech(should_stop: Callable[[], bool]) -> bool:
    """Polls the mic while Operon is speaking. Returns True the instant
    sustained, clearly-loud input is heard (treated as the user
    interrupting); False if should_stop() becomes true first (Operon
    finished speaking naturally, nothing to interrupt)."""
    chunk_samples = int(SAMPLE_RATE * CHUNK_MS / 1000)
    consecutive = 0
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
            while True:
                if should_stop():
                    return False
                chunk, _ = stream.read(chunk_samples)
                chunk = chunk[:, 0]
                rms = float(np.sqrt(np.mean(np.square(chunk))))
                if rms > INTERRUPT_RMS_THRESHOLD:
                    consecutive += 1
                    if consecutive >= INTERRUPT_SUSTAINED_CHUNKS:
                        return True
                else:
                    consecutive = 0
    except Exception:
        return False


def list_input_devices() -> list[str]:
    try:
        devices = sd.query_devices()
        return [d["name"] for d in devices if d.get("max_input_channels", 0) > 0]
    except Exception:
        return []
