"""Copying a link and pasting it, the way a person makes sure of it (live, 23 Dec: "copy its link and send it to
Bitchless Bros" sent the words without the link: a click on the address bar hadn't selected the address, so Ctrl+C
copied nothing, and Ctrl+V came before WhatsApp had put the cursor in the message box).

1. A copy from a browser's address bar puts exactly that address on the clipboard: read off the box, set through the
   platform layer (Windows and Mac), and read back. The keys still go, so nothing else changes.
2. A paste or typing with no box named waits (briefly) until a text box has the cursor.

Live, 23 Dec (round 7, "send that book link on bitchless bros"): it said "Sent" and nothing went. The screen readers cut
a box's value to 32 characters (so the link it would set was cut too), the clipboard write had never worked (a 64-bit
handle overflowed: winclip.py), and after two clicks on the chat in the list the cursor wasn't in the message box, yet
Ctrl+V and Enter went ahead. Now:

3. The address is read whole from the box itself (platform value_of), never a cut one.
4. The clipboard is read back after it is set: "set" only when it holds the link.
5. When no text box has the cursor, the chat's own message box ("Type a message to ...") is the one place a paste can
   mean; with none (or two), nothing is pasted and the AI is told (engine/loop.py).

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
SHOWN_CHARS = 32  # uia.py and ax.py cut a box's value to this many characters for the AI: a longer one may be cut
# how apps name an open chat's message box ("Type a message to group X", "Message Chetan", "Write to ...")
_MESSAGE_BOX = re.compile(r"^(?:type|write|enter)\b.*\b(?:message|to)\b|^message\b|^(?:reply|chat)\b", re.I)
_URLISH = re.compile(r"^(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:[/?#]\S*)?$", re.I)


def copies(cmd: Command) -> bool:
    return cmd.kind == CommandKind.KEY and (cmd.key or "").lower() in COPY_KEYS


def to_address(cmd: Command) -> bool:
    return cmd.kind == CommandKind.KEY and (cmd.key or "").lower() in ADDRESS_KEYS


def address_bar(obs) -> Optional[Control]:
    """The browser's address bar on this screen (by its name) when it holds an address, or None."""
    return next((c for c in (getattr(obs, "controls", None) or ()) if _ADDRESS_BOX.search(c.name or "") and address_in(c)),
                None)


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


def _bare(url: str) -> str:
    return re.sub(r"^https?://", "", url, flags=re.I)


async def full_address(ctl: Optional[Control]) -> str:
    """The whole web address in this address box, or "". What the screen showed may be cut (SHOWN_CHARS), so the box is
    read again whole (Windows UI Automation / Mac accessibility); an address that may be cut and can't be read whole is
    "": the copy keys alone are trusted then, never a cut link put on the clipboard."""
    cut = address_in(ctl)
    if not cut:
        return ""
    shown = " ".join(str(ctl.value or "").split())
    p = _platform()
    whole = None
    if p is not None and ctl.box:
        try:
            whole = await asyncio.get_running_loop().run_in_executor(
                None, lambda: p.value_of({"rect": [float(v) for v in ctl.box]}))
        except Exception:
            whole = None
    whole = " ".join(str(whole or "").split())
    if whole and " " not in whole and _URLISH.match(whole) and _bare(whole).startswith(_bare(shown)):
        return whole if "://" in whole else "https://" + whole
    return cut if len(shown) != SHOWN_CHARS else ""  # only a value of exactly that length can have been cut


def page_link(obs) -> str:
    """The open page's own whole address, when the look is of a web page. On the Mac a look lists the page's controls
    only, never the browser's address bar, but it carries the page's address."""
    from ..autopilot.types import Lane

    where = str(getattr(obs, "where", "") or "").strip()
    return where if getattr(obs, "lane", None) == Lane.WEB and re.match(r"https?://\S+$", where, re.I) else ""


def message_box(obs) -> Optional[Control]:
    """The open chat's one message box on this screen (by how apps name it), or None (none, or more than one)."""
    hits = [c for c in (getattr(obs, "controls", None) or ())
            if (c.role or "").lower() in ("textbox", "edit", "textfield", "text field", "textarea", "document")
            and not c.secure and _MESSAGE_BOX.search(c.name or "") and not address_in(c)
            and not re.search(r"\bsearch\b", c.name or "", re.I)]
    return hits[0] if len(hits) == 1 else None


_ASKS_LINK = re.compile(r"\b(?:links?|urls?)\b", re.I)
_SHARES = re.compile(r"\b(?:send|share|forward|post|paste|text|message|whats?app|mail|email|tweet|dm)\b", re.I)


def wants_link(goal: str) -> bool:
    """The request asks to send or share a page's link ("send that book link on bitchless bros in whatsapp")."""
    return bool(_ASKS_LINK.search(goal or "") and _SHARES.search(goal or ""))


_EMPTY_NAME = re.compile(r"^(?:type|write)\s+a\s+message\b", re.I)  # WhatsApp names its box so only while it is empty
_PASTE_ITEM = re.compile(r"^\W*paste\b", re.I)


def empty_message_box(obs) -> Optional[Control]:
    """The chat's message box when the screen shows it is surely empty (no value, and the name apps give an empty
    box), or None (it holds something, or it can't be told)."""
    box = message_box(obs)
    if box is None or str(box.value or "").strip() or not _EMPTY_NAME.search(box.name or ""):
        return None
    return box


def paste_item(obs) -> Optional[Control]:
    """The "Paste" entry of an open right-click menu, or None."""
    return next((c for c in (getattr(obs, "controls", None) or ())
                 if (c.role or "").lower() in ("menuitem", "button", "listitem") and _PASTE_ITEM.match(c.name or "")),
                None)


def _platform():
    try:
        from ..platform import get

        return get()
    except Exception:
        return None


async def make_sure_copied(url: str, settle_s: float = 0.6) -> str:
    """After the copy keys: the clipboard holds `url` as plain text and nothing else. "set" (read back), or "" (couldn't:
    unreadable, or another app kept the clipboard). Live, 23 Dec (round 7): Edge's own copy of its address bar adds a
    rich "title + link" next to the address, and WhatsApp pasted that: "Amazon.in: The Inner Game of Tennis..." with
    only "Amazon.in" as a link. So the app's copy is let land first, then replaced by the plain address."""
    p = _platform()
    if p is None or not url:
        return ""
    loop = asyncio.get_running_loop()

    async def have() -> Optional[str]:
        try:
            got = await loop.run_in_executor(None, p.read_clipboard)
        except Exception:
            return None
        return None if got is None else " ".join(str(got).split())

    end = loop.time() + settle_s
    while loop.time() < end and await have() != url:  # the app's own copy lands a moment after the keys
        await asyncio.sleep(0.1)
    for _ in range(3):
        try:
            ok = await loop.run_in_executor(None, lambda: p.input("clipboard", text=url))
        except Exception:
            ok = False
        got = await have()
        if ok and (got == url or got is None):
            return "set"
        await asyncio.sleep(0.15)
    return ""


async def focused() -> Optional[dict]:
    """Where the computer says the cursor is (Platform.focused), or None when it can't."""
    p = _platform()
    if p is None:
        return None
    try:
        return await asyncio.get_running_loop().run_in_executor(None, p.focused)
    except Exception:
        return None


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
