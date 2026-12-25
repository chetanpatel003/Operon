"""How the names of apps, processes and windows are compared, in one place.

A name can carry marks nobody sees: WhatsApp for Mac's own name starts with U+200E (a left-to-right mark), and window
titles hold zero-width spaces and joiners. Live, 23 Dec: "\\u200ewhatsapp" was not "whatsapp", so Oculiz waited 25 s for a
window that was already in front. Only comparisons use these: what is shown to the user keeps the name as it came."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


def visible(text: str) -> str:
    """The text without Unicode's format characters (category Cf: direction marks, zero-width spaces and joiners, BOM)."""
    s = str(text or "")
    return s if s.isascii() else "".join(c for c in s if unicodedata.category(c) != "Cf")


def spaced(text: str) -> str:
    """The text with its invisible marks read as a gap between words ("New\\u200bdelete" -> "New delete"). A joiner
    (ZWJ, ZWNJ) is part of the spelling in Hindi, Persian and emoji, scripts with no upper and lower case: it is a gap
    only between cased letters or digits, and is left out elsewhere."""
    s = str(text or "")
    if s.isascii():
        return s
    out, run = [], ""
    for c in s:
        if unicodedata.category(c) == "Cf":
            run += c
            continue
        if run:
            if run.strip("\u200c\u200d") or (out and _cased(out[-1]) and _cased(c)):
                out.append(" ")
            run = ""
        out.append(c)
    return "".join(out)


def _cased(c: str) -> bool:
    return c.isdigit() or c.lower() != c.upper()


def readings(text: str) -> tuple:
    """The ways a name can be read: its invisible marks left out ("Pa\\u200by now" is "Pay now") and, when that is
    another name, read as gaps ("New\\u200bdelete" is "New delete"). One reading for a name with no marks inside it."""
    a, b = visible(text), spaced(text)
    return (a,) if a.split() == b.split() else (a, b)


def either(rule, text: str):
    """A rule that asks or refuses, on every reading of a name: the first answer that isn't empty, else the last."""
    got = None
    for r in readings(text):
        got = rule(r)
        if got:
            break
    return got


def both(rule, text: str) -> bool:
    """A rule that lets a step through on a name: only when every reading agrees."""
    return all(rule(r) for r in readings(text))


def fold(name: str) -> str:
    """A name as it is compared: no invisible marks, one Unicode form, no case, single spaces."""
    s = visible(name)
    if not s.isascii():
        s = visible(unicodedata.normalize("NFKC", s))
    return " ".join(s.casefold().split())


def program(name: str) -> str:
    """A process or app name as it is compared: fold(), without Windows' ".exe"."""
    return fold(name).removesuffix(".exe")


def _marks_read(text: str) -> str:
    """The text with each mark after a letter counted as a letter: a vowel sign of Hindi, Tamil or Thai is part of the
    word it is written in, but not a \\w. By Unicode category (M), for every script; an accent that has a letter of its
    own is composed with it, and the signs that pick how an emoji is drawn are no part of a word."""
    if text.isascii():
        return text
    out = []
    for c in unicodedata.normalize("NFC", text):
        if "\ufe00" <= c <= "\ufe0f":
            continue
        out.append("x" if unicodedata.category(c)[0] == "M" and out and out[-1].isalpha() else c)
    return "".join(out)


def in_words(name: str) -> bool:
    """A control's name says what it does in words ("Go", "खोजें"), not only a symbol, a letter or an icon's name."""
    n = " ".join(_marks_read(visible(name)).split())
    return bool(re.search(r"[^\W\d_]{2,}", n)) and not re.match(
        r"^\W*(?:icon|button|img|image|svg|glyph|arrow|paper ?plane|plane|tick|check ?mark)?\W*$", n, re.I)


def letters(name: str) -> str:
    """Only the letters and digits of a name, as words() reads them. Symbols go before NFKC spells them out ("Acrobat™"
    is "acrobat", not "acrobattm")."""
    s = visible(name)
    if not s.isascii():
        s = "".join(c for i, c in enumerate(s) if re.match(r"[\w\s]", c) or (_is_mark(c) and _after_own(s, i)))
    return "".join(words(fold(s)))


def _after_own(s: str, i: int) -> bool:
    """The mark at `i` is written on another script's letter."""
    while i and _is_mark(s[i]):
        i -= 1
    return _own_letter(s[i])


def file_name(name: str, most: int) -> str:
    """A name as part of a file's name: its words with dashes between ("" for none), at most `most` characters and few
    enough bytes for any disk."""
    return "-".join(words(name))[:most].encode()[:200].decode(errors="ignore").strip("-")


@lru_cache(maxsize=4096)
def _own_letter(c: str) -> bool:
    """A letter or digit of a script other than Latin, by its Unicode category. Latin letters beyond a-z ("é", "ø", a
    full-width "ａ") aren't: names have always been compared without them, and still are ("Café" as "caf")."""
    if c.isascii() or not (unicodedata.category(c)[0] == "L" or unicodedata.category(c) == "Nd"):
        return False
    return not (unicodedata.normalize("NFKD", c)[0].isascii() or "LATIN" in unicodedata.name(c, ""))


def _is_mark(c: str) -> bool:
    return unicodedata.category(c)[0] == "M" and not "\ufe00" <= c <= "\ufe0f"  # those pick how a sign is drawn


def words(name: str) -> list[str]:
    """The words of a name for looser matching, lower case: runs of a-z and 0-9, and runs of any other script's letters
    and digits with the marks written on them (a vowel sign is part of its word). Bug 94: only a-z and 0-9 were kept, so
    every Hindi, Russian or Chinese name was the same empty one."""
    s = str(name or "").lower()
    if s.isascii():
        return re.findall(r"[a-z0-9]+", s)
    out, run, own = [], "", False  # own: the run is of another script than Latin
    for c in s:
        if own and (_is_mark(c) or unicodedata.category(c) == "Cf"):
            run += c if _is_mark(c) else ""  # an invisible mark inside a word is part of its spelling
            continue
        # a sign that modifies a letter ("ー", but also the apostrophe of "donʼt") is one only after its own script's
        latin, other = c.isascii() and c.isalnum(), _own_letter(c) and (own or unicodedata.category(c) != "Lm")
        if run and (not (latin or other) or other != own):
            out.append(run)
            run = ""
        if latin or other:
            run += c
        own = other
    return [unicodedata.normalize("NFC", w) for w in (*out, run) if w]
