"""A look with its controls' names as they can be read, for Autopilot's Check (bug 50).

A name can carry marks nobody sees ("\\u200eleave call", "Del\\u200bete", "New\\u200bdelete"), and a check that reads
such a name with them misses its words. Check judges each reading same_name knows and keeps the stricter answer. Cards
and drivers keep the look they were given, where every name is as it came."""

from __future__ import annotations

from dataclasses import replace

from ...same_name import readings, spaced, visible
from .types import Command, CommandKind, Control, Observation


def _path(c: Control) -> tuple:
    return tuple(str(p) for p in ((c.fingerprint or {}).get("path") or ()))


def _control(c: Control, read) -> Control:
    """The control with its name, and the names on the path above it, so read."""
    path = _path(c)
    if (c.name or "").isascii() and all(p.isascii() for p in path):
        return c
    fp = {**c.fingerprint, "path": [read(p) for p in path]} if path else c.fingerprint
    return replace(c, name=read(c.name), fingerprint=fp)


def ways(obs: Observation, command: Command) -> list:
    """[(look, label)]: the look and a point's label with the marks left out and, when that changes a name, with them
    read as gaps. The page's own text stays as it is: what is typed is compared with it letter for letter."""
    label = command.text if command.kind in (CommandKind.CLICK_AT, CommandKind.DRAG) else ""
    names = [label, obs.title, *(n for c in obs.controls for n in (c.name, *_path(c)))]
    reads = (visible, spaced) if any(len(readings(n)) > 1 for n in names) else (visible,)
    return [(replace(obs, controls=tuple(_control(c, r) for c in obs.controls), title=r(obs.title)),
             " ".join(r(label).split())) for r in reads]
