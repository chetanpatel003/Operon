""""Send a hi to Chetan on WhatsApp": the user already said to send it, what to say and to whom. Asking "Send?" again
is the same question twice (the user's decision, 18 Dec 2026), so the last press goes ahead, but only when the screen
proves it is exactly that message. Every one of these is read from the screen or the user's own words by code:

  1. the words tell Oculiz to send (send, text, message, tell ...), and don't hold it back ("don't send", "draft")
  2. this press sends: a Send button, or Enter in the box the message was typed in. For a Send button the box is the one
     Oculiz typed in, or else the one beside the button (the words were there already, from a request that was stopped)
  3. the box holds one message, word for word out of the user's own words
  4. the open chat belongs to the person the words name
  5. the chat list never offered two different people of that name

Anything missing, unreadable or composed by the AI: the card asks, and it says what goes to whom. Only messages: paying,
deleting, posting and submitting are never covered here."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from ...same_name import readings, visible, words as name_words
from ..autopilot import keys
from ..autopilot.scope import said, seen
from ..autopilot.types import Command, CommandKind, Control, Observation
from . import clip

_SAYS_SEND = re.compile(r"\b(?:send|text|message|msg|dm|ping|tell|reply|whats?app|bhej\w*|bol\s+d\w+|bata\s+d\w+)\b", re.I)
_HOLDS_BACK = re.compile(r"\b(?:don'?t|do\s+not|never|without)\s+(?:\w+\s+){0,2}(?:send|sending|text|message)\b|\bdraft\b|\b(?:mat|na)\s+bhej\w*"
                         r"|\bbefore\s+(?:you\s+)?send\w*|\b(?:ask|show|check\s+with)\s+me\b|\bconfirm\b", re.I)
_SEND = re.compile(r"^\W*send(?:\s+(?:message|now))?\W*$", re.I)
_BOXES = {"textbox", "textfield", "text field", "textarea", "edit", "document", "combobox"}
# how apps name the box of an open chat: "Type to Chetan Patel", "Type a message to ...", "Message Chetan", "Write to ..."
_BOX_TO = re.compile(r"^(?:type|write|send|enter)\b.*?\bto\s+(?P<a>.+)$|^message\s+(?P<b>.+)$", re.I)
_NOT_A_NAME = {"a", "an", "the", "to", "on", "in", "my", "me", "hi", "hey", "hello", "message", "chat", "group", "new", "type", "send",
               "whatsapp", "telegram", "slack", "teams", "messenger", "instagram", "signal"}
_GROUP = re.compile(r"^\w+ s |\b(?:groups?|grp|family|team|friends|community|official)\b")
RULES = ("risky_name:send", "check:needs_confirm", "risk", "no_risk_score", "commit:send")


@dataclass(frozen=True)
class Message:
    text: str
    to: str
    pasted: bool = False  # something was pasted into the box too, and the box can't be read back to show it
    read: bool = True  # the text was read off the box; False: it is only what Oculiz typed, and the card says so
    own: bool = True  # the box holds exactly what Oculiz typed this task; else it is only shown, never the yes


def _fold(s: str) -> str:
    return " ".join(re.findall(r"\w+", visible(s).casefold()))


def _spelt(s: str) -> str:
    """_fold() with the vowel signs of other scripts, which are no \\w: it reads "रमेश" and "रमा" as "रम श" and "रम"
    (bug 140). The same as _fold() for Latin names. A yes needs both readings to agree, a doubt needs only one."""
    out = []
    for part in visible(s).casefold().split():
        ws = name_words(part)
        out.append(_fold(part) if "".join(ws).isascii() else " ".join(ws))
    return " ".join(w for w in out if w)


_READINGS = (_fold, _spelt)


def _same(a: str, b: str) -> bool:
    return all(f(a) == f(b) for f in _READINGS)


@dataclass(frozen=True)
class Typed:
    """What Oculiz typed last, and the box as it was before: WhatsApp's box is called "Type a message to Chetan" only
    while it is empty. Forgotten as soon as anything else is done (engine/loop)."""
    text: str
    ctl: Control

    @property
    def search(self) -> bool:
        """Enter in this box never sends: a search box, or any box commits.py says sends nothing (an address bar,
        a subject, To/Cc, a file name), or what was typed is a web address. Live, 23 Dec: typing
        "httpbin.org/forms/post" in Edge's "Address and search bar" and pressing Enter asked 'Send ... on Edge?'."""
        from .. import commits

        name = (self.ctl.name or "").strip()
        return (self.ctl.role or "").lower() in ("searchbox", "search field") or bool(_SEARCH.match(name)) \
            or bool(commits._NOT_SEND_FIELD.search(name)) or commits.looks_like_address(self.text or "")


    @property
    def goes(self) -> bool:
        """A search box, or one that goes somewhere (an address bar, a file name, a box with a web address typed)."""
        from .. import commits

        name = visible(self.ctl.name or "").strip()
        return (self.ctl.role or "").lower() in ("searchbox", "search field") or bool(_SEARCH.match(name)) \
            or bool(commits._GOES.search(name)) or commits.looks_like_address(self.text or "")


