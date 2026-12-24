"""PR G (and fix 5): the rules a key press passes before any driver sends it, in one place.

- Single keys: a letter, digit or Space only when the focused element isn't a text field (it would type there), never
  a secure one; focus unknown: a code card "Press <key> in <App>?".
- Combinations it knows (types.KEY_COMBOS): "safe" runs; "reversible" runs and keeps its undo (types.COMBO_UNDO); "asks"
  shows a code card every time; cmd+w on a window with unsaved changes asks too.
- Any other combination or F-key (`unfamiliar`, bug 106) is pressed too, once the engine's quick check says it doesn't
  send, submit, order, pay or end a call. Force quit, log out and lock never are (platform/base.users_own).
Every key still goes through act() and the gate afterwards (gated.Gate), to the front app only (the shell checks the
pid and secure input)."""

from __future__ import annotations

import time
from typing import Awaitable, Callable, Optional

from ...same_name import either
from ..platform.base import COMBO_MODS, PUNCTUATION, combo_parts, is_combo, users_own
from . import errors
from .types import CHAR_KEYS, COMBO_ASKS, COMBO_REVERSIBLE, COMBO_UNDO, KEY_COMBOS, KEYS

_BY_LOWER = {k.lower(): k for k in KEYS}

TEXT = "text"       # focus is a text field
SECURE = "secure"   # focus is a secure field
OTHER = "other"     # focus is something else (a button, a list, a player, the page)
UNKNOWN = ""        # focus couldn't be read

# Decide's keys (types.KEYS) -> the shell's names (src-tauri shell_socket::BROWSER_KEYS and KEY_COMBOS)
SHELL_NAME = {"Enter": "enter", "Tab": "tab", "Escape": "escape", "Space": "space", "Backspace": "backspace", "Delete": "forwarddelete",
              "ArrowUp": "up", "ArrowDown": "down", "ArrowLeft": "left", "ArrowRight": "right", "PageUp": "pageup",
              "PageDown": "pagedown", "Home": "home", "End": "end", **{c: c for c in CHAR_KEYS},
              "MediaPlayPause": "mediaplaypause", "MediaNextTrack": "medianext", "MediaPreviousTrack": "mediaprev",
              "VolumeUp": "volumeup", "VolumeDown": "volumedown", "VolumeMute": "volumemute",
              **{c: c for c in KEY_COMBOS}}


def shell_name(key: str) -> Optional[str]:
    """The shell's name for a key canonical() gave, or None."""
    return SHELL_NAME.get(key) or (key if key in _SINGLES or is_combo(key) else None)


TEXT_ROLES = frozenset({"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXSecureTextField"})

PRESS_CARD = "Press {key} in {app}?"
CLOSE_UNSAVED_CARD = "Close this {app} window? It has unsaved changes."
ASKS_CARD = {"cmd+q": "Quit {app}?", "cmd+delete": "Press cmd+delete in {app}? In Finder it moves the selection to "
             "the Bin.", "cmd+shift+delete": "Press cmd+shift+delete in {app}? In Finder it empties the Bin.",
             "cmd+s": "Save in {app}?", "cmd+p": "Print from {app}?"}


# Live, 18 Dec: asked "When was the Eiffel Tower built? Look it up on Wikipedia", with the Claude app in front, the
# planner typed the question into its "Prompt" box and pressed Enter: a message sent to another AI, no card. Enter in a
# field that sends what is typed (a message, a prompt, a reply, a comment, a post) is a send: it asks, every time.
# A search box, an address bar, a filter, and an email's body (Enter is a new line there) don't.
import re as _re

SEND_KEYS = frozenset({"Enter", "ctrl+enter", "cmd+enter"})
_SENDS = _re.compile(r"\b(?:messages?|prompt|chat|reply|replies|comment|compose|post|tweet|send|ask\s+(?:anything|me|"
                     r"claude|chatgpt|gemini|copilot|a\s+question)|talk\s+to|type\s+a\s+message|write\s+(?:a|to|"
                     r"something)|say\s+something|caption|dm)\b", _re.I)
