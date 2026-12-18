"""Local text-to-speech (fully offline, uses installed OS voices). Runs in
its own dedicated worker thread since the engines are blocking and not
meant to be driven from multiple threads/event loops at once (Engineering
Spec 6.2, Phase 1 choice — ElevenLabs is a later, explicitly-optional
upgrade, not built here).

Two backends, picked once at import by platform:
  * Windows — pyttsx3 over SAPI5, with the per-utterance COM apartment
    cycling described in _worker() below.
  * macOS — the built-in `/usr/bin/say` command, one subprocess per
    utterance. Deliberately NOT pyttsx3's NSSpeechSynthesizer driver: that
    drags in the whole pyobjc bundle and has the same "goes silent after
    the first runAndWait()" failure class the SAPI5 path had to work
    around, whereas `say` is stable, enumerates voices (`say -v ?`), and
    is interrupted by simply killing the process.
"""

from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
from typing import Literal

from .. import settings as app_settings
from . import natural

_Item = tuple[Literal["speak"], str] | tuple[Literal["set_voice"], str] | tuple[Literal["set_rate"], int]

_queue: "queue.Queue[_Item]" = queue.Queue()
_thread: threading.Thread | None = None
_lock = threading.Lock()

# The engine currently mid-utterance (None whenever nothing is being
# spoken). Tracked so interrupt() can reach in from another thread and
# stop it — engine.stop() is safe to call from off the worker thread.
_active_engine = None
_active_lock = threading.Lock()
# Stops the natural voice mid-sentence (see interrupt()).
_natural_stop = threading.Event()

_SENTENCE_END = re.compile(r"[.!?\n]")

_IS_MAC = sys.platform == "darwin"

# macOS only: the `say` subprocess currently speaking (None when idle), so
# interrupt() can kill it from another thread. Mirrors _active_engine.
_active_proc: subprocess.Popen | None = None

# One `say -v ?` line: "<name, may contain spaces/parens>  <locale>  # <sample>"
# — the name is only delimited by the locale token that follows it, since
# long names collapse the column padding to a single space.
_SAY_VOICE_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<lang>[a-z]{2,3}_[A-Za-z0-9]{2,})\s+#")


def _parse_say_voices(output: str) -> list[dict]:
    voices = []
    for line in output.splitlines():
        m = _SAY_VOICE_LINE.match(line)
        if not m:
            continue
        name = m.group("name").strip()
        # `say -v ?` gives no gender; "unknown" is what the Settings picker
        # already renders as "no tag" (see app.js voice list rendering).
        voices.append({"id": name, "name": name, "gender": "unknown", "languages": [m.group("lang")]})
    return voices


_default_voice_cache: str | None = None