_SEARCH = re.compile(r"^(?:search|find|filter|look\s+up)\b", re.I)


PAGE_H = 200  # a box this tall is a page to write on: Enter there starts a new line
_FIND_OR_GO = re.compile(r"\b(?:search|find|filter|look\s+up|address|url|go\s+to|file\s*name|name\s+box)\b", re.I)


@dataclass(frozen=True)
class Wrote:
    """Words the AI wrote itself that now stand in a box (`ctl` None: typed where the cursor was)."""
    text: str
    ctl: Optional[Control] = None


def sends_unseen(cmd: Command, wrote: Optional[Wrote], app: str) -> bool:
    """Enter with the AI's own words in a box: in a chat that sends them, so the user sees them first, whatever a model
    makes of the risk and whether or not the box has a name. Not in a document or a sheet, and not in a search or
    address box."""
    if wrote is None or cmd.kind != CommandKind.KEY or cmd.key not in keys.SEND_KEYS or keys.is_editor(app):
        return False
    c = wrote.ctl
    return c is None or not ((c.box and c.box[3] >= PAGE_H) or (c.role or "").lower() in ("searchbox", "search field")
                             or _FIND_OR_GO.search(c.name or ""))


def reaches(name: str, page: str = "", key: str = "Enter") -> Optional[bool]:
    """Whether Enter in this box gives its words to other people, as far as its own name (and its page's address) says:
    True (a chat's or a comment's box), False (a search, an address bar, a prompt to an AI, a new line in an email),
    None (it doesn't say: an unnamed box, "Post code", or a form's own field, where Enter may send the form in)."""
    from .. import commits

    if commits.ai_prompt(name, page):
        return False
    box = commits.enter_in(name)
    if box == commits.NEW_LINE:
        return key != "Enter"
    if box == commits.SENDS or box and key != "Enter":
        return True
    if box == commits.UNSURE:
        return None
    return False if commits._GOES.search(name or "") else None


_AFTER_WORD = re.compile(r"^\W*(?:message|chat|reply|comment|post|dm|send)\s+(?P<who>\w.*)$", re.I)


def to_someone(name: str, words: str, obs: Optional[Observation]) -> bool:
    """"Message Sam", when Sam is who the user's words name, or what the window or a heading here is called: a chat's
    box, and no check is needed to say so. "Message type" is nobody's name. The box's own name, said in the request or
    shown as a heading ("put 411001 in the Post Code box"), is no sign of it."""
    m = _AFTER_WORD.match(visible(name or ""))
    if m is None or m.group("who")[0].islower():
        return False
    heads = [c.name or "" for c in obs.controls if (c.role or "").lower() == "heading"] if obs else []
    shown = [obs.title or "", *heads] if obs else []
    # by either reading: a yes here means the card asks
    return any(_named(t, m.group("who"), m.group(0).strip(), f) for t in (words or "", *shown) for f in _READINGS)


def searches(cmd: Command, typed: Optional[Typed]) -> bool:
    """Enter right after typing in a search box or a web address: it searches or goes there, and never sends. Not in an
    "Email address" or a "Subject": those are a form's own boxes too, and Enter there can send the form or order (130)."""
    return cmd.kind == CommandKind.KEY and cmd.key == "Enter" and typed is not None and typed.goes


def _box(obs: Observation, typed: Optional[Typed]) -> Optional[Control]:
    """The message box Oculiz just typed in, still holding exactly that (the same box: its place, not its name)."""
    if typed is None or typed.search or typed.ctl.secure or (typed.ctl.role or "").lower() not in _BOXES:
        return None

    def same(c: Control) -> bool:
        if c.role != typed.ctl.role or c.secure:
            return False
        if c.box and typed.ctl.box:
            (x, y, w, h), (x2, y2, w2, h2) = c.box, typed.ctl.box
            return x < x2 + w2 and x2 < x + w and y < y2 + h2 + 12 and y2 < y + h + 12
        return c.name == typed.ctl.name

    hits = [c for c in obs.controls if same(c)]
    # the typed words stand in it (a link pasted first, live 23 Dec, makes it hold more: the card shows all of it);
    # a box that can't be read back (value None) is taken by its place, and the card names only what is known
    return hits[0] if len(hits) == 1 and (hits[0].value is None or all(
        f(typed.text) in f(str(hits[0].value)) for f in _READINGS)) else None


