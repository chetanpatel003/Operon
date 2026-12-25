"""The platform's controls (dicts from Platform.snapshot) as the executor's Control list.

A platform control: {kind, name, rect, enabled, state?, value?, password?, path?, dialog?, focused?} in logical points.
"focused" (bug 17) is a key of its own there, not a state: escalate.judge compares states, and a button that only took
the keyboard has not changed. In a Control it is the state "focused", as the web lane and the fakes give it.

    visible(c, displays)  shown to the user: not marked hidden or off screen, a real box, on a display
    role(kind)            the executor's role name for a platform kind (edit -> textbox, ...)
    is_secure(c)          a password or other private field: its value is never read, nothing is typed into it
    Refs                  numbers controls by (role, name, path), the same number for the driver's life

Fingerprints keep the platform's own kind, so the escalation ladder (escalate.py, fingerprint.find over the same
dicts) and find() agree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ...platform import fingerprint as fp_mod
from ..types import Control, Observation

# Platform kinds (ax._KIND, uia._CT) -> the executor's roles. Anything else keeps its own name.
ROLES = {
    "edit": "textbox",
    "statictext": "text",
    "static": "text",
    "label": "text",
    "toggle": "checkbox",
    "switch": "checkbox",
    "popup": "combobox",
    "menubutton": "button",
    "hyperlink": "link",
}
FIELD_KINDS = ("edit", "combobox", "slider", "spinner")  # controls whose value is read
TEXT_KINDS = ("text", "statictext", "static", "label", "heading")
HIDDEN_STATES = frozenset({"hidden", "offscreen", "invisible"})
MIN_SIDE = 2  # points: a box smaller than this isn't something the user can see


def role(kind: str) -> str:
    k = str(kind or "").lower()
    return ROLES.get(k, k)


def is_secure(c: dict) -> bool:
    return bool(c.get("password")) or "secure" in set(c.get("state") or ())


def _on_a_display(rect, displays) -> bool:
    if not displays:
        return True
    x, y, w, h = rect
    for m in displays:
        if x < m.x + m.w and x + w > m.x and y < m.y + m.h and y + h > m.y:
            return True
    return False


def visible(c: dict, displays=()) -> bool:
    if HIDDEN_STATES & set(c.get("state") or ()):
        return False
    r = c.get("rect")
    if not r or len(r) != 4 or r[2] < MIN_SIDE or r[3] < MIN_SIDE:
        return False
    return _on_a_display(r, displays)


def state_of(c: dict) -> frozenset:
    st = {str(s) for s in (c.get("state") or ()) if str(s) not in HIDDEN_STATES and s != "secure"}
    if c.get("enabled") is False:
        st.add("disabled")
    if c.get("focused"):
        st.add("focused")
    return frozenset(st)


def value_of(c: dict) -> Optional[str]:
    if is_secure(c) or str(c.get("kind") or "") not in FIELD_KINDS:
        return None
    v = c.get("value")
    return None if v is None else str(v)


class Refs:
    """One number per control, by (role, name, path): the same control keeps its ref while the driver lives."""

    def __init__(self) -> None:
        self._refs: dict[tuple, int] = {}

    def ref(self, c: dict, seen: set) -> int:
        key = (str(c.get("kind") or ""), str(c.get("name") or ""), tuple(str(p) for p in (c.get("path") or ())))
        n, k = 0, key
        while k in seen:  # the same key twice on one screen (no tree path): number the next one apart
            n += 1
            k = (*key, n)
        seen.add(k)
        return self._refs.setdefault(k, len(self._refs) + 1)


def to_control(c: dict, ref: int) -> Control:
    secure = is_secure(c)
    r = c.get("rect")
    return Control(ref=ref, role=role(str(c.get("kind") or "")), name=str(c.get("name") or ""), state=state_of(c),
                   value=None if secure else value_of(c), box=tuple(float(v) for v in r) if r else None,
                   fingerprint=fp_mod.fingerprint(c), secure=secure, hidden=False)


@dataclass(frozen=True)
class WindowLook(Observation):
    """A look at a window that also has its words (bug 52, the Mac): static text with its place, to tell one row from
    another. They are not controls: they have no number, so nothing can press one or find one in a control's place."""
    words: tuple[Control, ...] = ()


def word(c: dict) -> Control:
    r = c.get("rect")
    return Control(ref=-1, role="text", name=str(c.get("name") or ""), box=tuple(float(v) for v in r) if r else None,
                   fingerprint=fp_mod.fingerprint(c))


def data_text(title: str, controls: list[dict], cap: int = 4000) -> str:
    """The window's own text, for the model's DATA section only: its title and its text controls' words. The Mac's words
    (`only_text`) are said once, and not when a control already has that name (it is in the list)."""
    parts = [title] if title else []
    known = {title, *(str(c.get("name") or "") for c in controls if not c.get("only_text"))}
    for c in controls:
        name = str(c.get("name") or "")
        if str(c.get("kind") or "") in TEXT_KINDS and name and not (c.get("only_text") and name in known):
            parts.append(name)
            if c.get("only_text"):
                known.add(name)
    return "\n".join(parts)[:cap]
