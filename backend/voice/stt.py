"""Local speech-to-text via faster-whisper. Runs entirely on-device — no
audio ever leaves this machine for transcription (Engineering Spec 3.2:
"Do NOT call OpenAI Whisper API — that costs money and adds network
latency"). The model downloads once (~150MB for 'base') on first use and
is cached under the user's profile afterwards.
"""

from __future__ import annotations

import numpy as np

_model = None


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel("base", device="cpu", compute_type="int8")
    return _model


def transcribe(audio: np.ndarray) -> str:
    """audio: float32 mono PCM at 16kHz (see voice/audio.py). Returns the
    transcript text, or "" if nothing recognizable was in it.
    """
    if audio.size == 0:
        return ""
    model = _get_model()
    segments, _info = model.transcribe(audio, language="en", vad_filter=True)
    return " ".join(seg.text.strip() for seg in segments).strip()