def _focused(obs: Observation) -> Optional[Control]:
    """The one text box with the cursor in it and words in it, not a search or an address box: where Enter sends from
    when the words were typed or pasted at the cursor (no box named)."""
    hits = [c for c in obs.controls if (c.role or "").lower() in _BOXES and not c.secure and "focused" in (c.state or ())
            and (c.value is None or _fold(str(c.value))) and not _SEARCH.match((c.name or "").strip())
            and not _FIND_OR_GO.search(c.name or "")]
    return hits[0] if len(hits) == 1 else None


def cursor_box(obs: Optional[Observation]) -> Optional[Control]:
    """The one text box the cursor is in (empty or not), where typing with no box named lands."""
    if obs is None:
        return None
    hits = [c for c in obs.controls if (c.role or "").lower() in _BOXES and not c.secure and "focused" in (c.state or ())]
    return hits[0] if len(hits) == 1 else None


PASTE_KEYS = frozenset({"ctrl+v", "cmd+v", "shift+insert"})


def pastes(cmd: Command) -> bool:
    return cmd.kind == CommandKind.KEY and (cmd.key or "").lower() in PASTE_KEYS


def sends(cmd: Command, ctl: Optional[Control]) -> bool:
    """A press that sends what's in the box: Enter, or a Send button."""
    if cmd.kind == CommandKind.KEY:
        return cmd.key in keys.SEND_KEYS
    return cmd.kind == CommandKind.CLICK and ctl is not None and bool(_SEND.match(ctl.name or ""))


def joined(cmd: Command, last: str) -> tuple[Command, Optional[Command]]:
    """Words and a paste in the same box run together with no space between ("check this book outhttps://...", live
    23 Dec: the link no longer opened in WhatsApp). `last`: what went into the box just before ("paste", or the typed
    text). Returns the command to run, and a space to type before it (a paste right after words), or None."""
    from dataclasses import replace as _r

    if cmd.kind == CommandKind.TYPE and last == "paste" and cmd.text and not cmd.text[:1].isspace():
        return _r(cmd, text=" " + cmd.text), None
    if pastes(cmd) and last and last != "paste" and not last[-1:].isspace():
        return cmd, Command(CommandKind.TYPE, text=" ")
    return cmd, None


def _words(box: Control) -> str:
    return " ".join(str(box.value or "").split())


def _beside(obs: Observation, send: Control) -> Optional[Control]:
    """The one text box on the Send button's own row, to its left, with words in it."""
    if not send.box:
        return None
    (sx, sy, _, sh) = send.box
    hits = [c for c in obs.controls if (c.role or "").lower() in _BOXES and not c.secure and c.box and c.box[0] < sx
            and c.box[1] < sy + sh and sy < c.box[1] + c.box[3] and not _SEARCH.match((c.name or "").strip())]
    return hits[0] if len(hits) == 1 and _fold(str(hits[0].value or "")) else None


_WINDOW_BUTTON = re.compile(r"^(?:minimi[sz]e|maximi[sz]e|restore|close)\b", re.I)
HEADER_H = 45  # the chat's own header: names this far below the top of its side of the window, never a message's sender


def _is(row: str, name: str) -> bool:
    """A list row is this person's: rows carry the time and the last message after the name. A name with no letters
    ("❤️") is nobody's."""
    return bool(_fold(name)) and all((f(row) + " ").startswith(f(name) + " ") for f in _READINGS)


def _header(obs: Observation, box: Control, offered: frozenset) -> str:
    """The open chat's header, when it is exactly a name the chat list offered. A group's header is the group's name,
    and who wrote a message stands further down: neither counts."""
    if not box.box or not offered:
        return ""
    side = [c for c in obs.controls if c.box and c.box[0] >= box.box[0] - 150 and c.box[1] < box.box[1]
            and (c.name or "").strip() and not _WINDOW_BUTTON.match(c.name)]
    top = min((c.box[1] for c in side), default=0)
    # a second person whose rows only _spelt() tells apart doesn't make the header known: the card asks, as before
    offered = frozenset(row for row in offered if len(_fold(row).split(" ")[0]) > 2)
    hits = {_spelt(c.name): c.name.strip() for c in side if c.box[1] <= top + HEADER_H
            and any(_is(row, c.name) for row in offered)}
    return next(iter(hits.values())) if len(hits) == 1 else ""


