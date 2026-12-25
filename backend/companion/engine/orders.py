"""Bug 130: Enter in a checkout's ordinary box ("City", "Name", a coupon) can place the order: it presses the form's own
button. A look doesn't say which form a button is in, so the engine asks the quick check (quick.ORDERS) before an Enter in
a task that orders or pays, or beside a button that does. Here: what the check is told, and the cards.

Names on the screen are data, one short quoted line each. No box's value is ever sent, and a card number's, a code's or a
password's box is told about only as a private box."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Optional

from .. import commits
from ..autopilot.types import Observation
from . import asked_send
from .unplaced import _line, _page, around

RULE = "enter_orders"
PRIVATE = "a private box"


def _name(control) -> str:
    return f"({PRIVATE})" if control.secure else f'"{_line(control.name, 60)}"'


def beside(obs: Observation) -> str:
    """The lines about the page: its buttons that order or pay, and the controls nearest the box with the keyboard."""
    box = asked_send.cursor_box(obs)
    near = around(SimpleNamespace(control=box, box=box.box if box is not None else None), obs)
    pays = ", ".join(f'"{_line(n, 60)}"' for n in commits.order_buttons(obs)[:5])
    return "\n".join([f"BUTTONS THAT ORDER OR PAY: {pays or 'none seen'}", "AROUND IT:"]
                     + [f"- {_line(c.role, 20)} {_name(c)}" for c in near])


def question(key: str, name: str, page: str, obs: Observation, task: str) -> str:
    """The DATA of quick.ORDERS. `name`: the box's, "" when it has none, PRIVATE for one whose name isn't said."""
    field = f"({name})" if name == PRIVATE else f'"{_line(name, 80)}"' if name else "(no name)"
    return "\n".join([f"TASK: {_line(task, 300)}", f"PAGE: {_line(_page(page or obs.where), 100)}",
                      f"SCREEN: {_line(obs.title, 120)}", f"KEY: {key}", f"FIELD: {field}", beside(obs)])


def doubt_card(key: str, name: str, pays: bool = True) -> str:
    where = f" in {PRIVATE}" if name == PRIVATE else f' in "{_line(name, 40)}"' if name else ""
    return f"Press {key}{where}? It may {'place the order' if pays else 'send this form with your details'}."


def place(name: str, page: str, obs: Optional[Observation]) -> tuple:
    """The box and page an order's Enter went to: while they are the same, the page may still be loading."""
    return name, _page(page or getattr(obs, "where", "") or "")
