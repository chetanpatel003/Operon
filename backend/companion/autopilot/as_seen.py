"""A look with its controls' names as the user sees them, for the checks (bug 50).

A name can carry marks nobody sees ("\\u200eleave call", "Del\\u200bete"), and a check that reads such a name with them
misses its words. The checks take a look or a control through here; the marks are same_name.visible's to know. Cards
and drivers keep the look they were given, where every name is as it came."""

from __future__ import annotations

from dataclasses import replace
from typing import Optional

from ...same_name import visible
from .types import Control, Observation


def control(c: Optional[Control]) -> Optional[Control]:
    """The control with its name, and the names on the path above it, without invisible marks."""
    if c is None:
        return None
    path = (c.fingerprint or {}).get("path") or ()
    if (c.name or "").isascii() and all(str(p).isascii() for p in path):
        return c
    fp = {**c.fingerprint, "path": [visible(p) for p in path]} if path else c.fingerprint
    return replace(c, name=visible(c.name), fingerprint=fp)


def look(obs: Observation) -> Observation:
    """The look with every control's name and its title without invisible marks. The page's own text stays as it is:
    what is typed is compared with it letter for letter (a joiner is part of some words and emoji)."""
    return replace(obs, controls=tuple(control(c) for c in obs.controls), title=visible(obs.title))