def named_box(box: Control) -> str:
    """The person a message box is named for ("Type a message to Chetan"), else ""."""
    m = _BOX_TO.match((box.name or "").strip())
    name = (m.group("a") or m.group("b") or "").strip(" .…") if m else ""
    return name if _fold(name) and _fold(name) not in _NOT_A_NAME else ""


def peer(obs: Observation, box: Control, offered: frozenset = frozenset()) -> str:
    """Whose chat is open, as the app itself says it: the message box's own name, else the one heading above it, else
    the chat's header when it is a name from the chat list."""
    if name := named_box(box):
        return name
    heads = {c.name.strip() for c in obs.controls if (c.role or "").lower() == "heading" and (c.name or "").strip()
             and c.box and box.box and c.box[1] < box.box[1] and c.box[0] >= box.box[0] - 120}
    return heads.pop() if len(heads) == 1 else _header(obs, box, offered)


def named_in(words: str, person: str, text: str) -> bool:
    """The user's words name this person: the whole name, or its first word ("chetan" for "Chetan Patel"); a word that
    is only part of the message itself doesn't count."""
    return all(_named(words, person, text, f) for f in _READINGS)


def _named(words: str, person: str, text: str, f) -> bool:
    rest = re.sub(re.escape(text), " ", words, count=1, flags=re.I) if text else words
    full, within = f(person), said if f is _spelt else seen
    first = full.split(" ")[0] if full else ""
    return bool(first) and first not in _NOT_A_NAME and len(first) > 1 and (within(full, rest) or within(first, rest))


def _hides_paste(box: Control, typed: Optional[Typed], pasted: bool) -> bool:
    """Something was pasted, and the box reads as only the words that were typed: the paste (a picture) isn't in them."""
    return pasted and typed is not None and _same(_words(box), typed.text)


def reading(cmd: Command, ctl: Optional[Control], obs: Observation, typed: Optional[Typed],
            offered: frozenset = frozenset(), pasted: bool = False) -> Optional[Message]:
    """The message this press sends, read off the screen; None when the press isn't a send or it can't be read."""
    press = cmd.kind == CommandKind.CLICK and ctl is not None and _SEND.match(ctl.name or "") and cmd.count == 1 and cmd.button == "left"
    enter = cmd.kind == CommandKind.KEY and cmd.key == "Enter"
    box = _box(obs, typed) if press or enter else None
    if box is None and press and typed is None:
        box = _beside(obs, ctl)
        return Message(_words(box), peer(obs, box, offered)) if box is not None else None
    if box is None and enter:
        box = _focused(obs)  # typed or pasted at the cursor: the box the cursor is in, with what stands in it
        if box is None or len(str(box.value or "")) == clip.SHOWN_CHARS:
            return None  # a value this long was cut by the reader: the card uses the typed words, never half a message
        if _words(box):
            return Message(_words(box), peer(obs, box, offered), pasted=_hides_paste(box, typed, pasted), own=False)
        text = typed.text if typed is not None and not typed.search else ""
        return Message(text, peer(obs, box, offered), pasted=pasted, own=False, read=False)
    if box is None:
        return None
    to = peer(obs, typed.ctl, offered) or peer(obs, box, offered)  # its name before the words went in, then now
    if _words(box):
        return Message(_words(box), to, pasted=_hides_paste(box, typed, pasted),
                       own=_same(_words(box), typed.text) and not pasted)
    return Message(typed.text, to, pasted=pasted, own=False, read=False)


def asked(words: str, msg: Message, people: frozenset = frozenset()) -> bool:
    """The user's own words are the yes to exactly this message. `people`: the chats of that name the list offered."""
    if not _SAYS_SEND.search(words) or _HOLDS_BACK.search(words):
        return False
    if msg.pasted or not msg.text or not msg.own:
        return False  # part of it can't be read back, or Oculiz didn't type it: the user sees the card
    if not msg.to or not said(msg.text, words) or not named_in(words, msg.to, msg.text):
        return False
    if len(_fold(msg.to).split()) > 1 and _GROUP.search(_fold(msg.to)) and not said(_fold(msg.to), words):
        return False  # "Chetan's birthday": a group with the name in it, not the person
    rivals = {p for p in people if not _is(p, msg.to)
              and any(f(p).split(" ")[0] == f(msg.to).split(" ")[0] for f in _READINGS)}
    return not rivals or all(said(f(msg.to), words) for f in _READINGS)