_NOT_SENDS = _re.compile(r"\b(?:search|find|address|url|filter|go\s+to|body)\b", _re.I)
SEND_CARD = 'Send what\'s typed in "{field}" in {app}? Pressing {key} there sends it.'


def sends(field_name: str) -> bool:
    """The focused field sends what is typed in it when Enter is pressed (by its accessible name)."""
    return either(_sending, field_name)


def _sending(field_name: str) -> bool:
    n = " ".join(field_name.split())[:80]
    return bool(n and _SENDS.search(n) and not _NOT_SENDS.search(n))


def field_name(focused: Optional[dict]) -> str:
    """The name of the box the keyboard is in, for `sends`: both drivers read it here (bug 62). `focused`: the focused
    element as the platform describes it ({kind, name}). "" when it isn't a box or its name can't be read: the key then
    goes through, and only the task's own words (commits.of_key, above the driver) can make it ask."""
    if not focused or str(focused.get("kind") or "") not in ("edit", "combobox", "document", "text", ""):
        return ""
    return str(focused.get("name") or focused.get("placeholder") or "")


# The Delete key edits in a text box and in these apps (undo brings it back). Anywhere else (a folder, a mail list, a
# chat) it removes the thing that is selected, so a card asks first.
DELETE_CARD = "Press Delete in {app}? It removes what's selected."
# By name or by program: live, 19 Dec, Word reached this as "WINWORD.EXE", so a new paragraph in a letter was asked
# about as if it sent a message (and PowerPoint is POWERPNT.EXE, LibreOffice soffice, Paint mspaint).
_EDITORS = _re.compile(r"\b(?:word|winword|excel|powerpoint|powerpnt|notepad|wordpad|onenote|pages|numbers|keynote|"
                       r"textedit|paint|mspaint|libreoffice|soffice|swriter|scalc|simpress|visual studio|code|figma|"
                       r"canva)\b", _re.I)


def is_editor(app: str) -> bool:
    """An app for writing and drawing, where Enter and Delete only edit."""
    return bool(_EDITORS.search(app or ""))


# The names a key goes by -> the one this table uses. Live, 18 Dec: the AI writes Windows' own names on Windows
# ("ctrl+c"), and every one of them was refused because the table has the Mac's.
_ALIAS = {"del": "Delete", "return": "Enter", "esc": "Escape", "spacebar": "Space", "back space": "Backspace", "up": "ArrowUp",
          "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight", "pgup": "PageUp", "pgdn": "PageDown",
          "page up": "PageUp", "page down": "PageDown", "ctrl+y": "cmd+shift+z", "cmd+y": "cmd+shift+z",
          "alt+f4": "cmd+q", "alt+left": "cmd+[", "alt+right": "cmd+]", "ctrl+shift+left": "alt+shift+left",
          "ctrl+shift+right": "alt+shift+right"}
_MODS = {"control": "ctrl", "command": "cmd", "option": "alt", "⌘": "cmd"}
_LASTS = {"arrowleft": "left", "arrowright": "right", "arrowup": "up", "arrowdown": "down", "del": "delete", "plus": "=",
          "backspace": "delete", "return": "enter", "esc": "escape", "spacebar": "space", "pgup": "pageup",
          "pgdn": "pagedown", "minus": "-", "slash": "/", "comma": ",", "period": "."}
_F_KEYS = frozenset(f"f{n}" for n in range(1, 13))
_SINGLES = _F_KEYS | frozenset(PUNCTUATION)  # keys on their own that aren't in types.KEYS
# A character that needs Shift, as people write it ("?" opens many sites' list of shortcuts)
_SHIFTED = dict(zip('!@#$%^&*()_{}|:"<>?~', "1234567890-[]\\;',./`"))


def named(name: str) -> str:
    """A combination's one spelling ("Shift+Command+T" -> "cmd+shift+t"), whether or not it may be pressed; else ""."""
    parts = [p.strip() for p in " ".join(str(name or "").strip().lower().split()).split("+")]
    if len(parts) < 2 or not all(parts):
        return ""
    mods = [_MODS.get(p, p) for p in parts[:-1]]
    if len(set(mods)) != len(mods) or not set(mods) <= set(COMBO_MODS):
        return ""
    return "+".join([m for m in COMBO_MODS if m in mods] + [_LASTS.get(parts[-1], parts[-1])])


