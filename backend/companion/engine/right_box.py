"""Words meant to find someone never go into the message box of another person's chat (bug 152). Live, 25 Dec: "send a
message to <a>": the planner searched for the name, found nobody, and typed it into the open chat's box, twice;
that chat was <b>'s. Read by code from the request, what this task searched for, and the screen. No card: nothing is
sent here, the planner is told to search. And a command it objects to on its own line doesn't run (aside)."""

from __future__ import annotations

from typing import Optional

from ...same_name import fold
from ..autopilot import translator
from ..autopilot.types import Command, CommandKind, Control, Observation
from . import asked_send

WORDS = (CommandKind.DONE, CommandKind.SAY, CommandKind.ASK)  # for the user: nothing is done on the screen


def _box_of_a_chat(box: Control) -> bool:
    from .. import commits

    name = (box.name or "").strip()
    return (box.role or "").lower() in asked_send._BOXES and not box.secure and not asked_send._SEARCH.match(name) \
        and (commits.enter_in(name) == commits.SENDS or bool(asked_send._BOX_TO.match(name)))


def sought(request: str) -> set[str]:
    """Whom the request sends something to, by code ("send a hi to Tarun Mehra": the whole name and its first word)."""
    from ..scope import _SEND_TO_PERSON

    names = {fold(m.group(1).strip(" .,")) for m in _SEND_TO_PERSON.finditer(request or "")}
    return {n for name in names if name for n in (name, name.split(" ")[0])}


def not_here(cmd: Command, box: Optional[Control], obs: Optional[Observation], request: str, searched: set,
             offered: frozenset = frozenset()) -> str:
    """What to tell the planner when this types a name it is looking for into someone else's chat; "" when it doesn't.
    searched: what this task typed into search boxes. In the chat of someone the request names, it may be a message."""
    if cmd.kind != CommandKind.TYPE or box is None or obs is None or not _box_of_a_chat(box):
        return ""
    text = fold(cmd.text or "").strip(" .,")
    if not text or text not in sought(request) | searched:
        return ""
    whose = asked_send.peer(obs, box, offered)
    if whose and asked_send.named_in(request, whose, ""):
        return ""
    chat = f'the open chat, "{whose[:40]}"' if whose else "the chat that is open"
    return (f'"{cmd.text[:40]}" WAS NOT TYPED: "{(box.name or "")[:40]}" writes a message to {chat}, and that name is '
            "someone to find. Type it into the app's own search, then click THEIR row. If nobody by that name is "
            "there, ask the user.")


def aside(line: str) -> str:
    """The command of a line that goes on with words of the planner's own ('click @2 "Message" — no, that is the wrong
    box'), else "". In both such lines in the logs it was talking itself out of the command, which had run by then."""
    head = translator.without_aside(line)
    got = translator.translate(head).command if head else None
    return head if got is not None and got.kind not in WORDS else ""
