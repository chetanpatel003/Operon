"""A person's name heard as another one (bug 153). Live, 25 Dec: the same name was heard two ways in two requests; the
second was searched for exactly as heard, "No results", and nothing near it was tried or asked. Read by code: which
names on the screen sound or are spelled like the one the user said. The user is asked which; a row whose name only
sounds like it is never clicked without that answer. Only for a message to a person: a book or a song is looked up as
before. Nothing here is typed, clicked or sent."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterable, Optional

from ...same_name import fold, visible, words
from ..autopilot.types import Control, Observation
from . import asked_send

MOST = 3  # names offered in one question
SPELLED = 0.8  # this alike letter by letter (0 to 1), or
SOUNDED = {1: 0.6}  # this alike, with the same consonants in the same order: by how many they are, else
SOUNDED_LONG = 0.35
_ROWS = asked_send._ROWS | {"button"}  # a chat list's rows are buttons in some apps
# Letters that are heard for one another, by how they are spoken: with the lips, a hiss or a hard c, the tongue, r, l, m/n
_SOUNDS = {c: n for n, group in enumerate(("bpfvw", "cgjkqsxz", "dt", "r", "l", "mn"), 1) for c in group}
_UNREAD = re.compile(r"^\d+\s+unread\s+messages?\s+", re.I)


def _latin(c: str) -> str:
    """A letter as a Latin one, by its own name in Unicode, for any script ("DEVANAGARI LETTER SHA" is an s)."""
    plain = unicodedata.normalize("NFKD", c)[0]
    if plain.isascii():
        return plain.lower()
    m = re.search(r"\bLETTER (?:E(?=[^AEIOU]\b))?(\w)", unicodedata.name(c, ""))  # a Russian m is named EM
    return m.group(1).lower() if m else ""


def _sound(word: str) -> str:
    """The consonants of a word as they are heard; one said twice counts once, vowels and h not at all."""
    out: list[int] = []
    for c in word:
        n = _SOUNDS.get(_latin(c))
        if n and (not out or out[-1] != n):
            out.append(n)
    return "".join(map(str, out))


def _first(name: str) -> str:
    return next(iter(words(name)), "")


def _how_near(said: str, name: str) -> float:
    """How alike two first names are, 0 when they aren't. The same name is not "alike"."""
    a, b = "".join(map(_latin, _first(said))), "".join(map(_latin, _first(name)))
    if min(len(a), len(b)) < 3 or fold(_first(said)) == fold(_first(name)):
        return 0.0
    if (a[0] in "aeiou") != (b[0] in "aeiou"):
        return 0.0
    near, heard = SequenceMatcher(None, a, b).ratio(), _sound(a)
    same = bool(heard) and heard == _sound(b)
    return near if near >= SPELLED or (same and near >= SOUNDED.get(len(heard), SOUNDED_LONG)) else 0.0


def name_of(ctl: Control) -> str:
    """The person or chat a row is for: before its time, its last message and its count of unread ones."""
    return name_in(ctl.name) if (ctl.role or "").lower() in _ROWS else ""


def name_in(row: str) -> str:
    name = asked_send._ROW_TIME.sub("", _UNREAD.sub("", " ".join(visible(row).split())))
    name = name.split(",")[0].strip(" :")
    return "" if len(name.split()) > 6 or asked_send._SEARCH.match(name) or asked_send._SEND.match(name) else name


def names_on(obs: Optional[Observation]) -> list[str]:
    return list(dict.fromkeys(n for c in (obs.controls if obs is not None else ()) if (n := name_of(c))))


MOST_WORDS = 5  # a name looked up; longer is a sentence


def a_name(text: str) -> str:
    """What was looked up, when it can be a name: a few words, no address, with letters in them."""
    from .. import commits

    t = " ".join(visible(text or "").split()).strip(" .,")
    return t if t and len(t.split()) <= MOST_WORDS and any(c.isalpha() for c in t) and not commits.looks_like_address(t) else ""


def said_like(request: str, name: str) -> str:
    """The word of the request that only sounds like this name, "" when none does or the request says the name itself."""
    return next((w for w in dict.fromkeys(words(request)) if like(w, [name])), "")


def again(name: str) -> str:
    return (f'"{name[:40]}" WAS NOT TYPED AGAIN: ALREADY SEARCHED here and nobody by it came up. Ask the user who '
            "they mean, or open the row if you see it now.")


def sought(request: str) -> list[str]:
    """Whom the request sends something to, where its words say it in the one way code reads ("send ... to NAME").
    Every other way is found by what the task really looks up (loop._person)."""
    from ..scope import _SEND_TO_PERSON

    return list(dict.fromkeys(n for m in _SEND_TO_PERSON.finditer(request or "") if (n := m.group(1).strip(" .,"))))


def is_for(typed: str, said: str) -> bool:
    """What was typed into the search is this name, or the start of it."""
    return bool(words(typed)) and words(said)[:len(words(typed))] == words(typed)


def shown(said: str, names: Iterable[str]) -> bool:
    """Somebody by the name that was said is there."""
    return any(_first(said) in words(n) for n in names)


def like(said: str, names: Iterable[str]) -> list[str]:
    """The names that sound or are spelled like the one that was said, the nearest first."""
    got = sorted(((_how_near(said, n), n) for n in names), key=lambda x: -x[0])
    return [n for near, n in got if near][:MOST]


def meant(names: Iterable[str], question: str, answer: str) -> list[str]:
    """Which of these names the user's answer picks: the one they say, or the only one in a question they say yes to."""
    from ..intent import yes_no

    says = yes_no(answer)
    if says == "no":
        return []
    names = list(names)
    if said := [n for n in names if _first(n) in words(answer)]:
        return said
    asked = [n for n in names if _first(n) in words(question)]
    return asked if says == "yes" and len(asked) == 1 else []


def nobody(said: str, near: list[str]) -> str:
    """What the planner is told when the search for a name shows nobody by it."""
    if not near:
        return (f'NOBODY CALLED "{said[:40]}" IS SHOWN, and no name seen so far is near it. It may have been heard wrong: '
                "ask the user how it is spelled. Never pick someone else.")
    who = ", ".join(f'"{n[:40]}"' for n in near)
    return (f'NOBODY CALLED "{said[:40]}" IS SHOWN. The name may have been heard wrong; seen in this app, and near it: '
            f"{who}. Ask the user whether they mean one of these, with the names as the choices, before you open a chat.")


def not_sure(said: str, name: str) -> str:
    return (f'"{name[:40]}" WAS NOT CLICKED: the user said "{said[:40]}", which only sounds like it. Ask them first: '
            f'ask "Did you mean {name[:40]}?"')
