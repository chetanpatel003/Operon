"""How the names of apps, processes and windows are compared, in one place.

A name can carry marks nobody sees: WhatsApp for Mac's own name starts with U+200E (a left-to-right mark), and window
titles hold zero-width spaces and joiners. Live, 23 Dec: "\\u200ewhatsapp" was not "whatsapp", so Oculiz waited 25 s for a
window that was already in front. Only comparisons use these: what is shown to the user keeps the name as it came."""

from __future__ import annotations

import re
import unicodedata


def visible(text: str) -> str:
    """The text without Unicode's format characters (category Cf: direction marks, zero-width spaces and joiners, BOM)."""
    s = str(text or "")
    return s if s.isascii() else "".join(c for c in s if unicodedata.category(c) != "Cf")


def fold(name: str) -> str:
    """A name as it is compared: no invisible marks, one Unicode form, no case, single spaces."""
    s = visible(name)
    if not s.isascii():
        s = visible(unicodedata.normalize("NFKC", s))
    return " ".join(s.casefold().split())


def program(name: str) -> str:
    """A process or app name as it is compared: fold(), without Windows' ".exe"."""
    return fold(name).removesuffix(".exe")


def letters(name: str) -> str:
    """Only the letters and digits (a-z, 0-9) of a name, for looser matching. Symbols go before NFKC spells them out
    ("Acrobat™" is "acrobat", not "acrobattm")."""
    return re.sub(r"[^a-z0-9]", "", fold(re.sub(r"[^\w\s]", "", visible(name))))
