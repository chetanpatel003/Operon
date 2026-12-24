"""Did the typed words go in? One way to read typing back (bug 6).

The keys go to the element that has the cursor, so that element is asked, by its own reference. The place the box had
before the typing says nothing: a box widens or moves once it has the cursor, and a list of suggestions opens over it
(live, 24 Dec: the address bar held the words, the read at its old place didn't, and the value was then set there).

`cursor(P, target, ours)` says where the cursor is, compared with the box that was meant:
    HERE       in it: `held` is that box itself, `held.info["value"]` its text (None: it doesn't say)
    ELSEWHERE  in another text box
    NO_BOX     on something that isn't a text box
    UNKNOWN    this computer or app can't say
Never a private field. Nothing here is stored or traced.
"""

from __future__ import annotations

import re
from typing import Optional

HERE, ELSEWHERE, NO_BOX, UNKNOWN = "here", "elsewhere", "no_box", "unknown"
TEXT_KINDS = ("edit", "combobox")


def letters(s) -> str:
    return re.sub(r"[\W_]+", "", str(s)).casefold()


def has_words(now, text: str) -> bool:
    """`now`, a box's value, holds `text`: spacing, case and punctuation aside (a box may format a phone number, or
    finish the words itself)."""
    want = letters(text)
    return want in letters(now) if want else " ".join(text.split()) in " ".join(str(now).split())


def overlaps(a, b, share: float = 0.5) -> bool:
    """Two rects (x, y, w, h) overlap by at least `share` of the smaller one."""
    if not a or not b or len(a) != 4 or len(b) != 4:
        return False
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    small = min(a[2] * a[3], b[2] * b[3])
    return small > 0 and w > 0 and h > 0 and w * h >= share * small


def same_box(info: dict, box: Optional[dict]) -> bool:
    """The element is this box: in its place, or of its kind with its name."""
    if not box:
        return False
    a, b = (" ".join(str(d.get("name") or "").split()).casefold() for d in (info, box))
    return overlaps(info.get("rect"), box.get("rect")) or bool(a and a == b and info.get("kind") == box.get("kind"))


def cursor(P, target: Optional[dict], ours=None) -> tuple:
    """(HERE, ELSEWHERE, NO_BOX or UNKNOWN, the element with the cursor or None). target: the box that was meant (None:
    wherever the cursor is); ours: the element that had the cursor when the keys were sent."""
    get = getattr(P, "hold_focused", None)
    try:
        held = get() if get is not None else None
    except Exception:
        held = None
    if held is None:
        return UNKNOWN, None
    if held.info.get("password"):
        return NO_BOX, None
    if not (held.info.get("kind") in TEXT_KINDS or held.info.get("editable")):
        return NO_BOX, held
    if target is None or same_box(held.info, target) or (ours is not None and same_box(held.info, ours.info)):
        return HERE, held
    return ELSEWHERE, held


def value_on(P, held) -> Optional[str]:
    """What this element holds now, wherever it is; None when it doesn't say, or is gone."""
    try:
        return P.value_on(held)
    except Exception:
        return None
