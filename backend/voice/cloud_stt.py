"""Listening through Deepgram (the user, 22 Dec 2026: "oculiz listens via Deepgram, to increase its accuracy in doing
tasks"). What the user says after the talk key or the wake word goes, as a short WAV clip, to the Oculiz server's
POST /ai/listen, which sends it on to Deepgram; the Deepgram key lives only on the server. Speaking is unchanged
(Kokoro). The wake word itself ("Hey Oculiz") is still heard on this computer, so the always-on mic never leaves it.

Whisper on this computer stays the fallback: signed out, no internet, a slow or failed answer, a language the server
doesn't take, or listening set to local (settings.json "listen_with": "local") all give None here, and
session.heard uses Whisper as before.
Windows and Mac: the same code (httpx, numpy, the account's token from the keychain)."""

from __future__ import annotations

import io
import time
import wave
from dataclasses import dataclass
from typing import Optional, Sequence

RATE = 16000
TIMEOUT_S = 6.0          # longer than this and Whisper answers instead
MIN_S, MAX_S = 0.25, 120.0
MAX_TERMS, MAX_TERM = 40, 48
CLEAR_CONFIDENCE = 0.6   # Deepgram's own confidence for the words; below it the line isn't "clear" (as Whisper's odds)
_COOLDOWN_S = 60.0       # after the server is unreachable, Whisper for this long (no 6 s wait on every turn)
_down_until = 0.0
_aside: dict[str, float] = {}  # language → until when Whisper hears it: the server answered, but couldn't hear this one
# The languages the server's model (nova-3, general) takes, by two-letter code: every one on Deepgram's own page,
# https://developers.deepgram.com/docs/models-languages-overview, read 25 Dec 2026. Any other goes straight to Whisper
# (takes), with no call that would only fail.
LANGUAGES = frozenset(
    "ab af ak am ar as az be bg bn bs ca cs cy da de dv el en es et eu fa fi fr fy gl gu ha he hi hr hu hy id is it ja "
    "ka kk kn ko ks ky lg lt lv mk ml mn mr ms ne nl no nr or pa pl ps pt ro ru rw sd si sk sl sq sr sv sw ta te th tl "
    "tn tr ug uk ur uz ve vi xh yo zh zu".split())


@dataclass
class Heard:
    text: str
    confidence: float
    ms: int

    @property
    def clear(self) -> bool:
        return bool(self.text) and self.confidence >= CLEAR_CONFIDENCE


def wav_bytes(audio) -> bytes:
    """16 kHz mono float audio as a 16-bit WAV file."""
    import numpy as np

    pcm = (np.clip(np.asarray(audio, dtype="float32").reshape(-1), -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def terms(hint_words: Optional[Sequence[str]]) -> list[str]:
    """The names this turn likely uses (hearing.for_turn), as Deepgram key terms: short, one line each, no repeats."""
    out: list[str] = []
    for t in hint_words or ():
        t = " ".join(str(t or "").split())[:MAX_TERM].strip(" .,:;")
        if len(t) >= 2 and t.lower() not in (x.lower() for x in out):
            out.append(t)
        if len(out) >= MAX_TERMS:
            break
    return out


def enabled() -> bool:
    from .. import settings

    try:
        return str(settings.load().get("listen_with", "deepgram")).lower() != "local"
    except Exception:
        return True


def takes(language: Optional[str]) -> bool:
    """The server's model hears this language ("multi": several at once; "en-IN" goes by its language)."""
    lang = (language or "multi").strip().lower()
    return lang == "multi" or lang.replace("_", "-").split("-")[0] in LANGUAGES


def transcribe(audio, hint_words: Optional[Sequence[str]] = None, language: Optional[str] = None) -> Optional[Heard]:
    """The words Deepgram heard, or None (Whisper answers instead). Never raises. Blocking: run it in a thread."""
    global _down_until
    language = language or "multi"
    if audio is None or not enabled() or not takes(language):
        return None
    if time.monotonic() < max(_down_until, _aside.get(language, 0.0)):
        return None
    n = int(getattr(audio, "size", 0) or 0)
    if n < MIN_S * RATE or n > MAX_S * RATE:
        return None
    from .. import oculiz_account

    token = oculiz_account.get_token() or ""
    if not token:
        return None
    import httpx

    params = [("language", language)] + [("keyterm", t) for t in terms(hint_words)]
    t0 = time.perf_counter()
    try:
        r = httpx.post(oculiz_account.server_url() + "/ai/listen", params=params, content=wav_bytes(audio),
                       headers={"authorization": "Bearer " + token, "content-type": "audio/wav"}, timeout=TIMEOUT_S)
    except Exception:
        _down_until = time.monotonic() + _COOLDOWN_S
        return None
    if r.status_code != 200:
        if r.status_code >= 500:  # it answered, so it is there: this may be only the language (today's worker says 503
            _aside[language] = time.monotonic() + _COOLDOWN_S  # for one Deepgram refuses, as for a busy moment)
        return None
    try:
        d = r.json()
        return Heard(" ".join(str(d.get("text") or "").split()), float(d.get("confidence") or 0.0),
                     round((time.perf_counter() - t0) * 1000))
    except Exception:
        return None


def _reset_for_tests() -> None:
    global _down_until
    _down_until = 0.0
    _aside.clear()