def _unread(msg: Message, a_message: bool = True) -> str:
    """What the card can't show, in plain words (bug 180): the message box, the person, or both. `a_message`: False when
    the box doesn't say it is one: then it may go to nobody, and the card doesn't talk of a person."""
    out = [] if msg.read else ["I can't read the message box" + (": this is what I typed." if msg.text.strip() else ".")]
    return "".join(" " + x for x in (*out, *([] if msg.to or not a_message else ["I can't see who it goes to."])))


def card(msg: Message, on: str = "", a_message: bool = True) -> str:
    text = " ".join(msg.text.split())
    short = text if len(text) <= 120 else text[:117] + "..."
    to = f" to {msg.to}" if msg.to else ""
    if not short:
        return f"Send what's in the message box{to}{on}?{_unread(msg, a_message)}"
    if msg.pasted:
        return f'Send what you pasted with "{short}"{to}{on}?{_unread(msg, a_message)}'
    return f'Send "{short}"{to}{on}?{_unread(msg, a_message)}'


_ROWS = {"listitem", "row", "option", "dataitem", "gridcell", "treeitem"}


def people(obs: Observation, words: str) -> set:
    """The chats in view whose name starts with a name in the user's words (folded; a row carries the time and the last
    message after the name, so a few words of it are kept and compared by their start)."""
    out = set()
    for c in obs.controls:
        if (c.role or "").lower() not in _ROWS:
            continue
        for row in readings(c.name):  # a second person by either reading is a second person
            name = re.sub(r"^\d+\s+unread\s+messages?\s+", "", row, flags=re.I)
            for first in {f(name).split(" ")[0] for f in _READINGS}:
                if len(first) > 2 and first not in _NOT_A_NAME and seen(first, words):
                    out.add(" ".join(_spelt(name).split()[:8]))
    return out


# -- the one Send card (the user, 20 Dec: "it should ask a confirmation once"): it says what goes to whom ---------------
_GENERIC = re.compile(r'^(?:click|press)\b.*\?\s|this may send, buy, change or delete something', re.I)


def generic(card: str) -> bool:
    """The card is the floor's own wording ('Click "Send 1 selected"? This may send, buy, change or delete something.')."""
    return not card or bool(_GENERIC.search(card))


def chat_peer(obs: Observation) -> str:
    """Whose chat is open, read off the screen: a message box named for the person ("Type a message to Chetan"), else
    the one heading. "" when it can't be read."""
    for c in obs.controls:
        if (c.role or "").lower() in _BOXES and not c.secure:
            m = _BOX_TO.match((c.name or "").strip())
            if m:
                name = (m.group("a") or m.group("b") or "").strip(" .…")
                if _fold(name) and _fold(name) not in _NOT_A_NAME:
                    return name
    heads = {c.name.strip() for c in obs.controls if (c.role or "").lower() == "heading" and (c.name or "").strip()}
    return heads.pop() if len(heads) == 1 else ""


_ROW_TIME = re.compile(r"\s(?:\d{1,2}[:.]\d{2}(?:\s?[AaPp][Mm])?|yesterday|today|monday|tuesday|wednesday|thursday|"
                       r"friday|saturday|sunday|\d{1,2}/\d{1,2}/\d{2,4})\b.*$", re.I)


def opened_chat(ctl: Optional[Control], words: str) -> str:
    """The chat a click opened, by its row's name before the time and last message ("Bitchless Bros 05:42 You : ..."
    -> "Bitchless Bros"), when that name is in the user's words; else ""."""
    if ctl is None or (ctl.role or "").lower() not in _ROWS:
        return ""
    name = _ROW_TIME.sub("", " ".join((ctl.name or "").split())).strip(" ,:")
    return name if name and seen(_fold(name), words) else ""  # the card names the open chat


def send_card(obs: Observation, label: str, text: str = "", pasted: bool = False, chat: str = "") -> str:
    """The Send press's card: what goes and to whom, from what is known (the box can't always be read back: live,
    23 Dec, WhatsApp's read "Send it now in the WhatsApp.Root window?")."""
    from .. import commits

    to = (chat_peer(obs) if obs is not None else "") or chat
    app = commits.app_label(str(getattr(obs, "where", "") or ""))[:40]
    on = f" on {app}" if app and not app.lower().startswith(("http://", "https://")) else ""
    if text or pasted:
        return card(Message(text, to, pasted=pasted, read=False), on)
    rest = _unread(Message("", to, read=False))
    return (f"Send it to {to}{on} now?" if to else f'Send it now? Oculiz will press "{label or "Send"}"{on}.') + rest
