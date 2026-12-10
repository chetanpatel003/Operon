"""A travel date from the user's own words, English and Hinglish. `today` is passed in (the user's date in IST, see
ist_today), so tests use a fixed day. Nothing is guessed: a past, vague, invalid or ambiguous date asks.

Rules: "20th" or "20 tareekh" with no month is the next such day; "parson" is the day after tomorrow; "kal" is tomorrow
(a flight can't be searched for yesterday); a bare weekday is the next one after today; "5/6" with both parts up to 12
asks which is the day. More than one date, or none, asks.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS_AHEAD = 365

_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_MONTHS["sept"] = 9
_MONTH_RX = "|".join(sorted(_MONTHS, key=len, reverse=True))
_WEEKDAYS = {"monday": 0, "mon": 0, "somvar": 0, "somwar": 0, "tuesday": 1, "tue": 1, "tues": 1, "mangalvar": 1,
             "mangalwar": 1, "wednesday": 2, "wed": 2, "budhvar": 2, "budhwar": 2, "thursday": 3, "thu": 3,
             "thur": 3, "thurs": 3, "guruvar": 3, "guruwar": 3, "veervar": 3, "friday": 4, "fri": 4, "shukravar": 4,
             "shukrawar": 4, "saturday": 5, "sat": 5, "shanivar": 5, "shaniwar": 5, "sunday": 6, "sun": 6,
             "ravivar": 6, "raviwar": 6, "itwar": 6, "itvar": 6}
_WD_RX = "|".join(sorted(_WEEKDAYS, key=len, reverse=True))


@dataclass(frozen=True)
class DateResult:
    date: Optional[date] = None
    ask: str = ""  # a question for the user, worded by code


def ist_today(now: Optional[datetime] = None) -> date:
    """The user's date in India (IST). Pass a datetime to fix the clock in a test."""
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()


def yymmdd(d: date) -> str:
    return d.strftime("%y%m%d")


def _fmt(d: date) -> str:
    return f"{d.day} {calendar.month_name[d.month]} {d.year}"


