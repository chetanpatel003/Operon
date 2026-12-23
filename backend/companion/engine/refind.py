"""The planner's control, found again on a newer look by what it is, never by its number (bug 2).

A control's number (@N) comes from its role, name and exact place in the tree, so anything that appears before it (a
dropdown, a suggestion list) gives the same box another number. `again` says which control on the newer look is the one
the planner meant, or None when that isn't certain (the planner then looks again):

- the one control of the same kind with the same name, when neither look has two of them;
- for a text box, whose name may change once it has the cursor: the box with the cursor, where the planner's box was
  (or, right after a click on it, with its kind and name); else a box new to this look, there, with a close name.

A button's name must be the same: "Follow" turned "Following" is the same button, but pressing it does the opposite.
A secure field is never the answer. The caller's safety checks run on what is returned.
"""

from __future__ import annotations

from typing import Optional

from ..autopilot.types import Control, Observation
from ..platform.fingerprint import name_score

BOX_ROLES = frozenset({"textbox", "searchbox", "textfield", "text field", "search field", "combobox", "textarea",
                       "document", "edit"})
NAME_MIN = 0.8  # as the desktop driver's own re-find
SHARE = 0.5  # of the smaller box: the same place


def is_box(c: Control) -> bool:
    return (c.role or "").lower() in BOX_ROLES


def overlaps(a, b) -> bool:
    if not a or not b or len(a) != 4 or len(b) != 4:
        return False
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    small = min(a[2] * a[3], b[2] * b[3])
    return w > 0 and h > 0 and small > 0 and w * h >= SHARE * small


def _name(c: Control) -> str:
    return " ".join((c.name or "").split()).casefold()


def _same(old: Control, obs: Observation) -> list:
    return [c for c in obs.controls if not c.hidden and c.role == old.role and _name(c) == _name(old)]


def cursor_in(obs: Observation, focused: Optional[dict]) -> Optional[Control]:
    """The text box with the cursor: the one the look marks, else the one where the computer says it is (`focused`,
    Platform.focused()). None when that isn't exactly one, or it is private."""
    boxes = [c for c in obs.controls if is_box(c) and not c.hidden]
    hits = [c for c in boxes if "focused" in c.state]
    if not hits and focused and not focused.get("password") and focused.get("kind") in ("edit", "combobox"):
        hits = [c for c in boxes if overlaps(c.box, focused.get("rect"))]
    return hits[0] if len(hits) == 1 and not hits[0].secure else None


def again(old: Control, planned: Observation, now: Observation, cursor: Optional[Control] = None,
          clicked: bool = False) -> Optional[Control]:
    """`old`, from the look the planner answered (`planned`), on the look `now`. cursor: the box typing would go into;
    clicked: `old` was clicked just before."""
    if planned.window_id != now.window_id:
        return None
    same = _same(old, now) if _name(old) else []
    if len(same) == 1 and len(_same(old, planned)) == 1:
        return None if same[0].secure else same[0]
    if not is_box(old):
        return None
    if cursor is not None:
        there = overlaps(old.box, cursor.box) or (clicked and cursor in same)
        return cursor if there and not cursor.secure else None
    known = {c.ref for c in planned.controls}
    near = [c for c in now.controls if is_box(c) and not c.hidden and c.ref not in known and overlaps(old.box, c.box)]
    if len(near) == 1 and not near[0].secure and name_score(old.name, near[0].name) >= NAME_MIN:
        return near[0]
    return None
