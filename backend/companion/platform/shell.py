"""The Rust shell's socket, from the backend side (T2).

The shell listens on a Unix socket (macOS: `shell.sock` in the app data
folder, user-only) or a named pipe (Windows: `\\\\.\\pipe\\oculiz-shell-<user>`,
ACL: the current user). The packaged app passes the address in
OCULIZ_SHELL_SOCKET; from source it is derived the same way the shell does.

Protocol (src-tauri/src/shell_socket.rs): one JSON object per line; the first
line is `{"token": ...}` and anything with a wrong token is refused. Then
`click`, `ping` and `watch` requests.

input() is the synthetic-input path: the shell clicks (tagged
OCULIZ_INJECTED). If the socket isn't there, nothing was sent and NoShell is
raised, so the caller can fall back to the overlay (act.py). A click that
reached the shell is never retried.

Watch events carry no typed characters: only "key pressed" with its
modifiers, click positions and focus changes. clean_event() keeps exactly
those fields, whatever the shell sends, so nothing typed can reach the
trace.
"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from .base import NoShell

CONNECT_TIMEOUT_S = 1.0
REPLY_TIMEOUT_S = 5.0
MODS = ("ctrl", "shift", "alt", "cmd")
EVENTS = ("key_pressed", "click", "focus_changed")


def endpoint() -> str:
    env = os.environ.get("OCULIZ_SHELL_SOCKET", "").strip()
    if env:
        return env
    if sys.platform == "win32":
        user = re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get("USERNAME", "")) or "user"
        return rf"\\.\pipe\oculiz-shell-{user}"
    from ... import security

    return str(security.app_data_dir() / "shell.sock")


def clean_event(ev) -> dict | None:
    """A watch event with only the fields that may leave the shell: never a
    key code, a character or any text."""
    if not isinstance(ev, dict):
        return None
    kind = ev.get("event")
    if kind not in EVENTS:
        return None
    mods = [m for m in MODS if m in (ev.get("mods") or [])] if isinstance(ev.get("mods"), list) else []
    try:
        if kind == "key_pressed":
            return {"kind": "key_pressed", "mods": mods}
        if kind == "click":
            return {"kind": "click", "x": int(ev["x"]), "y": int(ev["y"]), "button": int(ev.get("button") or 0), "mods": mods}
        return {"kind": "focus_changed", "pid": int(ev.get("pid") or 0)}
    except (KeyError, TypeError, ValueError):
        return None


class _Conn:
    """A line-based connection to the shell (Unix socket or named pipe)."""

    def __init__(self, address: str, timeout: float) -> None:
        self._buf = b""
        self._timeout: float | None = timeout
        self._closed = threading.Event()
        self._handle = None
        if address.startswith("\\\\.\\pipe\\"):
            try:
                self._f = open(address, "r+b", buffering=0)
            except OSError as e:
                raise NoShell(str(e)) from e
            self._sock = None
            try:
                import msvcrt

                self._handle = msvcrt.get_osfhandle(self._f.fileno())
            except Exception:
                self._handle = None
        else:
            if not hasattr(socket, "AF_UNIX") or not Path(address).exists():
                raise NoShell("no shell socket")
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            try:
                s.connect(address)
            except OSError as e:
                s.close()
                raise NoShell(str(e)) from e
            self._sock, self._f = s, None

    def settimeout(self, t: float | None) -> None:
        self._timeout = t
        if self._sock is not None:
            self._sock.settimeout(t)

    def send(self, obj: dict) -> None:
        data = (json.dumps(obj) + "\n").encode()
        if self._sock is not None:
            self._sock.sendall(data)
        else:
            self._f.write(data)

    def _pipe_chunk(self) -> bytes:
        """Windows: the bytes waiting in the pipe, without ever blocking. A plain read() on a synchronous pipe
        handle blocks until data comes and ignores any timeout, and closing the handle from another thread then
        waits for that read: the watch's close() froze the backend's event loop until the next input event.
        Polled instead: b"" when closed or broken, TimeoutError past the timeout."""
        import ctypes
        import time

        if self._handle is None:
            return self._f.read(4096)
        avail = ctypes.c_ulong(0)
        peek = ctypes.windll.kernel32.PeekNamedPipe
        end = None if self._timeout is None else time.monotonic() + self._timeout
        while True:
            if self._closed.is_set():
                return b""
            if not peek(ctypes.c_void_p(self._handle), None, 0, None, ctypes.byref(avail), None):
                return b""  # the shell closed its end (or this handle was closed)
            if avail.value:
                return self._f.read(min(int(avail.value), 65536))
            if end is not None and time.monotonic() >= end:
                raise TimeoutError("no reply from the shell in time")
            time.sleep(0.01)

    def recv(self) -> dict | None:
        while b"\n" not in self._buf:
            chunk = self._sock.recv(4096) if self._sock is not None else self._pipe_chunk()
            if not chunk:
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        try:
            return json.loads(line)
        except ValueError:
            return {}

    def close(self) -> None:
        self._closed.set()
        try:
            (self._sock or self._f).close()
        except Exception:
            pass


class ShellClient:
    def __init__(self, address: str | None = None, token: str | None = None) -> None:
        from ... import security

        self.address = address or endpoint()
        self.token = token if token is not None else security.token()
        self._ids = 0
        self._lock = threading.Lock()
        self._receipt: dict | None = None

    def click_receipt(self) -> dict | None:
        """What the shell says became of the last click (engine/click_record.py), once; `at`: when it was over."""
        got, self._receipt = self._receipt, None
        return got

    def _clicked(self, reply: dict) -> bool:
        got = reply.get("click")
        self._receipt = dict(got, at=time.monotonic()) if isinstance(got, dict) else None
        if isinstance(got, dict) and got.get("posted") is False:
            from .base import NotAttempted

            self._receipt = None
            raise NotAttempted("another app is in front")  # nothing was pressed: the caller may try again
        return bool(reply.get("ok"))

    def _open(self) -> _Conn:
        """Connected and past the hello; NoShell if the shell isn't there or refused us."""
        c = _Conn(self.address, CONNECT_TIMEOUT_S)
        try:
            c.settimeout(REPLY_TIMEOUT_S)
            c.send({"token": self.token})
            hello = c.recv()
        except OSError as e:
            c.close()
            raise NoShell(str(e)) from e
        if not hello or not hello.get("ok"):
            c.close()
            raise NoShell("the shell refused the token")
        return c

    def request(self, op: str, **args) -> dict:
        """One request on its own connection. NoShell if nothing was sent."""
        c = self._open()
        with self._lock:
            self._ids += 1
            rid = self._ids
        if op == "type":  # the shell types it out key by key: a long text takes a while to finish
            c.settimeout(REPLY_TIMEOUT_S + 0.05 * len(str(args.get("text") or "")))
        try:
            try:
                c.send({"id": rid, "op": op, **args})
            except OSError as e:
                raise NoShell(str(e)) from e
            try:
                return c.recv() or {"ok": False, "error": "closed"}
            except OSError:
                return {"ok": False, "error": "no reply"}  # sent: never retried
        finally:
            c.close()

    def available(self) -> bool:
        try:
            return bool(self.request("ping").get("ok"))
        except NoShell:
            return False

    def input(self, kind: str, **args) -> bool:
        """click at a point (with `pid`, only while that app is in front); key (space, return or tab only); type text into
        the focused field (phase 5). NotAttempted for anything else."""
        from .base import KEYS, NotAttempted

        if kind == "click":
            pid = int(args.get("pid") or 0)
            return self._clicked(self.request("click", x=float(args["x"]), y=float(args["y"]),
                                              **({"pid": pid} if pid > 0 else {})))
        if kind == "key":
            key = str(args.get("key") or "")
            if key not in KEYS:
                raise NotAttempted(f"key {key!r} not allowed")
            return bool(self.request("key", key=key).get("ok"))
        if kind == "pointer":
            # Freefall parity: Drive mode's pointer commands, into the app in front only (the shell checks the pid)
            from .base import POINTER_BUTTONS, POINTER_MAX_CLICKS, POINTER_MODS, POINTER_SCROLL_MAX, POINTER_WHATS

            what, pid = str(args.get("what") or ""), int(args.get("pid") or 0)
            if what not in POINTER_WHATS or pid <= 0:
                raise NotAttempted(f"pointer {what!r}")
            req: dict = {"what": what, "pid": pid}
            for k in ("x", "y", "x2", "y2"):
                if args.get(k) is not None:
                    req[k] = float(args[k])
            if what == "click":
                button, count = str(args.get("button") or "left"), int(args.get("count") or 1)
                if button not in POINTER_BUTTONS or not 1 <= count <= POINTER_MAX_CLICKS:
                    raise NotAttempted("pointer click options")
                req.update(button=button, count=count)
            if what in ("click", "drag"):
                mods = [str(m) for m in (args.get("mods") or ())]
                if any(m not in POINTER_MODS for m in mods):
                    raise NotAttempted("pointer modifier")
                req["mods"] = mods
            if what == "scroll":
                dx, dy = int(args.get("dx") or 0), int(args.get("dy") or 0)
                if (dx == 0 and dy == 0) or abs(dx) > POINTER_SCROLL_MAX or abs(dy) > POINTER_SCROLL_MAX:
                    raise NotAttempted("pointer scroll amount")
                req.update(dx=dx, dy=dy)
            reply = self.request("pointer", **req)
            return self._clicked(reply) if what == "click" else bool(reply.get("ok"))
        if kind == "browser":
            # PR B (uix/own-browser): the browser driver's key, scroll or back, into the browser in front only (the
            # shell checks the pid and refuses while a secure field is active)
            from .base import BROWSER_KEYS, BROWSER_SCROLL_MAX, is_combo

            what, pid = str(args.get("what") or ""), int(args.get("pid") or 0)
            if pid <= 0:
                raise NotAttempted("browser: no pid")
            if what == "key":
                key = str(args.get("key") or "")
                if key not in BROWSER_KEYS and not is_combo(key):
                    raise NotAttempted(f"browser key {key!r} not allowed")
                return bool(self.request("browser_input", what="key", key=key, pid=pid).get("ok"))
            if what == "scroll":
                dy = int(args.get("dy") or 0)
                if not dy or abs(dy) > BROWSER_SCROLL_MAX:
                    raise NotAttempted("browser scroll out of range")
                return bool(self.request("browser_input", what="scroll", dy=dy, pid=pid).get("ok"))
            if what == "back":
                return bool(self.request("browser_input", what="back", pid=pid).get("ok"))
            raise NotAttempted(f"browser {what!r}: not supported")
        if kind in ("type", "keys"):
            text = str(args.get("text") or "")
            if not text or len(text) > 2000:
                raise NotAttempted("type: empty or too long")
            if kind == "keys":  # real key presses, one line, never the clipboard (23 Dec)
                if "\n" in text or "\r" in text:
                    raise NotAttempted("keys: one line only")
                return bool(self.request("type", text=text, keys=True,
                                         pid=int(args.get("pid") or 0)).get("ok"))
            return bool(self.request("type", text=text).get("ok"))
        raise NotAttempted(f"{kind}: not supported")

    def watch(self, callback: Callable[[dict], None]) -> Callable[[], None]:
        """Key pressed, clicks and focus changes, cleaned, until stopped. NoShell if not there."""
        c = self._open()
        c.send({"id": 0, "op": "watch"})
        c.settimeout(REPLY_TIMEOUT_S)
        ack = c.recv()
        if not ack or not ack.get("ok"):
            c.close()
            raise NoShell("watch refused")
        c.settimeout(None)
        stopped = threading.Event()

        def run() -> None:
            while not stopped.is_set():
                try:
                    ev = c.recv()
                except OSError:
                    break
                if ev is None:
                    break
                clean = clean_event(ev)
                if clean and not stopped.is_set():
                    try:
                        callback(clean)
                    except Exception:
                        pass

        threading.Thread(target=run, name="oculiz-shell-watch", daemon=True).start()

        def stop() -> None:
            stopped.set()
            c.close()

        return stop