NEVER_NOTE = "only the user presses that one (force quit, log out, lock)"  # why the translator refused it


def never(name: str) -> bool:
    """Force quit, log out or lock, however it is written."""
    return users_own(named(name))


def canonical(name: str) -> str:
    """The one name of a key or combination, whatever it was called ("Ctrl+C", "del", "shift+ArrowLeft"); "" when it is
    no key, or one only the user presses (`never`). One Oculiz knows comes first (types.KEYS, on a Mac ctrl for cmd)."""
    s = " ".join(str(name or "").strip().lower().split())
    if s in _BY_LOWER:
        return _BY_LOWER[s]
    if s in _ALIAS:
        return _ALIAS[s]
    if s in _SINGLES:
        return s
    if s in _SHIFTED:
        return f"shift+{_SHIFTED[s]}"
    s = named(s)
    if not s or users_own(s):
        return ""
    if s in _BY_LOWER:
        return _BY_LOWER[s]
    if s in _ALIAS:
        return _ALIAS[s]
    mods = s.split("+")[:-1]
    if "ctrl" in mods and "cmd" not in mods and s.replace("ctrl", "cmd", 1) in _BY_LOWER:
        return _BY_LOWER[s.replace("ctrl", "cmd", 1)]
    return s if is_combo(s) else ""


# Keys that only move, select or leave: with any modifiers they send nothing.
_MOVES = frozenset({"left", "right", "up", "down", "home", "end", "pageup", "pagedown", "tab", "escape"})


def unfamiliar(key: str) -> bool:
    """A shortcut Oculiz has no rule for: what it does depends on the app, so it is judged before it is pressed."""
    if key in KEYS or is_char(key):
        return False
    parts = combo_parts(key)
    return key in _F_KEYS or bool(parts and parts[1] not in _MOVES)


def is_char(key: str) -> bool:
    """It types a character: a letter, a digit, a sign or Space, alone or with Shift."""
    base = key[6:] if key.startswith("shift+") else key
    return base in CHAR_KEYS or base in PUNCTUATION or base.lower() == "space"


def tier_of(key: str) -> str:
    return KEY_COMBOS.get(key, "")


def undo_of(key: str) -> str:
    return COMBO_UNDO.get(key, "") if tier_of(key) == COMBO_REVERSIBLE else ""


