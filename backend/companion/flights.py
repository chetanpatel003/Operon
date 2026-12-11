"""Flights in a card, with no AI call.

Oculiz opens Google Flights for the route and day in the user's own browser, reads the list from that window
(each flight is one accessible name: price, airline, times, duration), and shows the cheapest few on a card.
Nothing is fetched in the background and nothing is booked. "open it" afterwards opens the page again.

parse() and card() are pure. read() is the only part that looks at the computer.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date

SOURCE = "Google Flights"
DEFAULT_ROWS = 5
MAX_ROWS = 8          # what a card holds (script.py)
NEEDLE = "Indian rupees"
READ_S = 18.0         # how long the page gets to show its list
KEEP_S = 600.0        # how long "open it" means this search

_URL = ("https://www.google.com/travel/flights?q=Flights%20from%20{o}%20to%20{d}%20on%20{day}%20one%20way"
        "&curr=INR&hl=en&gl=IN")
_LINE = re.compile(
    r"^From (?P<price>[\d,]+) Indian rupees\. (?P<stops>Nonstop|\d+ stops?) flight with (?P<airline>.+?)\. "
    r".*?Leaves .+? at (?P<dep>\d{1,2}:\d{2} [AP]M) on \w+, (?P<day>\w+ \d{1,2}) and arrives at .+? at "
    r"(?P<arr>\d{1,2}:\d{2} [AP]M) on \w+, \w+ \d{1,2}\. .*?Total duration (?P<dur>\d+ hr(?: \d+ min)?|\d+ min)")
_NUMBERS = {"three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}
COUNT = re.compile(r"\b(?:(?:top|best|cheapest|first) (\d{1,2}|" + "|".join(_NUMBERS) + r")\b(?: flights?| options?)?|"
                   r"(\d{1,2}|" + "|".join(_NUMBERS) + r") (?:cheapest |best )?(?:flights|options))", re.I)


@dataclass(frozen=True)
class Flight:
    price: int
    airline: str
    dep: str
    arr: str
    duration: str
    stops: str
    day: str      # "December 12"


def url(origin: str, destination: str, day: date) -> str:
    return _URL.format(o=origin.upper(), d=destination.upper(), day=day.isoformat())


def count(text: str) -> int:
    """How many the user asked for, else the default."""
    m = COUNT.search(text or "")
    if not m:
        return DEFAULT_ROWS
    word = (m.group(1) or m.group(2)).lower()
    return max(1, min(MAX_ROWS, _NUMBERS.get(word) or int(word)))


def parse(names: list[str], day: date | None = None) -> list[Flight]:
    """The flights in the page's names, cheapest first, each once. With `day`, only that day's departures."""
    want = f"{day:%B} {day.day}" if day else ""
    found: dict[tuple, Flight] = {}
    for name in names or []:
        m = _LINE.match(" ".join(str(name).split()))
        if not m or (want and m.group("day") != want):
            continue
        f = Flight(int(m.group("price").replace(",", "")), m.group("airline"), m.group("dep"), m.group("arr"),
                   m.group("dur"), m.group("stops").lower(), m.group("day"))
        found.setdefault((f.airline, f.dep, f.arr), f)

    def minutes(t: str) -> int:
        h, m = t[:-3].split(":")
        return (int(h) % 12 + (12 if t.endswith("PM") else 0)) * 60 + int(m)

    return sorted(found.values(), key=lambda f: (f.price, minutes(f.dep)))


def card(found: list[Flight], origin_name: str, destination_name: str, day: date, rows: int) -> dict:
    return {"title": f"{origin_name} → {destination_name}, {day.day} {day:%b} · {SOURCE}"[:60],
            "lines": [f"₹{f.price:,} · {f.airline} · {f.dep} → {f.arr} · {f.duration}, {f.stops}"
                      for f in found[:min(rows, MAX_ROWS)]]}


def read(page_names: tuple[str, ...], day: date, stop=lambda: False, pause: float = 0.8) -> list[Flight]:
    """The list on the Google Flights window for this city, once it has stopped growing. [] when it never showed."""
    from . import platform

    end, best = time.monotonic() + READ_S, []
    while time.monotonic() < end and not stop():
        time.sleep(pause)
        got: list[Flight] = []
        for city in page_names:
            got = parse(platform.get().page_lines((SOURCE, city), NEEDLE, 3.0), day)
            if got:
                break
        if got and len(got) <= len(best):
            return best
        best = got or best
    return best


# -- "open it" after a card --------------------------------------------------------------------------------------------
_last: dict = {}


def keep(page: str) -> None:
    _last.update(url=page, at=time.monotonic())


def clear() -> None:
    _last.clear()


def recent() -> str:
    """The page of the search just shown, or ""."""
    if _last and time.monotonic() - _last["at"] < KEEP_S:
        return _last["url"]
    return ""
