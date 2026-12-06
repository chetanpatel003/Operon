"""One gate for every use of PortAudio.

Restarting the library (sounddevice's _terminate/_initialize, how a headset
that connected later becomes visible) throws away every open stream in the
process. A thread still writing or reading one of them then touches freed
memory and the backend dies inside libportaudio (seen on Windows, 5 December:
speech was playing while the microphone was being opened). So every stream is
opened and closed here, and the library only restarts while none is open.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

lock = threading.RLock()
_open = 0


def _quietly(fn) -> None:
    try:
        fn()
    except Exception:
        pass


def open_stream(make):
    """make() builds the stream; it is returned started."""
    global _open
    with lock:
        stream = make()
        try:
            stream.start()
        except Exception:
            _quietly(stream.close)
            raise
        _open += 1
        return stream


def close_stream(stream, abort: bool = False) -> None:
    global _open
    if stream is None:
        return
    # Stopping can take a moment (buffered sound plays out), so not under the
    # lock; the stream still counts as open, so no restart can happen meanwhile.
    _quietly(stream.abort if abort else stream.stop)
    with lock:
        _quietly(stream.close)
        _open -= 1


@contextmanager
def stream(make):
    s = open_stream(make)
    try:
        yield s
    finally:
        close_stream(s)


@contextmanager
def held():
    """For sounddevice helpers that make their own stream (sd.rec + sd.wait)."""
    global _open
    with lock:
        _open += 1
    try:
        yield
    finally:
        with lock:
            _open -= 1


def query(*args):
    import sounddevice as sd

    with lock:
        return sd.query_devices(*args)


def restart() -> bool:
    """Re-read the device list. False (nothing done) while any stream is open."""
    with lock:
        if _open:
            return False
        try:
            import sounddevice as sd

            sd._terminate()
            sd._initialize()
        except Exception:
            return False
        return True
