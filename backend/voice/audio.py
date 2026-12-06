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
SILENCE_RMS_THRESHOLD = 0.012  # kept for older callers; listening now adapts to the mic
SILENCE_MS_TO_STOP = 900
NO_SPEECH_GIVE_UP_S = 12
MAX_RECORD_SECONDS = 30


def record_until_silence(should_stop: Callable[[], bool] | None = None) -> np.ndarray:
    """Blocking. Records from the user's microphone and stops by itself once
    they have spoken and then gone quiet for a moment.

    Speech is judged against this microphone's own background level (learned
    in the first moments and kept up to date), not a fixed number: a quiet,
    noise-suppressed headset and a loud laptop mic in a noisy room both work.
    Returns float32 mono audio at SAMPLE_RATE, or an empty array if nobody
    spoke within NO_SPEECH_GIVE_UP_S (the caller just listens again).

    `should_stop`, if given, is polled every chunk: when it returns True the
    recording ends immediately.
    """
    chunk_samples = int(SAMPLE_RATE * CHUNK_MS / 1000)
    silence_chunks_needed = int(SILENCE_MS_TO_STOP / CHUNK_MS)
    max_chunks = int(MAX_RECORD_SECONDS * 1000 / CHUNK_MS)
    give_up_chunks = int(NO_SPEECH_GIVE_UP_S * 1000 / CHUNK_MS)

    frames: list[np.ndarray] = []
    speech_started = False
    loud_run = 0
    silence_chunks = 0
    floor: float | None = None

    from . import pa
    from .devices import pick_input

    with pa.stream(lambda: sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32",
                                          device=pick_input("talk")[0])) as stream:
        for i in range(max_chunks):
            if should_stop is not None and should_stop():
                break
            chunk, _ = stream.read(chunk_samples)
            chunk = chunk[:, 0].copy()
            frames.append(chunk)
            rms = float(np.sqrt(np.mean(np.square(chunk))))
            # Background level: follows quiet moments quickly, loud ones slowly.
            floor = rms if floor is None else (0.85 * floor + 0.15 * rms if rms < floor else 0.995 * floor + 0.005 * rms)
            threshold = max(0.0045, floor * 3.2)
            if rms > threshold:
                loud_run += 1
                silence_chunks = 0
                if loud_run >= 2:  # 200 ms of real sound, not a click or a cough
                    speech_started = True
            else:
                loud_run = 0
                if speech_started:
                    silence_chunks += 1
                    if silence_chunks >= silence_chunks_needed:
                        break
                elif i >= give_up_chunks:
                    break
            if not speech_started and len(frames) > 8:
                frames = frames[-8:]  # keep only a little lead-in before speech

    if not speech_started:
        return np.array([], dtype="float32")
    return np.concatenate(frames)


# Higher than SILENCE_RMS_THRESHOLD, and requires several consecutive loud
# chunks before it counts — without dedicated acoustic echo cancellation,
# Oculiz's own voice can leak back into the mic if the user isn't on
# headphones, and this is the only real defense against that being
# mistaken for the user talking over it. Not a guarantee, just the best
# achievable with plain RMS thresholding and no AEC library.
INTERRUPT_RMS_THRESHOLD = 0.022
INTERRUPT_SUSTAINED_CHUNKS = 3  # ~300ms of continuously loud input


def monitor_for_speech(should_stop: Callable[[], bool]) -> bool:
    """Polls the mic while Oculiz is speaking. Returns True the instant
    sustained, clearly-loud input is heard (treated as the user
    interrupting); False if should_stop() becomes true first (Oculiz
    finished speaking naturally, nothing to interrupt)."""
    chunk_samples = int(SAMPLE_RATE * CHUNK_MS / 1000)
    consecutive = 0
    try:
        from . import pa
        from .devices import pick_input

        with pa.stream(lambda: sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32",
                                              device=pick_input("talk")[0])) as stream:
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
        from . import pa

        devices = pa.query()
        return [d["name"] for d in devices if d.get("max_input_channels", 0) > 0]
    except Exception:
        return []
