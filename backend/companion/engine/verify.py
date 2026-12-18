"""Done means done (architecture item 2, 18 Dec 2026): what Oculiz does leaves something the real screen can confirm.

Each action adds an expectation the next look reads back in code, with no model:

    type @ref "text"      that field now holds the text (spaces, case and punctuation aside)
    select @ref "option"  that field now shows the option
    open url "…"          the browser is on that site (when the lane knows the page's address)
    open app "…"          that app is in front

A check gives True (seen), False (seen otherwise: the field holds something else) or None (can't tell: the field is
gone, or its value isn't readable). Only a False is evidence. It goes to the planner at once ("CHECK FAILED: ..."),
and a done is refused while one stands, until a later action on the same control is seen to hold. Each expectation is
read once, at the look right after its action: after that the user's flow may rightly change it (a search box clears
when Enter sends it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

from ..autopilot.types import CommandKind

SHOWN = 32  # characters of a box's text a look carries (uia.py, ax.py)
_NORM = re.compile(r"[\W_]+", re.U)


def _norm(s: str) -> str:
    return _NORM.sub("", (s or "").lower())


def _site(url: str) -> str:
    """The site's own name: 'google' for https://www.google.co.in/search, '' when there isn't one."""
    host = (urlparse(url if "://" in url else f"https://{url}").hostname or "").lower()
    parts = [p for p in host.split(".") if p and p != "www"]
    if not parts:
        return ""
    # the label before the public suffix (co.in, com, org, ...): the longest label that isn't a known suffix part
    tail = {"com", "co", "org", "net", "in", "uk", "io", "ai", "gov", "edu", "app", "dev"}
    named = [p for p in parts if p not in tail]
    return named[-1] if named else parts[0]


@dataclass
class Expect:
    kind: str                  # typed | selected | site | app
    what: str                  # in words, for the planner
    want: str
    role: str = ""
    name: str = ""
    last: str = ""             # what the screen showed instead
    result: Optional[bool] = field(default=None)

    def check(self, obs) -> Optional[bool]:
        if self.kind in ("typed", "selected"):
            w = _norm(self.want)
            hits = [c for c in getattr(obs, "controls", ()) or ()
                    if c.role == self.role and c.name == self.name and not getattr(c, "secure", False)]
            if not w or len(hits) != 1 or hits[0].value is None:
                return None
            self.last = str(hits[0].value)
            seen = _norm(self.last)
            if w not in seen and len(self.last) >= SHOWN:
                # 19 Dec: a look carries only the start of a box's text. Longer text was then read as "not typed", and
                # would have been typed again. Its start is there: it went in; something else there: can't be told here.
                return True if seen and w.startswith(seen) else None
            return w in seen
        if self.kind == "site":
            where = str(getattr(obs, "where", "") or "")
            if not where.lower().startswith(("http://", "https://")):
                return None  # the desktop lane names the app, not the page
            self.last = where
            return _site(self.want) == _site(where) if _site(self.want) else None
        if self.kind == "app":
            seen = _norm(f"{getattr(obs, 'where', '') or ''} {getattr(obs, 'title', '') or ''}")
            return True if _norm(self.want) and _norm(self.want) in seen else None
        return None


class Ledger:
    """The expectations of one task, in order."""

    def __init__(self) -> None:
        self.items: list[Expect] = []
        self._fresh: list[Expect] = []

    def note(self, cmd, ctl) -> Optional[Expect]:
        """After an action that worked: what the next look should show."""
        k = cmd.kind
        e: Optional[Expect] = None
        if k in (CommandKind.TYPE, CommandKind.SELECT) and ctl is not None and cmd.text and not getattr(ctl, "secure", False):
            kind = "typed" if k == CommandKind.TYPE else "selected"
            label = ctl.name or ctl.role
            e = Expect(kind, f'{"typed" if kind == "typed" else "chose"} "{cmd.text[:60]}" in "{label[:60]}"',
                       cmd.text, ctl.role, ctl.name)
            # a newer action on the same control replaces what was expected of it
            self.items = [x for x in self.items if not (x.role == ctl.role and x.name == ctl.name)]
        elif k == CommandKind.OPEN_URL and cmd.url:
            e = Expect("site", f"opened {cmd.url[:80]}", cmd.url)
        elif k == CommandKind.OPEN_APP and cmd.app:
            e = Expect("app", f"opened {cmd.app[:60]}", cmd.app)
        if e is not None:
            self.items.append(e)
            self._fresh.append(e)
        return e

    def review(self, obs) -> list[str]:
        """Reads the expectations made since the last look against this look; the failures, in words."""
        out = []
        for e in self._fresh:
            e.result = e.check(obs)
            if e.result is False:
                shown = f'it shows "{e.last[:80]}"' if e.kind != "site" else f"the page is {e.last[:100]}"
                out.append(f"CHECK FAILED: you {e.what}, but {shown}. Fix it before writing done.")
        self._fresh = []
        return out

    def pending(self) -> bool:
        return bool(self._fresh)

    def failed(self) -> list[Expect]:
        """The expectations seen to fail and not put right since."""
        return [e for e in self.items if e.result is False]

    def counts(self) -> dict:
        return {"seen": sum(e.result is True for e in self.items), "failed": len(self.failed()),
                "unknown": sum(e.result is None for e in self.items)}
