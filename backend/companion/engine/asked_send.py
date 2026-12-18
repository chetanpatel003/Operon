""""Send a hi to Chetan on WhatsApp": the user already said to send it, what to say and to whom. Asking "Send?" again
is the same question twice (the user's decision, 18 Dec 2026), so the last press goes ahead, but only when the screen
proves it is exactly that message. Every one of these is read from the screen or the user's own words by code:

  1. the words tell Oculiz to send (send, text, message, tell ...), and don't hold it back ("don't send", "draft")
  2. this press sends: a Send button, or Enter in the box the message was typed in
  3. the box holds one message, word for word out of the user's own words
  4. the open chat belongs to the person the words name
  5. the chat list never offered two different people of that name

Anything missing, unreadable or composed by the AI: the card asks, and it says what goes to whom. Only messages: paying,
deleting, posting and submitting are never covered here."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from ..autopilot.scope import said
from ..autopilot.types import Command, CommandKind, Control, Observation

_SAYS_SEND = re.compile(r"\b(?:send|text|message|msg|dm|ping|tell|reply|whats?app|bhej\w*|bol\s+d\w+|bata\s+d\w+)\b", re.I)
_HOLDS_BACK = re.compile(r"\b(?:don'?t|do\s+not|never|without)\s+(?:\w+\s+){0,2}(?:send|sending|text|message)\b|\bdraft\b|\b(?:mat|na)\s+bhej\w*"
                         r"|\bbefore\s+(?:you\s+)?send\w*|\b(?:ask|show|check\s+with)\s+me\b|\bconfirm\b", re.I)
_SEND = re.compile(r"^\W*send(?:\s+(?:message|now))?\W*$", re.I)
_BOXES = {"textbox", "textfield", "text field", "textarea", "edit", "document", "combobox"}
# how apps name the box of an open chat: "Type to Chetan Patel", "Type a message to ...", "Message Chetan", "Write to ..."
_BOX_TO = re.compile(r"^(?:type|write|send|enter)\b.*?\bto\s+(?P<a>.+)$|^message\s+(?P<b>.+)$", re.I)
_NOT_A_NAME = {"a", "an", "the", "to", "on", "in", "my", "me", "hi", "hey", "hello", "message", "chat", "group", "new", "type", "send",
               "whatsapp", "telegram", "slack", "teams", "messenger", "instagram", "signal"}
RULES = ("risky_name:send", "check:needs_confirm", "risk", "no_risk_score")


@dataclass(frozen=True)
class Message:
    text: str
    to: str


def _fold(s: str) -> str:
    return " ".join(re.findall(r"\w+", (s or "").casefold()))


def _box(obs: Observation, typed: list) -> Optional[tuple[Control, str]]:
    """The message box Oculiz typed in, still holding exactly that."""
    for e in reversed(typed):
        if e.result is False:
            return None
        hits = [c for c in obs.controls if c.role == e.role and c.name == e.name and not c.secure]
        if len(hits) == 1 and (hits[0].role or "").lower() in _BOXES and _fold(str(hits[0].value or "")) == _fold(e.want):
            return hits[0], e.want
    return None


_WINDOW_BUTTON = re.compile(r"^(?:minimi[sz]e|maximi[sz]e|restore|close)\b", re.I)
HEADER_H = 45  # the chat's own header: names this far below the top of its side of the window, never a message's sender


def _header(obs: Observation, box: Control, offered: frozenset) -> str:
    """The open chat's header, when it is exactly a name the chat list offered. A group's header is the group's name,
    and who wrote a message stands further down: neither counts."""
    if not box.box or not offered:
        return ""
    side = [c for c in obs.controls if c.box and c.box[0] >= box.box[0] - 150 and c.box[1] < box.box[1]
            and (c.name or "").strip() and not _WINDOW_BUTTON.match(c.name)]
    top = min((c.box[1] for c in side), default=0)
    hits = {_fold(c.name): c.name.strip() for c in side if c.box[1] <= top + HEADER_H and _fold(c.name) in offered}
    return next(iter(hits.values())) if len(hits) == 1 else ""


def peer(obs: Observation, box: Control, offered: frozenset = frozenset()) -> str:
    """Whose chat is open, as the app itself says it: the message box's own name, else the one heading above it, else
    the chat's header when it is a name from the chat list."""
    m = _BOX_TO.match((box.name or "").strip())
    if m:
        name = (m.group("a") or m.group("b") or "").strip(" .…")
        if _fold(name) and _fold(name) not in _NOT_A_NAME:
            return name
    heads = {c.name.strip() for c in obs.controls if (c.role or "").lower() == "heading" and (c.name or "").strip()
             and c.box and box.box and c.box[1] < box.box[1] and c.box[0] >= box.box[0] - 120}
    return heads.pop() if len(heads) == 1 else _header(obs, box, offered)


def named_in(words: str, person: str, text: str) -> bool:
    """The user's words name this person: the whole name, or its first word ("chetan" for "Chetan Patel"); a word that
    is only part of the message itself doesn't count."""
    rest = re.sub(re.escape(text), " ", words, count=1, flags=re.I) if text else words
    full = _fold(person)
    first = full.split(" ")[0] if full else ""
    return bool(first) and first not in _NOT_A_NAME and len(first) > 1 and (said(full, rest) or said(first, rest))


def reading(cmd: Command, ctl: Optional[Control], obs: Observation, typed: list,
            offered: frozenset = frozenset()) -> Optional[Message]:
    """The message this press sends, read off the screen; None when the press isn't a send or it can't be read."""
    found = _box(obs, typed)
    if found is None:
        return None
    box, text = found
    press = cmd.kind == CommandKind.CLICK and ctl is not None and _SEND.match(ctl.name or "") and cmd.count == 1 and cmd.button == "left"
    enter = cmd.kind == CommandKind.KEY and cmd.key == "Enter" and "focused" in box.state
    return Message(text, peer(obs, box, offered)) if press or enter else None


def asked(words: str, msg: Message, people: frozenset = frozenset()) -> bool:
    """The user's own words are the yes to exactly this message. `people`: the chats of that name the list offered."""
    if not _SAYS_SEND.search(words) or _HOLDS_BACK.search(words):
        return False
    if not msg.to or not said(msg.text, words) or not named_in(words, msg.to, msg.text):
        return False
    first = _fold(msg.to).split(" ")[0]
    rivals = {p for p in people if p.split(" ")[0] == first and not (_fold(msg.to).startswith(p) or p.startswith(_fold(msg.to)))}
    return not rivals or said(_fold(msg.to), words)


def card(msg: Message) -> str:
    short = msg.text if len(msg.text) <= 120 else msg.text[:117] + "..."
    return f'Send "{short}" to {msg.to}?' if msg.to else f'Send "{short}"?'


_ROWS = {"listitem", "row", "option", "dataitem", "gridcell", "treeitem"}


def people(obs: Observation, words: str) -> set:
    """The chats in view whose name starts with a name in the user's words (folded, at most four words: rows carry the
    last message and the time after the name, so the name ends at the first line or comma when there is one)."""
    out = set()
    for c in obs.controls:
        if (c.role or "").lower() not in _ROWS:
            continue
        name = _fold(re.split(r"[\n,]|\s{2,}", c.name or "")[0])
        first = name.split(" ")[0] if name else ""
        if len(first) > 2 and first not in _NOT_A_NAME and len(name.split()) <= 4 and said(first, words):
            out.add(name)
    return out