async def check(key: str, app: str, focus: Callable[[], Awaitable[str]], ask: Callable[[str], Awaitable[bool]],
                unsaved: Optional[Callable[[], Awaitable[bool]]] = None,
                focus_name: Optional[Callable[[], Awaitable[str]]] = None, confirmed: bool = False,
                page: Optional[Callable[[], str]] = None) -> str:
    """"" when the key may go on to the gate, else an errors code. `focus()`: TEXT, SECURE, OTHER or UNKNOWN; `ask(text)`:
    a code card, True on the user's yes; `unsaved()`: the front window has unsaved changes. `focus_name()`:
    field_name of what has the keyboard; `page()`: in a browser, the address of the page it is on, from the same read."""
    app = app or "the app"
    if key in SEND_KEYS and focus_name is not None and not confirmed:  # confirmed: the user already said yes to this send
        try:
            field = await focus_name()
        except Exception:
            field = ""
        from .. import commits as _commits

        # the user's rule (commits.ONLY): a send is a message to someone; an AI assistant's prompt box isn't one
        if sends(field) and not (_commits.ONLY and _commits.ai_prompt(field, page() if page is not None else app)):
            card = SEND_CARD.format(field=" ".join(str(field).split())[:40], app=_commits.app_label(app), key=key)
            return "" if await ask(card) else errors.DECLINED
    # The user, 23 Dec: a card only for a submit, a send, an order or a payment (commits.py). Of the keys, only Enter in
    # a field that sends is one of those (above). A letter where the focus isn't known, Delete in a list, Ctrl+Q, Ctrl+P,
    # Ctrl+S and closing a window with unsaved changes (the app itself asks to save) go through. A secure field still
    # never gets a key, and a letter never goes into a text box by mistake (the model clicks first).
    from .. import commits

    cards = not commits.ONLY
    if is_char(key):
        f = await focus()
        if f == SECURE:
            return errors.SECURE_FIELD
        if f == TEXT:
            return errors.NOT_SUPPORTED  # it would type there; the model may click elsewhere first
        if f == OTHER or not cards:
            return ""
        return "" if await ask(PRESS_CARD.format(key=key, app=app)) else errors.DECLINED
    if key == "Delete":
        f = await focus()
        if f == SECURE:
            return errors.SECURE_FIELD
        if f == TEXT or _EDITORS.search(app) or not cards:
            return ""
        return "" if await ask(DELETE_CARD.format(app=app)) else errors.DECLINED
    tier = tier_of(key)
    if not tier and "+" not in key and key not in _F_KEYS:
        return ""  # a plain key (Enter, Tab, the arrows, the page keys): as before
    if (await focus()) == SECURE:
        return errors.SECURE_FIELD  # no combination while a secure field has focus
    if not cards:
        return ""
    if tier == COMBO_ASKS or not tier:
        text = ASKS_CARD.get(key, PRESS_CARD).format(key=key, app=app)
        return "" if await ask(text) else errors.DECLINED
    if key == "cmd+w" and unsaved is not None and await unsaved():
        return "" if await ask(CLOSE_UNSAVED_CARD.format(app=app)) else errors.DECLINED
    return ""


async def ask_card(turn, summary: str) -> bool:
    """A code-written confirm card on the overlay; True only on the user's yes (a timeout is no)."""
    from .. import act as act_mod

    cid, fut = act_mod.CONFIRMS.open(act_mod.ANSWERS)
    try:
        turn.emit({"type": "confirm", "id": cid, "timeout_s": act_mod.CONFIRM_TIMEOUT_S, "summary": summary})
        answer = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
    turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    return answer == "confirm"


def keep_undo(turn, key: str, pid: int) -> None:
    """A reversible combination that ran: "undo that" sends its undo combination to the same app (act's key undo)."""
    undo = undo_of(key)
    if not undo:
        return
    from .. import act as act_mod

    try:
        act_mod._keep_undo(turn, "key", {"key": undo, "pid": int(pid)}, f"the {key}", act_mod.Action("key"))
    except Exception:
        pass


# Bug 12 (24 Dec): one key press took over a second (cmd+a 1,070 ms on a Google results page; Enter in the same run
# 31 ms). Each driver times its key press by part, and the engine's trace keeps it on the key's act event: numbers and
# counts only, never a key's target, a field's name or a page's address.
class Timing:
    """How long each part of one key press took, in ms, and how often it read the screen or raised a window."""

    PARTS = ("front", "focus", "check", "card", "raise", "send")
    COUNTS = ("focus_reads", "page_reads", "raises", "sends")

    def __init__(self) -> None:
        self._t0 = time.monotonic()
        self.ms: dict[str, int] = {}
        self.n: dict[str, int] = {}

    def add(self, part: str, since: float) -> None:
        self.ms[part] = self.ms.get(part, 0) + int(round((time.monotonic() - since) * 1000))

    def count(self, what: str) -> None:
        self.n[what] = self.n.get(what, 0) + 1

    def timed(self, part: str):
        """An async wrapper: `await timing.timed("card")(ask)(text)` adds the call's time to `part`."""
        def wrap(fn):
            async def run(*a, **kw):
                t = time.monotonic()
                try:
                    return await fn(*a, **kw)
                finally:
                    self.add(part, t)
            return run
        return wrap

    def summary(self) -> dict:
        out = {f"{p}_ms": self.ms[p] for p in self.PARTS if p in self.ms}
        out.update({c: self.n[c] for c in self.COUNTS if self.n.get(c)})
        out["total_ms"] = int(round((time.monotonic() - self._t0) * 1000))
        return out
