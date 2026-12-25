"""Never close more than was asked (bug 156; live, 25 Dec, eng-6b9fec7273: "close this tab and close the YouTube" closed
a third page nobody had named, because the look still had the closed video's title).

After a task's first close, each further one must be of something the user's own words name and that isn't closed yet.
Anything else goes back to the planner once with what is really in front: it presses again if that one was meant too, or
writes done. A request for "tabs" or "windows" is for several, so nothing is held back."""

from __future__ import annotations

import re
from typing import Iterable, Optional

from ...same_name import either, words
from ..autopilot.types import CommandKind
from ..commits import CLOSE_KEYS
from ..resolve import STOP

_CLOSES_TAB = re.compile(r"\s*close\s+tab\b", re.I)  # a browser's own button on a tab
_SEVERAL = re.compile(r"\b(?:tabs|windows)\b", re.I)


def closes(cmd, ctl) -> bool:
    if cmd.kind == CommandKind.KEY:
        return cmd.key in CLOSE_KEYS
    return cmd.kind == CommandKind.CLICK and ctl is not None and bool(either(_CLOSES_TAB.match, ctl.name))


class Closings:
    """What one task has closed."""

    def __init__(self) -> None:
        self.count, self._used, self._told = 0, set(), set()

    @staticmethod
    def _named(obs, said: str) -> set:
        shown = set(words(f"{obs.title or ''} {re.sub(r'^https?://', '', obs.where or '').split('/')[0]}"))
        return {w for w in words(said) if len(w) > 2 and w not in STOP} & shown

    def note(self, cmd, ctl, obs, said: Iterable[str], stale: bool) -> Optional[str]:
        """What to tell the planner instead of closing this one, or None to go on. `stale`: something was done since
        this look, so what is in front isn't known."""
        said = " ".join(said)
        if not self.count or not closes(cmd, ctl) or _SEVERAL.search(said):
            return None
        if stale:
            return "ONE IS CLOSED. This is a new look: check what is in front now before you close another."
        if self._named(obs, said) - self._used:
            return None
        page = (obs.where or "", obs.title or "")
        if page in self._told:
            return None  # it has seen what this is, and says it is meant too
        self._told.add(page)
        return (f'NOT CLOSED: "{(obs.title or "")[:120]}" ({(obs.where or "")[:120]}) is in front now, and '
                "the user's words don't name it. What was closed before is gone. If all they asked to close is closed, write done; press again only "
                "if they asked for this one too.")

    def closed(self, cmd, ctl, obs, said: Iterable[str]) -> None:
        if closes(cmd, ctl):
            self.count += 1
            self._used |= self._named(obs, " ".join(said))
