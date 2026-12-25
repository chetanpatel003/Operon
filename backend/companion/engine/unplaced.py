"""The quick check on a press whose name Oculiz's words can't place (bug 122): in a task that sends, submits, orders or
pays, a button named "Küldés" (Hungarian for Send) may be the send. commits.unplaced says which names, tiers.unplaced
which press. Here: what the check is told, and which page a "no" was for.

The check can only add a card: a press Oculiz's own rules ask about never gets here. Names on the screen are data, one
short quoted line each, so none of them can add a line of its own. No control's value is ever sent."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlsplit

from ...same_name import visible
from ..autopilot.types import Command, CommandKind, Observation

RULE = "unplaced"
AROUND = 12  # controls told about beside the button
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]m)?\b", re.I)


def _line(text: str, most: int) -> str:
    return " ".join(visible(text or "").replace('"', "'").split())[:most]


def _page(where: str) -> str:
    """The address without its query (it can hold a token), or the app's name."""
    if "://" not in (where or ""):
        return where or ""
    u = urlsplit(where)
    return f"{u.hostname or ''}{u.path}"


def _gap(a, b) -> float:
    dx = max(a[0] - b[0] - b[2], b[0] - a[0] - a[2], 0)
    dy = max(a[1] - b[1] - b[3], b[1] - a[1] - a[3], 0)
    return dx * dx + dy * dy


def around(press, obs: Observation) -> list:
    """The named controls nearest the button, in the screen's order: by their places, else by the order listed."""
    all_ = list(obs.controls)
    at = next((i for i, c in enumerate(all_) if press.control is not None and c.ref == press.control.ref), None)
    others = [(i, c) for i, c in enumerate(all_) if i != at and (c.name or "").strip()]
    box = press.box
    if box and any(c.box for _i, c in others):
        near = sorted((x for x in others if x[1].box), key=lambda x: _gap(box, x[1].box))
    else:
        near = sorted(others, key=lambda x: abs(x[0] - (at if at is not None else len(all_))))
    return [c for _i, c in sorted(near[:AROUND], key=lambda x: x[0])]


def question(cmd: Command, press, obs: Observation, task: str) -> str:
    """The DATA of quick.PRESS."""
    how = f" (with the {cmd.key} key)" if cmd.kind == CommandKind.KEY else ""
    name = _line(press.name, 80)
    named = f'"{name}"' if name else "(no name)"
    rows = [f"TASK: {_line(task, 300)}", f"APP: {_line(_page(obs.where), 100)}", f"SCREEN: {_line(obs.title, 120)}",
            f'BUTTON: {_line(press.role, 20) or "button"} {named}{how}',
            "AROUND IT:"]
    return "\n".join(rows + [f'- {_line(c.role, 20)} "{_line(c.name, 60)}"' for c in around(press, obs)])


def page_key(press, obs: Observation) -> Optional[tuple]:
    """The same button on the same page or dialog, or None when that can't be told: then the check is asked again. Two
    steps of a checkout can share the address, the title and the button's name ("Weiter"), and only the last one orders,
    so everything the look names counts. A count or a time in the title, and clock times, don't."""
    others = [c for c in obs.controls if press.control is None or c.ref != press.control.ref]
    if not (obs.where or obs.title) or not (any((c.name or "").strip() for c in others) or (obs.data_text or "").strip()):
        return None
    where = urlsplit(obs.where)._replace(query="").geturl() if "://" in (obs.where or "") else obs.where or ""
    title = " ".join(re.sub(r"[\W\d_]+", " ", _CLOCK.sub(" ", visible(obs.title or ""))).split())
    names = tuple((c.role, _CLOCK.sub("", visible(c.name or ""))) for c in others)
    c = press.control  # two icons with no name on one page are two buttons
    which = tuple(str(p) for p in (c.fingerprint or {}).get("path") or ()) or c.ref if c is not None else None
    shown = hash((names, _CLOCK.sub("", obs.data_text or "")))
    return where, title, obs.window_id, press.role, press.name, which, shown
