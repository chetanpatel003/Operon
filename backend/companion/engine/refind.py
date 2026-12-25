"""The planner's control, found again on a newer look by what it is, never by its number (bug 2).

A control's number (@N) comes from its role, name and exact place in the tree, so anything that appears before it (a
dropdown, a suggestion list) gives the same box another number. `again` says which control on the newer look is the one
the planner meant, or None when that isn't certain (the planner then looks again):

- the one control of the same kind with the same name, when neither look has two of them;
- one of several (a "Delete" in every row): the one whose row still says what the planner's row said and its twins'
  didn't (bug 18: with a.txt's row gone, b.txt's Delete took its place and its number);
- for a text box, whose name may change once it has the cursor: the box with the cursor, where the planner's box was
  (or, right after a click on it, with its kind and name); else a box new to this look, there, with a close name.

A button's name must be the same: "Follow" turned "Following" is the same button, but pressing it does the opposite.
A secure field is never the answer. The caller's safety checks run on what is returned.
"""

from __future__ import annotations

import re
from typing import Optional

from ...same_name import visible
from ..autopilot.types import Control, Observation
from ..platform.fingerprint import name_score

BOX_ROLES = frozenset({"textbox", "searchbox", "textfield", "text field", "search field", "combobox", "textarea",
                       "document", "edit"})
NAME_MIN = 0.8  # as the desktop driver's own re-find
SHARE = 0.5  # of the smaller box: the same place
# A name that is nothing but a number, a time or an age: it changes by itself while its row stays the same row.
_TICKING = re.compile(r"(?:[\W\d_]|\b(?:[ap]m|just now|now|ago|an?|secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|weeks?"
                      r"|months?|years?)\b|(?<=\d)[smhdwy]\b)+", re.I)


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
    return " ".join(visible(c.name).split()).casefold()  # a mark nobody sees that comes or goes is not another name


def _same(old: Control, obs: Observation) -> list:
    return [c for c in obs.controls if not c.hidden and c.role == old.role and _name(c) == _name(old)]


# -- one of several with the same name: the row it is in ----------------------------------------------------------------
def _path(c: Control) -> tuple:
    return tuple(str(p) for p in (c.fingerprint or {}).get("path") or ())


def _common(a: tuple, b: tuple) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def _beside(a, b) -> bool:
    """At the same height: at least half of the lower one's."""
    if not a or not b or len(a) != 4 or len(b) != 4:
        return False
    return min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) >= SHARE * min(a[3], b[3]) > 0


def _all(obs: Observation) -> tuple:
    """The controls, and the window's words when the look has them (the Mac: desktop/controls.WindowLook)."""
    return (*obs.controls, *getattr(obs, "words", ()))


def _around(c: Control, obs: Observation, up: int) -> list:
    """The other named controls inside the ancestor `up` levels above `c`; with up 0 (no ancestor holds `c` without its
    twins, or the computer gives a flat list) those with its parent and at its height."""
    path = _path(c)
    inside = path[:-up] if up else path[:-1]
    return [x for x in _all(obs) if x is not c and not x.hidden and _name(x) and _path(x)[:len(inside)] == inside
            and (up or _beside(c.box, x.box))]


def _own(c: Control, twins: list, obs: Observation, seen: Optional[dict] = None) -> tuple[list, int]:
    """What tells `c` from its twins: the controls of its nearest ancestor (or line) with a name no twin's has, and how
    far up that ancestor is. ([], 0) when nothing does. `seen`: one dict for every twin of a look (each row is read
    once)."""
    seen = {} if seen is None else seen

    def around(t: Control, up: int) -> list:
        if (id(t), up) not in seen:
            seen[id(t), up] = [(x, _name(x)) for x in _around(t, obs, up)]
        return seen[id(t), up]

    path, others = _path(c), [t for t in twins if t is not c]
    shared = max((_common(path, _path(t)) for t in others), default=len(path))
    for up in [*range(1, len(path) - shared), 0]:  # each ancestor below the one they share, then its line
        theirs = {n for t in others for _x, n in around(t, up)} | {_name(c)}
        own = [x for x, n in around(c, up) if n not in theirs]
        if own:
            return own, up
    return [], 0


def _says(c: Control, names: set, obs: Observation, up: int) -> bool:
    return names <= {_name(x) for x in _around(c, obs, up)}


def twins(c: Control, obs: Observation) -> bool:
    """Whether the look has another control of `c`'s kind with its name."""
    return len(_same(c, obs)) > 1


def row_words(c: Control, obs: Observation) -> list:
    """The controls that tell `c` from its twins on that look; [] when nothing does."""
    return _own(c, _same(c, obs), obs)[0]


def rows(obs: Observation) -> dict[int, list]:
    """{ref: what its row says that its twins' rows don't} for each control that has twins and a row that tells it."""
    kinds: dict = {}
    for c in obs.controls:
        if not c.hidden and _name(c):
            kinds.setdefault((c.role, _name(c)), []).append(c)
    out, seen = {}, {}
    for same in kinds.values():
        for c in same if len(same) > 1 else ():
            own = _own(c, same, obs, seen)[0]
            if own:
                out[c.ref] = own
    return out


def _in_its_row(old: Control, planned: Observation, now: Observation) -> Optional[Control]:
    """`old`, one of several alike, on the newer look: the one with all of its row's own names. Rows that kept
    their words and changed only what changes by itself (a count, a time, "2 min ago") are still themselves while there
    are as many, in the same order, and each still says its own words. With nothing in the row to tell it by: the same
    place among as many."""
    was, are = _same(old, planned), _same(old, now)
    own, up = _own(old, was, planned)
    if not own:
        same = now.control(old.ref)
        return same if same in are and len(was) == len(are) else None
    hits = []
    for c in are:
        # beside it only by chance (a sidebar): it stayed where it was and the row moved
        stayed = {(x.role, _name(x), x.box) for x in _all(now)} if not up and c.box != old.box else set()
        names = {_name(x) for x in own if (x.role, _name(x), x.box) not in stayed}
        if names and _says(c, names, now, up):
            hits.append(c)
    if hits or len(was) != len(are):
        return hits[0] if len(hits) == 1 else None
    seen: dict = {}
    for t, c in zip(was, are):
        mine, level = _own(t, was, planned, seen)
        names = {_name(x) for x in mine}
        words = {n for n in names if not _TICKING.fullmatch(n)}
        if not (words and _says(c, words, now, level) or t is not old and names and _says(c, names, now, level)):
            return None
    return are[was.index(old)]


def still(old: Control, planned: Observation, now: Observation, same: Control) -> bool:
    """Whether `same`, with `old`'s number, kind and name on a newer look, is `old`: always when it is the only one."""
    if now is planned or (len(_same(old, planned)) == 1 and len(_same(old, now)) == 1):
        return True
    return _in_its_row(old, planned, now) is same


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
    if same:
        found = _in_its_row(old, planned, now)
        if found is not None:
            return None if found.secure else found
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
