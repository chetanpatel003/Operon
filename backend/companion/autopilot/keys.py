"""PR G (and fix 5): the rules a key press passes before any driver sends it, in one place.

- Single keys: a letter, digit or Space only when the focused element isn't a text field (it would type there), never
  a secure one; focus unknown: a code card "Press <key> in <App>?".
- Combinations (types.KEY_COMBOS): "safe" runs; "reversible" runs and keeps its undo (types.COMBO_UNDO); "asks" shows a
  code card every time; cmd+w on a window with unsaved changes asks too. Anything else isn't in types.KEYS: refused.
Every key still goes through act() and the gate afterwards (gated.Gate), to the front app only (the shell checks the
pid and secure input)."""

from __future__ import annotations

from typing import Awaitable, Callable, Optional

from . import errors
from .types import CHAR_KEYS, COMBO_ASKS, COMBO_REVERSIBLE, COMBO_UNDO, KEY_COMBOS

TEXT = "text"       # focus is a text field
SECURE = "secure"   # focus is a secure field
OTHER = "other"     # focus is something else (a button, a list, a player, the page)
UNKNOWN = ""        # focus couldn't be read

# Decide's keys (types.KEYS) -> the shell's names (src-tauri shell_socket::BROWSER_KEYS and KEY_COMBOS)
SHELL_NAME = {"Enter": "enter", "Tab": "tab", "Escape": "escape", "Space": "space", "Backspace": "backspace",
              "ArrowUp": "up", "ArrowDown": "down", "ArrowLeft": "left", "ArrowRight": "right", "PageUp": "pageup",
              "PageDown": "pagedown", "Home": "home", "End": "end", **{c: c for c in CHAR_KEYS},
              "MediaPlayPause": "mediaplaypause", "MediaNextTrack": "medianext", "MediaPreviousTrack": "mediaprev",
              "VolumeUp": "volumeup", "VolumeDown": "volumedown", "VolumeMute": "volumemute",
              **{c: c for c in KEY_COMBOS}}
TEXT_ROLES = frozenset({"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXSecureTextField"})

PRESS_CARD = "Press {key} in {app}?"
CLOSE_UNSAVED_CARD = "Close this {app} window? It has unsaved changes."
ASKS_CARD = {"cmd+q": "Quit {app}?", "cmd+delete": "Press cmd+delete in {app}? In Finder it moves the selection to "
             "the Bin.", "cmd+shift+delete": "Press cmd+shift+delete in {app}? In Finder it empties the Bin.",
             "cmd+s": "Save in {app}?", "cmd+p": "Print from {app}?"}


def is_char(key: str) -> bool:
    return key in CHAR_KEYS or key == "Space"


def tier_of(key: str) -> str:
    return KEY_COMBOS.get(key, "")


def undo_of(key: str) -> str:
    return COMBO_UNDO.get(key, "") if tier_of(key) == COMBO_REVERSIBLE else ""


async def check(key: str, app: str, focus: Callable[[], Awaitable[str]], ask: Callable[[str], Awaitable[bool]],
                unsaved: Optional[Callable[[], Awaitable[bool]]] = None) -> str:
    """"" when the key may go on to the gate, else an errors code. `focus()`: TEXT, SECURE, OTHER or UNKNOWN; `ask(text)`:
    a code card, True on the user's yes; `unsaved()`: the front window has unsaved changes."""
    app = app or "the app"
    if is_char(key):
        f = await focus()
        if f == SECURE:
            return errors.SECURE_FIELD
        if f == TEXT:
            return errors.NOT_SUPPORTED  # it would type there; the model may click elsewhere first
        if f == OTHER:
            return ""
        return "" if await ask(PRESS_CARD.format(key=key, app=app)) else errors.DECLINED
    tier = tier_of(key)
    if not tier:
        return ""  # a plain key (Enter, Tab, the arrows, the page keys): as before
    if (await focus()) == SECURE:
        return errors.SECURE_FIELD  # no combination while a secure field has focus
    if tier == COMBO_ASKS:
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
