"""Phase 9: the one place the new executors start a program. Argument lists
only, never a shell; the names are terminal/programs.py's.

run()    a short command: its output, or one plain error.
stream() a long one (an install, a scan): each line as it comes, and Stop.
         Stop interrupts the program and whatever it started (SIGINT to its
         process group; CTRL_BREAK on Windows) so it can clean up, then
         terminates it if it won't go.

Tests replace both (tests/p9_fakes.py).
"""

from __future__ import annotations

import os
import queue
import signal
import subprocess
import sys
import threading
import time

from .files import FilesError

GRACE_S = 15.0  # how long an interrupted program may take to clean up


class Stopped(Exception):
    """The user pressed Stop; `lines` is what the program had said by then."""

    def __init__(self, lines: list[str]) -> None:
        super().__init__("stopped")
        self.lines = lines


def _name(argv) -> str:
    return os.path.basename(str(argv[0]).replace("\\", "/"))


def run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout, check=False, text=True, errors="replace")
    except FileNotFoundError as e:
        raise FilesError("missing", f"This computer doesn't have {_name(argv)}.") from e
    except subprocess.TimeoutExpired as e:
        raise FilesError("failed", f"{_name(argv)} took too long, so I stopped it.") from e
    except OSError as e:
        raise FilesError("failed", f"I couldn't run {_name(argv)}.") from e


def start(argv: list[str]) -> subprocess.Popen:
    """A program that keeps running until it ends by itself or the caller ends it (keep awake)."""
    try:
        return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise FilesError("missing", f"This computer doesn't have {_name(argv)}.") from e
    except OSError as e:
        raise FilesError("failed", f"I couldn't run {_name(argv)}.") from e


def _signal(p, sig) -> None:
    if not getattr(p, "pid", 0):  # never signal group 0: that's Oculiz itself
        return
    try:
        if sys.platform == "win32":
            p.send_signal(signal.CTRL_BREAK_EVENT) if sig == signal.SIGINT else p.terminate()
        else:
            os.killpg(p.pid, sig)
    except (OSError, ValueError):
        pass


def _interrupt(p) -> None:
    for sig, wait in ((signal.SIGINT, GRACE_S), (signal.SIGTERM, 5.0), (getattr(signal, "SIGKILL", signal.SIGTERM), 5.0)):
        _signal(p, sig)
        try:
            p.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def stream(argv: list[str], *, timeout: float, cancel: threading.Event | None = None,
           on_line=None) -> subprocess.CompletedProcess:
    flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" \
        else {"start_new_session": True}
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             **flags)
    except FileNotFoundError as e:
        raise FilesError("missing", f"This computer doesn't have {_name(argv)}.") from e
    except OSError as e:
        raise FilesError("failed", f"I couldn't run {_name(argv)}.") from e
    q: queue.Queue = queue.Queue()
    out = getattr(p, "stdout", None)

    def read():
        for line in out or ():
            q.put(line.rstrip("\r\n"))
        q.put(None)

    threading.Thread(target=read, daemon=True).start()
    lines: list[str] = []
    deadline = time.monotonic() + timeout
    while True:
        if cancel is not None and cancel.is_set() and p.poll() is None:
            _interrupt(p)
            raise Stopped(lines)
        if time.monotonic() > deadline:
            _interrupt(p)
            raise FilesError("failed", f"{_name(argv)} took too long, so I stopped it.")
        try:
            line = q.get(timeout=0.1)
        except queue.Empty:
            continue
        if line is None:
            break
        lines.append(line)
        if on_line:
            on_line(line)
    code = p.wait()
    return subprocess.CompletedProcess(argv, code, "\n".join(lines), "")