def _default_mac_voice() -> str:
    """The voice to use when the user hasn't picked one in Settings.

    Never leave `say` to resolve the OS default itself: with no explicit
    system-voice preference set, macOS resolves it non-deterministically —
    measured on a 2026 MacBook Air, eight back-to-back `say` calls came out
    as Alex, Alex, Alex, <other>, <other>, <other>, Alex, <other> — and
    since Oculiz runs one `say` per sentence, a single reply came out in
    two different voices. Resolved once, then pinned for the process.
    """
    global _default_voice_cache
    if _default_voice_cache is None:
        try:
            from backend.companion.platform import proc

            out = proc.call(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
        except Exception:
            out = ""
        voices = _parse_say_voices(out)
        names = [v["name"] for v in voices]
        en_us = [v["name"] for v in voices if v["languages"] == ["en_US"]]
        _default_voice_cache = next(
            (n for n in ("Samantha", "Alex") if n in names),
            (en_us or names or [""])[0],
        )
    return _default_voice_cache


def _say_command(voice_id: str, rate: int) -> list[str]:
    return ["say", "-r", str(rate), "-v", voice_id or _default_mac_voice()]


def _worker_mac() -> None:
    global _active_proc
    voice_id = app_settings.load()["voice_id"]
    rate = app_settings.load()["voice_rate"]

    while True:
        kind, value = _queue.get()
        if kind == "set_voice":
            voice_id = value
            _queue.task_done()
            continue
        if kind == "set_rate":
            rate = value
            _queue.task_done()
            continue
        try:
            # Text goes in over stdin rather than argv so a sentence that
            # happens to start with "-" can't be mistaken for an option.
            from backend.companion.platform import proc as _proc

            proc = _proc.spawn(
                _say_command(voice_id, rate),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with _active_lock:
                _active_proc = proc
            proc.communicate(input=value.encode("utf-8"))
        except Exception as e:
            print(f"[tts] failed to speak: {e!r}", file=sys.stderr)
        finally:
            with _active_lock:
                _active_proc = None
            # Same contract as the Windows worker: wait_until_done() joins
            # this queue, so every item must be marked done exactly once.
            _queue.task_done()


def _apply_voice(engine, voice_id: str) -> None:
    if not voice_id:
        return
    try:
        engine.setProperty("voice", voice_id)
    except Exception:
        pass


def _worker() -> None:
    global _active_engine
    try:
        import pythoncom

        have_com = True
    except ImportError:
        have_com = False  # not on Windows / pywin32 unavailable — driver will differ

    import pyttsx3

    # A fresh pyttsx3.init() per utterance, wrapped in its own
    # CoInitialize()/CoUninitialize() pair — not just a fresh Engine object
    # inside one long-lived COM apartment. Measured directly: creating a new
    # Engine per call but keeping the SAME apartment alive for the whole
    # thread still only produces real audio on the first call (~3s for a
    # short sentence); every call after that returns in ~0.1s — runAndWait()
    # silently not speaking, not an exception. Only cycling the apartment
    # itself (CoUninitialize then CoInitialize) around each engine made
    # every call take the same ~3s a genuine utterance actually takes.
    # SAPI5's voice COM object apparently leaves stale state in the
    # apartment itself, not just in the Engine wrapper — so the apartment
    # has to be torn down and rebuilt every time too. This costs some COM
    # setup per sentence, but a voice reply that silently stops working
    # after the first turn is worse than that cost.
    voice_id = app_settings.load()["voice_id"]
    rate = app_settings.load()["voice_rate"]

    while True:
        kind, value = _queue.get()
        if kind == "set_voice":
            voice_id = value
            _queue.task_done()
            continue
        if kind == "set_rate":
            rate = value
            _queue.task_done()
            continue
        try:
            if natural.enabled():
                try:
                    _natural_stop.clear()
                    natural.play(value, _natural_stop)
                    continue
                except Exception as e:  # fall back to the Windows voice below
                    print(f"[tts] natural voice failed: {e!r}", file=sys.stderr)
            if have_com:
                pythoncom.CoInitialize()
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", rate)
                _apply_voice(engine, voice_id)
                with _active_lock:
                    _active_engine = engine
                engine.say(value)
                engine.runAndWait()
                engine.stop()
                # Clear the active-engine reference (so interrupt() has
                # nothing left to reach for) BEFORE deleting our own local
                # name and tearing down the apartment. Must happen BEFORE
                # CoUninitialize(): if any reference to the engine (and the
                # COM interface pointers it holds) is still alive when the
                # apartment tears down, it dangles across the boundary and
                # the bug is back — measured directly, this ordering is the
                # difference between every call speaking and every call
                # after the first going silent.
                with _active_lock:
                    _active_engine = None
                del engine
            finally:
                with _active_lock:
                    _active_engine = None
                if have_com:
                    pythoncom.CoUninitialize()
        except Exception as e:
            print(f"[tts] failed to speak: {e!r}", file=sys.stderr)
        finally:
            # Marks this item done for wait_until_done()'s queue.join() —
            # without this, a conversation loop that starts listening again
            # the instant the LLM finishes streaming would start recording
            # while Oculiz is still audibly speaking the previous answer
            # (TTS runs on this separate queue/thread, decoupled from the
            # HTTP response), so the mic picks up Oculiz's own voice instead
            # of the user's — that's the actual mechanism behind "it kept
            # talking over me and never heard my reply."
            _queue.task_done()


def _ensure_worker() -> None:
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_worker_mac if _IS_MAC else _worker, daemon=True)
            _thread.start()


def speak(text: str) -> None:
    from . import mute

    text = text.strip()
    if not text or mute.muted():  # test-only switch: no sound
        return
    _ensure_worker()
    _queue.put(("speak", text))


def set_voice(voice_id: str) -> None:
    """Switch the voice the running worker speaks with immediately, without
    tearing down and re-initializing the engine (expensive COM setup)."""
    _ensure_worker()
    _queue.put(("set_voice", voice_id))


def set_rate(rate: int) -> None:
    _ensure_worker()
    _queue.put(("set_rate", rate))


def wait_until_done() -> None:
    """Blocks until every queued sentence has actually finished being
    spoken out loud — not just queued. Call this before starting to listen
    for the next utterance in a conversation loop; without it, listening
    starts the instant the LLM finishes streaming text, while Oculiz is
    still speaking the previous answer through the speakers (TTS runs on
    its own worker thread, decoupled from the HTTP response lifecycle) —
    the mic then either picks up Oculiz's own voice or simply never gets a
    clean recording of the user's actual reply."""
    _queue.join()


def list_voices() -> list[dict]:
    """Enumerate installed OS voices (SAPI5 on Windows) for the Settings
    picker. Uses a short-lived engine on whatever thread calls this — safe
    because it's just a property read, not a say()/runAndWait() call, so it
    doesn't hit the per-thread COM apartment issue the worker thread has."""
    if _IS_MAC:
        from backend.companion.platform import proc

        out = proc.call(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
        return _parse_say_voices(out)
    try:
        import pythoncom

        pythoncom.CoInitialize()
    except ImportError:
        pass
    import pyttsx3

    engine = pyttsx3.init()
    voices = []
    for v in engine.getProperty("voices"):
        name = v.name or v.id
        lowered = name.lower()
        gender = "female" if "female" in lowered or "zira" in lowered or "hazel" in lowered else (
            "male" if "male" in lowered or "david" in lowered or "mark" in lowered or "george" in lowered else "unknown"
        )
        voices.append({"id": v.id, "name": name, "gender": gender, "languages": v.languages or []})
    return voices


def stop_pending() -> None:
    """Drop any queued (not-yet-spoken) sentences, e.g. when a new voice
    turn starts. Does not interrupt a sentence already being spoken.
    """
    while True:
        try:
            _queue.get_nowait()
            _queue.task_done()
        except queue.Empty:
            break


def interrupt() -> None:
    """Stops whatever Oculiz is saying right now, and drops anything still
    queued behind it — called the instant the user is heard talking over
    it, so it shuts up immediately instead of finishing the sentence.

    Must be called on a COM-initialized thread (e.g. via
    asyncio.to_thread), never straight from the asyncio event loop thread:
    the active engine's underlying SAPI voice is a COM object living in
    the TTS worker thread's own apartment, and comtypes raises outright
    (rather than marshaling across) when the calling thread was never
    part of any apartment at all — same constraint _worker() has to
    manage for the object it owns.
    """
    stop_pending()
    _natural_stop.set()
    if _IS_MAC:
        with _active_lock:
            proc = _active_proc
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        return
    with _active_lock:
        engine = _active_engine
    if engine is None:
        return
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


class SentenceSpeaker:
    """Feed it streamed text chunks; it speaks each completed sentence as
    soon as it's available, rather than waiting for the full response —
    the same "stream to TTS" technique the spec calls out for cutting
    perceived latency.
    """

    def __init__(self) -> None:
        self._buffer = ""

    def push(self, chunk: str) -> None:
        self._buffer += chunk
        while True:
            match = _SENTENCE_END.search(self._buffer)
            if not match:
                break
            end = match.end()
            sentence, self._buffer = self._buffer[:end], self._buffer[end:]
            speak(sentence)

    def flush(self) -> None:
        if self._buffer.strip():
            speak(self._buffer)
        self._buffer = ""


class SilentSpeaker:
    """A voice turn's answer with voice replies off (Settings → Companion): it streams onto the screen, nothing is said."""

    def push(self, chunk: str) -> None:
        pass

    def flush(self) -> None:
        pass
