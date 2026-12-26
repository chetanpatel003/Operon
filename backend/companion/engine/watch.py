"""Check: what a press did, decided in one place from what is seen after it.

    changed    the screen reacted: done. The planner goes on from the look that shows it
    silent     the press arrived and nothing on the screen changed
    elsewhere  macOS took the press to another window than the task's, and the task's shows nothing clear (another
               address or title, or a change at the target): it may have done something there, so it is never called
               unsent. A press that sends, submits, orders or pays is never "changed" then, whatever the page shows
    unknown    nothing changed, and nothing says where the press went (no receipt: an older shell, Windows); or the
               screen can't be read

`Mark` is the screen a press was chosen from. A second reading just before the press (the ring's time) shows what moves
by itself, a clock or a carousel: those places are left out of the comparison. Pure: no reading, no waiting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from ..autopilot.types import Control, Observation

CHANGED, SILENT, ELSEWHERE, UNKNOWN = "changed", "silent", "elsewhere", "unknown"

POLL_S = 0.2       # between two readings while nothing has changed yet
FIRST_S = 1.5      # how long a press has to show a first sign
QUIET_S = 8.0      # how long a page that has begun to change is given to settle
SETTLED = 0.9      # settled: the address and title hold, and this much of the page is as at the reading before
SAME_PRESS = 2     # the same press, with nothing seen from it, is made at most this often
NEAR = 150         # points around the target: a change there is taken to be the press's own
MOST = 300         # controls compared

STATES = {SILENT: "pressed, but nothing on the screen changed", ELSEWHERE: "the press landed in another window",
          UNKNOWN: "pressed, but whether it did anything can't be told"}
NOTES = {
    SILENT: "{what} WAS PRESSED, BUT NOTHING ON THE SCREEN CHANGED after it: the same controls, the same page. Do not "
            "count it as done. If this screen shows its step is done all the same, go on; if it may still be working, "
            "wait_for what should appear; else do it another way. Pressed once more it may go twice: never do that with "
            "something that sends, orders, books or pays.",
    ELSEWHERE: "{what}: THE PRESS LANDED IN ANOTHER WINDOW that was over it, not in the one you are working in, and may "
               "have done something there. Do not count it as done, and do not say nothing happened. Look at what is on "
               "the screen now and go on from that.",
    UNKNOWN: "{what} WAS PRESSED, BUT I CAN'T TELL IF IT DID ANYTHING: nothing on the screen shows that it did. Do not "
             "count it as done. If this screen shows its step is done all the same, go on; else do it another way. Never press "
             "again something that sends, orders, books or pays.",
}


def _slots(controls: Iterable[Control]) -> dict:
    """What is at each place on the screen; by its turn in the list where places aren't known. Not where the keyboard
    is: a press puts it on its target at once, which shows that the press arrived, not that the page did anything."""
    out: dict = {}
    for i, c in enumerate(list(controls)[:MOST]):
        at = tuple(int(v) for v in c.box[:2]) if c.box else ("n", i)
        out[at] = out.get(at, ()) + ((c.role, c.name, c.value, tuple(sorted(c.state - {"focused"}))),)
    return out


def _differing(a: dict, b: dict) -> set:
    return {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


@dataclass(frozen=True)
class Mark:
    look: Observation
    moving: frozenset = frozenset()  # the places that changed by themselves before the press
    second: tuple = ()  # the controls of that second reading, to compare with one made the same way after the press

    def also(self, controls: Optional[Iterable[Control]]) -> "Mark":
        """With a second reading of the same window, made before the press. Only a place both have counts: the two
        readings don't list quite the same controls."""
        was, now = _slots(self.look.controls), _slots(controls or ())
        return Mark(self.look, frozenset(k for k in was.keys() & now.keys() if was[k] != now[k]), tuple(controls or ()))

    def shows_sign(self, controls: Iterable[Control]) -> bool:
        """Anything else there than at the second reading, before the press."""
        now = _slots(controls)
        return bool(self.second and now and _differing(_slots(self.second), now) - self.moving)

    def shows_change(self, now: Observation, picture_changed=None) -> Optional[bool]:
        """Is `now` another screen than the one marked? None when it can't be told (a look with nothing in it).
        `picture_changed(before, now)` compares two pictures, when both looks have one."""
        was = self.look
        if not now.controls and now.image is None:
            return None
        if (was.title, was.where) != (now.title, now.where):
            return True
        if _differing(_slots(was.controls), _slots(now.controls)) - self.moving:
            return True
        if not self.moving and not was.controls and was.data_text != now.data_text:
            return True
        if was.image is None or now.image is None or picture_changed is None:
            return False if now.controls else None
        return bool(picture_changed(was.image, now.image)) if not self.moving else False


def clear_change(mark: Mark, now: Observation, target: Optional[tuple]) -> bool:
    """A change that is surely about this press: another address or title, or one at the target or near it that wasn't
    going on before. `target`: its box; unknown, only the address and title count."""
    if moved_on(mark.look, now):
        return True
    if not target:
        return False
    x, y, w, h = target
    places = _differing(_slots(mark.look.controls), _slots(now.controls)) - mark.moving
    return any(p[0] != "n" and x - NEAR <= p[0] <= x + w + NEAR and y - NEAR <= p[1] <= y + h + NEAR for p in places)


def moved_on(was: Observation, now: Observation) -> bool:
    """Another page than before the press, so one that may still be loading; not a change within the page."""
    return (was.title, was.where) != (now.title, now.where)


def settled(last: Observation, now: Observation) -> bool:
    """Two readings of a page that agree well enough: something on it may go on moving for ever."""
    if moved_on(last, now) or not now.controls:
        return False
    a, b = _slots(last.controls), _slots(now.controls)
    return len(_differing(a, b)) <= (1 - SETTLED) * max(len(a.keys() | b.keys()), 1)


SAME_AFTER_SCROLL = ("THE SCROLL SHOWS NOTHING NEW: everything listed is where it was. The page may be at its end, or what "
                     "moved isn't listed. Don't scroll the same way again; go on another way, or say what you can't see.")


def result(seen: Optional[bool], landed: Optional[str], clear: bool = False, commits: bool = False) -> str:
    """`seen`: shows_change's answer; `landed`: whose window took the press (click_record.codes "down"); `clear`:
    clear_change's; `commits`: a press that sends, submits, orders or pays."""
    if landed in ("other", "oculiz"):
        return ELSEWHERE if not (seen and clear) else UNKNOWN if commits else CHANGED
    if seen:
        return CHANGED
    if seen is None:
        return UNKNOWN  # the screen couldn't be read
    return SILENT if landed in ("task", "task_app") else UNKNOWN
