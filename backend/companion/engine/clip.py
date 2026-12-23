"""Copying a link and pasting it, the way a person makes sure of it (live, 23 Dec: "copy its link and send it to
Bitchless Bros" sent the words without the link: a click on the address bar hadn't selected the address, so Ctrl+C
copied nothing, and Ctrl+V came before WhatsApp had put the cursor in the message box).

1. A copy from a browser's address bar puts exactly that address on the clipboard: read off the box, set through the
   platform layer (Windows and Mac), and read back. The keys still go, so nothing else changes.
2. A paste or typing with no box named waits (briefly) until a text box has the cursor.

Everything here goes through platform.get(); where it can't tell (no platform, tests), it does nothing and waits for
nothing."""

from __future__ import annotations

import asyncio
import re
from typing import Optional

from ..autopilot.types import Command, CommandKind, Control

COPY_KEYS = frozenset({"ctrl+c", "cmd+c", "ctrl+insert"})
# keys that put the cursor in a browser's address bar (Windows/Linux, Mac): a copy right after them copies the address
ADDRESS_KEYS = frozenset({"ctrl+l", "cmd+l", "alt+d", "f6"})
_ADDRESS_BOX = re.compile(r"\b(?:address|url|location|search\s+or\s+(?:type|enter)\s+(?:a\s+)?(?:web\s+address|url))\b",
                          re.I)
_URLISH = re.compile(r"^(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:[/?#]\S*)?$", re.I)


def copies(cmd: Command) -> bool:
    return cmd.kind == CommandKind.KEY and (cmd.key or "").lower() in COPY_KEYS


def to_address(cmd: Command) -> bool:
    return cmd.kind == CommandKind.KEY and (cmd.key or "").lower() in ADDRESS_KEYS


def address_bar(obs) -> str:
    """The page's address from the browser's address bar on this screen (by the bar's name), or ""."""
    for c in (getattr(obs, "controls", None) or ()):
        if _ADDRESS_BOX.search(c.name or ""):
            a = address_in(c)
            if a:
                return a
    return ""


def address_in(ctl: Optional[Control]) -> str:
    """The web address a box holds when it is a browser's address bar (by its name, or a value that is one address)."""
    if ctl is None or ctl.secure:
        return ""
    value = " ".join(str(ctl.value or "").split())
    if not value or " " in value or not _URLISH.match(value):
        return ""
    if not _ADDRESS_BOX.search(ctl.name or "") and (ctl.role or "").lower() not in ("textbox", "edit", "combobox",
                                                                                  "textfield", "text field"):
        return ""
    return value if "://" in value else "https://" + value


def _platform():
    try:
        from ..platform import get

        return get()
    except Exception:
        return None


async def make_sure_copied(url: str) -> str:
    """After the copy keys: the clipboard holds `url`. "kept" (it did already), "set", or "" (couldn't tell/set)."""
    p = _platform()
    if p is None or not url:
        return ""
    loop = asyncio.get_running_loop()
    try:
        have = await loop.run_in_executor(None, p.read_clipboard)
    except Exception:
        have = None
    if have is not None and " ".join(str(have).split()) == url:
        return "kept"
    try:
        ok = await loop.run_in_executor(None, lambda: p.input("clipboard", text=url))
    except Exception:
        ok = False
    return "set" if ok else ""


async def wait_for_box(timeout: float = 1.5) -> str:
    """Until a text box (not a password box) has the cursor: "ready", "waited_out", or "" (focus can't be read)."""
    p = _platform()
    if p is None:
        return ""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while True:
        try:
            f = await loop.run_in_executor(None, p.focused)
        except Exception:
            f = None
        if f is None:
            return ""  # this computer can't say where the cursor is: go on as before
        if f.get("kind") == "edit" and not f.get("password"):
            return "ready"
        if loop.time() >= end:
            return "waited_out"
        await asyncio.sleep(0.1)
