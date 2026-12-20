"""Local speech-to-text via faster-whisper. Runs entirely on-device — no
audio ever leaves this machine for transcription (Engineering Spec 3.2:
"Do NOT call OpenAI Whisper API — that costs money and adds network
latency"). The model downloads once (~150MB for 'base') on first use and
is cached under the user's profile afterwards.
"""

from __future__ import annotations

import os

import numpy as np

_model = None

# Decoding options tuned for short spoken questions: no timestamps and no carry-over between segments. A beam of 5 in
# place of one greedy pass costs about 0.06 s on a short clip and fewer mishearings (benchmarked 20 Dec 2026).
FAST = {"beam_size": 5, "without_timestamps": True, "condition_on_previous_text": False}


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        threads = max(2, min(4, (os.cpu_count() or 4)))
        _model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=threads)
    return _model


def transcribe(audio: np.ndarray) -> str:
    """audio: float32 mono PCM at 16kHz (see voice/audio.py). Returns the
    transcript text, or "" if nothing recognizable was in it.
    """
    if audio.size == 0:
        return ""
    from .. import priority

    model = _get_model()
    with priority.interactive():
        segments, _info = model.transcribe(audio, language="en", vad_filter=True, **FAST)
        return " ".join(seg.text.strip() for seg in segments).strip()
