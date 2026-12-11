"""F256 (UIX-R R4, the driver's D2): a typed date that is the SAME calendar day as a date in the user's words.

Check's typed-value rule (scope.TaskScope.value_is_users) accepts "2026-12-20" when the user wrote "20 December 2026":
the same day, read by code from both. Nothing else about typed values loosens: a value that isn't wholly a date, a
different day, or a date the words don't contain stays refused.

    in the words   "20 December 2026", "20 Dec", "December 20, 2026", "20th Dec", Hindi month names ("20 दिसंबर"),
                   "2026-12-20", and day/month numbers that can only be read one way ("20/12/2026", "20-12-2026")
    typed          the same forms, wholly a date (nothing else in the field's text)
    no year        a date without a year (in the words) is the next such day from today
    ambiguous      "03/04/2026" (day and month both 12 or under): the field's shown format ("DD/MM/YYYY",
                   "MM/DD/YYYY" in its name or value) decides; with none shown (UIX-R R9.1) it counts only when exactly
                   one of its two readings is a day the words name
    R9.1           day, month name and year joined by "-", "/" or "." too ("20-Dec-2026", "20.dec.2026",
                   "Dec-20-2026"), month names in full or 3 letters, any case; "20.12.2026" as numbers
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Optional

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    # Hindi (Devanagari) and common Hinglish spellings
    "जनवरी": 1, "फ़रवरी": 2, "फरवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6, "जुलाई": 7, "अगस्त": 8,
    "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "अक्तूबर": 10, "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
    "janvari": 1, "farvari": 2, "aprail": 4, "mai": 5, "julai": 7, "agast": 8, "sitambar": 9, "aktubar": 10,
    "navambar": 11, "disambar": 12,
}
_MON = "|".join(sorted((re.escape(m) for m in MONTHS), key=len, reverse=True))
_ORD = r"(?:st|nd|rd|th)?"
_W = r"(?<![\w])"  # not inside a word (works for Devanagari too)
_E = r"(?![\w])"
_SEP = r"(?:\s+|\s*[-/.]\s*)"  # R9.1: "20 Dec 2026", "20-Dec-2026", "20/dec/2026", "20.Dec.2026"
DMY_WORDS = re.compile(_W + r"(\d{1,2})" + _ORD + r"(?:\s+of\s+|" + _SEP + r")(" + _MON + r")\.?"
                       + r"(?:(?:,?\s+|\s*[-/.]\s*)(\d{4}))?" + _E, re.I)
MDY_WORDS = re.compile(_W + r"(" + _MON + r")\.?" + _SEP + r"(\d{1,2})" + _ORD
                       + r"(?:(?:,?\s+|\s*[-/.]\s*)(\d{4}))?" + _E, re.I)
ISO = re.compile(_W + r"(\d{4})-(\d{1,2})-(\d{1,2})" + _E)
NUMERIC = re.compile(_W + r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})" + _E)
_FORMAT_DMY = re.compile(r"\b(?:dd|d)\s*[/.-]\s*(?:mm|m)\b", re.I)
_FORMAT_MDY = re.compile(r"\b(?:mm|m)\s*[/.-]\s*(?:dd|d)\b", re.I)


def today() -> _dt.date:
    """Tests replace this (a date without a year is the next such day from today)."""
    return _dt.date.today()


def _date(y: int, m: int, d: int) -> Optional[_dt.date]:
    try:
        return _dt.date(y, m, d)
    except ValueError:
        return None


def _next(m: int, d: int) -> Optional[_dt.date]:
    t = today()
    for y in (t.year, t.year + 1):
        got = _date(y, m, d)
        if got is not None and got >= t:
            return got
    return None


def _numeric(a: int, b: int, y: int, order: str) -> Optional[_dt.date]:
    """dd/mm or mm/dd: read one way only when it can only be one; else by the field's shown format (order)."""
    if order == "dmy":
        return _date(y, b, a)
    if order == "mdy":
        return _date(y, a, b)
    if a > 12 and b <= 12:
        return _date(y, b, a)
    if b > 12 and a <= 12:
        return _date(y, a, b)
    return None  # ambiguous (or nonsense): refused


def _month(name: str) -> int:
    return MONTHS.get(name.strip(".").casefold(), 0)


def in_words(text: str) -> set:
    """Every calendar day the text names (unambiguous forms only)."""
    out: set = set()
    t = text or ""
    for m in DMY_WORDS.finditer(t):
        d, mon, y = int(m.group(1)), _month(m.group(2)), m.group(3)
        got = _date(int(y), mon, d) if y else _next(mon, d)
        if got:
            out.add(got)
    for m in MDY_WORDS.finditer(t):
        mon, d, y = _month(m.group(1)), int(m.group(2)), m.group(3)
        got = _date(int(y), mon, d) if y else _next(mon, d)
        if got:
            out.add(got)
    for m in ISO.finditer(t):
        got = _date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if got:
            out.add(got)
    for m in NUMERIC.finditer(t):
        got = _numeric(int(m.group(1)), int(m.group(2)), int(m.group(3)), "")
        if got:
            out.add(got)
    return out


def typed(value: str, field_hint: str = "") -> Optional[_dt.date]:
    """The day a typed value is, when the value is wholly a date; else None. `field_hint`: the field's name and value,
    read for a shown format (DD/MM/YYYY or MM/DD/YYYY) to settle an ambiguous day/month."""
    v = " ".join((value or "").split())
    if not v:
        return None
    order = "dmy" if _FORMAT_DMY.search(field_hint or "") else "mdy" if _FORMAT_MDY.search(field_hint or "") else ""
    m = NUMERIC.fullmatch(v)
    if m:
        return _numeric(int(m.group(1)), int(m.group(2)), int(m.group(3)), order)
    m = ISO.fullmatch(v)
    if m:
        return _date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = DMY_WORDS.fullmatch(v)
    if m:
        d, mon, y = int(m.group(1)), _month(m.group(2)), m.group(3)
        return _date(int(y), mon, d) if y else _next(mon, d)
    m = MDY_WORDS.fullmatch(v)
    if m:
        mon, d, y = _month(m.group(1)), int(m.group(2)), m.group(3)
        return _date(int(y), mon, d) if y else _next(mon, d)
    return None


def readings(value: str) -> set:
    """R9.1: both days an ambiguous numeric value could be ("05/06/2026": 5 June or 6 May); empty for anything else."""
    m = NUMERIC.fullmatch(" ".join((value or "").split()))
    if not m:
        return set()
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return {d for d in (_date(y, b, a), _date(y, a, b)) if d is not None}


def same_day(value: str, words: str, field_hint: str = "") -> bool:
    """The typed value is wholly a date, and that day is one the words name. An ambiguous numeric value with no format
    shown (R9.1) counts only when exactly one of its readings is a day the words name."""
    named = in_words(words)
    day = typed(value, field_hint)
    if day is not None:
        return day in named
    shown = _FORMAT_DMY.search(field_hint or "") or _FORMAT_MDY.search(field_hint or "")
    return not shown and len(readings(value) & named) == 1
