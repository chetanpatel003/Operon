"""The one place Oculiz starts a program (phase 9; F113: all of the backend).
Argument lists only, never a shell or a command string; the Files
executors' names are terminal/programs.py's.

run()       a short command: its output, or one plain error.
stream()    a long one (an install, a scan): each line as it comes, and Stop.
            Stop interrupts the program and whatever it started (SIGINT to its
            process group; CTRL_BREAK on Windows) so it can clean up, then
            terminates it if it won't go.
start()     a program that keeps running (keep awake).
call()      subprocess.run for the rest of the backend, as it was (its own
            errors, its own options), with the argument-list check.
spawn()     subprocess.Popen the same way.
startfile() Windows' os.startfile (a file, a URL or a Settings page).
com_object(), com_instance(), com_moniker(), com_running()   COM (F119): making an object can
            start a program, so only Windows' own listed ones are made, and an
            Office window already open is only wrapped.

tests/terminal_guard.py (`direct_starts`) fails the suite on any program start
anywhere else in the backend, naming the file and line. Tests replace run and
stream (tests/p9_fakes.py); conftest records startfile.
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


# -- F113: every other program start in the backend -----------------------------------------------------------
def _argv(argv) -> list:
    """An argument list of strings or paths, never a command string."""
    if isinstance(argv, (str, bytes)) or not isinstance(argv, (list, tuple)) or not argv:
        raise ValueError("a program starts from an argument list, never a command string")
    return [a if isinstance(a, (str, bytes)) else os.fspath(a) for a in argv]


def call(argv, **kw) -> subprocess.CompletedProcess:
    """subprocess.run(argv, **kw), never with a shell. Raises what subprocess.run raises."""
    if kw.pop("shell", False):
        raise ValueError("never a shell")
    return subprocess.run(_argv(argv), **kw)


def spawn(argv, **kw) -> subprocess.Popen:
    """subprocess.Popen(argv, **kw), never with a shell. Raises what Popen raises."""
    if kw.pop("shell", False):
        raise ValueError("never a shell")
    return subprocess.Popen(_argv(argv), **kw)


# -- F119: COM can start a program too ("Excel.Application" starts Excel), so objects are made only here ------------
COM_OBJECTS = ("Shell.Application", "Microsoft.Update.AutoUpdate", "CUIAutomation")  # Windows' own; no window opens
COM_CLASSES = ("{BCDE0395-E52F-467C-8E3D-C4579291692E}",)                            # MMDeviceEnumerator (volume)


def com_object(what, **kw):
    """comtypes.client.CreateObject for the objects in COM_OBJECTS. Anything else is refused: a program, Office
    included, is started with spawn(), where the guard and the tests see it."""
    name = what if isinstance(what, str) else getattr(what, "__name__", "")
    if name not in COM_OBJECTS:
        raise ValueError(f"not a COM object Oculiz may make: {name or what!r}")
    import comtypes.client

    return comtypes.client.CreateObject(what, **kw)


# Item 1 (18 Dec 2026): a hidden Office instance of Oculiz's own, for work only the app can do on a file Oculiz just
# made (a real PivotTable). DispatchEx: a new process, never the user's open Excel; the caller quits it.
COM_PRIVATE_APPS = ("Excel.Application",)


def com_private_app(progid: str):
    """win32com.client.DispatchEx for the apps in COM_PRIVATE_APPS: a separate, invisible instance."""
    if progid not in COM_PRIVATE_APPS:
        raise ValueError(f"not an app Oculiz may start privately: {progid!r}")
    import win32com.client

    return win32com.client.DispatchEx(progid)


def com_instance(clsid: str, interface, context):
    """comtypes.CoCreateInstance for the classes in COM_CLASSES."""
    if str(clsid).upper() not in COM_CLASSES:
        raise ValueError(f"not a COM class Oculiz may make: {clsid!r}")
    import comtypes

    return comtypes.CoCreateInstance(comtypes.GUID(clsid), interface, context)


COM_MONIKERS = (r"winmgmts:root\cimv2", r"winmgmts:root\wmi")                           # WMI, read for devices and brightness


def com_moniker(name: str, **kw):
    """comtypes.client.CoGetObject for the names in COM_MONIKERS (a moniker can start a program too)."""
    if name not in COM_MONIKERS:
        raise ValueError(f"not a COM name Oculiz may open: {name!r}")
    import comtypes.client

    return comtypes.client.CoGetObject(name, **kw)


def wmi_value(item, name: str):
    """One property of a WMI result. Late binding can't see item.Name on a WMI object (F200); Properties_ can."""
    return item.Properties_(name).Value


def com_running(disp):
    """A late-bound wrapper round an object that is already running (from the Running Object Table). A name is
    refused: Dispatch("Word.Application") would start Word."""
    if isinstance(disp, (str, bytes)):
        raise ValueError("an object that is already running, never a name to start")
    import win32com.client.dynamic

    return win32com.client.dynamic.Dispatch(disp)


def startfile(target, operation: str | None = None) -> None:
    """Windows: open a file, folder, URL or Settings page with its own app (os.startfile)."""
    fn = getattr(os, "startfile")
    if operation:
        fn(os.fspath(target), operation)
    else:
        fn(os.fspath(target))