def _valid(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _next_day_of_month(day: int, today: date) -> Optional[date]:
    y, m = today.year, today.month
    for _ in range(14):
        c = _valid(y, m, day)
        if c and c >= today:
            return c
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return None


RECENT_PAST_DAYS = 14


def _next_month_day(m: int, day: int, today: date) -> Optional[date]:
    """The next time this month and day come round. A day in the last RECENT_PAST_DAYS days of this year is more
    likely a slip than "next year", so it is not rolled forward (None: the caller asks that it has passed)."""
    this = _valid(today.year, m, day)
    if this and this < today and (today - this).days <= RECENT_PAST_DAYS:
        return None
    for y in range(today.year, today.year + 6):  # Feb 29 may need a leap year
        c = _valid(y, m, day)
        if c and c >= today:
            return c
    return None


def parse_date(text: str, today: date) -> DateResult:
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    cands: list[tuple[date, str]] = []  # (date, how it was said)
    spans: list[tuple[int, int]] = []

    def free(m) -> bool:
        return not any(s < m.end() and m.start() < e for s, e in spans)

    def take(m, d: Optional[date], how: str) -> Optional[DateResult]:
        spans.append((m.start(), m.end()))
        if d is None:
            return DateResult(ask=f"I can't read \"{m.group(0).strip()}\" as a date. Which day do you want to fly?")
        cands.append((d, how))
        return None

    # relative words
    for rx, delta in ((r"day after tomorrow|parsoon|parson|parso\b", 2), (r"\btomorrow\b|\btmrw\b|\btomorow\b|\bkal\b", 1),
                      (r"\btoday\b|\baaj\b", 0)):
        for m in re.finditer(rx, t):
            if free(m):
                take(m, today + timedelta(days=delta), "relative")

    # 20/12, 20-12-2026, 2026-12-20
    for m in re.finditer(r"(?<![\d/.-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d])", t):
        if free(m):
            r = take(m, _valid(int(m.group(1)), int(m.group(2)), int(m.group(3))), "full")
            if r:
                return r
    for m in re.finditer(r"(?<![\d/.-])(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?(?![\d])", t):
        if not free(m):
            continue
        a, b, y = int(m.group(1)), int(m.group(2)), m.group(3)
        if a <= 12 and b <= 12 and a != b:
            first, second = _next_month_day(b, a, today), _next_month_day(a, b, today)
            if y:
                yy = int(y) + (2000 if len(y) == 2 else 0)
                first, second = _valid(yy, b, a), _valid(yy, a, b)
            if first and second:
                return DateResult(ask=f"Is {m.group(0).strip()} {_fmt(first)} or {_fmt(second)}?")
        day, mon = (a, b) if a > 12 or b <= 12 else (b, a)
        if mon > 12:
            return DateResult(ask=f"I can't read \"{m.group(0).strip()}\" as a date. Which day do you want to fly?")
        if y:
            yy = int(y) + (2000 if len(y) == 2 else 0)
            d = _valid(yy, mon, day)
            if d is not None and d < today:
                return DateResult(ask=f"{_fmt(d)} has passed. Which day do you want to fly?")
            r = take(m, d, "full")
        else:
            nd = _next_month_day(mon, day, today)
            if nd is None and _valid(today.year, mon, day) and _valid(today.year, mon, day) < today:
                return DateResult(ask=f"{_fmt(_valid(today.year, mon, day))} has passed. Which day do you want to fly?")
            r = take(m, nd, "month")
        if r:
            return r

    # 20 december 2026, 20th dec, december 20th
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH_RX})\b(?:\s*,?\s*(\d{{4}}))?", t):
        if free(m):
            r = _month_day(m, int(m.group(1)), _MONTHS[m.group(2)], m.group(3), today, take)
            if r:
                return r
    for m in re.finditer(rf"\b({_MONTH_RX})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:\s*,?\s*(\d{{4}}))?", t):
        if free(m):
            r = _month_day(m, int(m.group(2)), _MONTHS[m.group(1)], m.group(3), today, take)
            if r:
                return r

    # the 20th, 20 tareekh, 20 ko
    for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)\b|\b(\d{1,2})\s*(?:tareekh|tarikh|taarikh|tareek|date)\b|"
                         r"\b(\d{1,2})\s+ko\b", t):
        if free(m):
            day = int(m.group(1) or m.group(2) or m.group(3))
            d = _next_day_of_month(day, today) if 1 <= day <= 31 else None
            r = take(m, d, "day")
            if r:
                return r

    # a weekday: the next one after today
    for m in re.finditer(rf"\b({_WD_RX})\b", t):
        if free(m):
            wd = _WEEKDAYS[m.group(1)]
            take(m, today + timedelta(days=(wd - today.weekday()) % 7 or 7), "weekday")

    if not cands:
        return DateResult(ask="Which day do you want to fly?")
    distinct = list(dict.fromkeys(d for d, _ in cands))
    if len(distinct) > 1:
        return DateResult(ask="I found more than one date. I search one day at a time: which day do you want to fly?")
    d = distinct[0]
    if d < today:
        return DateResult(ask=f"{_fmt(d)} has passed. Which day do you want to fly?")
    if (d - today).days > MAX_DAYS_AHEAD:
        return DateResult(ask=f"{_fmt(d)} is more than a year away. Which day do you want to fly?")
    return DateResult(date=d)


def _month_day(m, day: int, mon: int, year, today: date, take) -> Optional[DateResult]:
    if year:
        d = _valid(int(year), mon, day)
        if d is not None and d < today:
            return DateResult(ask=f"{_fmt(d)} has passed. Which day do you want to fly?")
    else:
        d = _next_month_day(mon, day, today) if _valid(2028, mon, day) else None
        if d is None and _valid(today.year, mon, day) and _valid(today.year, mon, day) < today:
            return DateResult(ask=f"{_fmt(_valid(today.year, mon, day))} has passed. Which day do you want to fly?")
    return take(m, d, "full")
