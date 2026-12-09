"""Places from the user's own words, as the IATA codes flight links need. An unknown place is never guessed: it asks.

Hinglish and old names work ("Dilli se Mumbai", "Bombay", "Bangalore"). Pure code, no model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# code -> names (lowercase). The first name is the one the user hears back.
_CITIES: dict[str, tuple[str, ...]] = {
    "del": ("delhi", "new delhi", "dilli", "nai dilli", "ncr"),
    "bom": ("mumbai", "bombay"),
    "blr": ("bengaluru", "bangalore", "bengalooru", "bangaluru"),
    "maa": ("chennai", "madras"),
    "ccu": ("kolkata", "calcutta"),
    "hyd": ("hyderabad",),
    "pnq": ("pune", "poona"),
    "amd": ("ahmedabad",),
    "goi": ("goa",),
    "jai": ("jaipur",),
    "lko": ("lucknow",),
    "cok": ("kochi", "cochin"),
    "trv": ("thiruvananthapuram", "trivandrum"),
    "ixc": ("chandigarh",),
    "pat": ("patna",),
    "bbi": ("bhubaneswar",),
    "gau": ("guwahati",),
    "idr": ("indore",),
    "nag": ("nagpur",),
    "vns": ("varanasi", "banaras", "benares"),
    "atq": ("amritsar",),
    "sxr": ("srinagar",),
    "ixl": ("leh",),
    "ixr": ("ranchi",),
    "rpr": ("raipur",),
    "bho": ("bhopal",),
    "cjb": ("coimbatore",),
    "vtz": ("visakhapatnam", "vizag", "vishakhapatnam"),
    "ixe": ("mangalore", "mangaluru"),
    "udr": ("udaipur",),
    "jdh": ("jodhpur",),
    "ded": ("dehradun",),
    "agr": ("agra",),
    "stv": ("surat",),
    "bdq": ("vadodara", "baroda"),
    "ixz": ("port blair",),
    "ixm": ("madurai",),
    "tir": ("tirupati",),
    "dxb": ("dubai",),
    "auh": ("abu dhabi",),
    "doh": ("doha",),
    "sin": ("singapore",),
    "bkk": ("bangkok",),
    "kul": ("kuala lumpur",),
    "hkg": ("hong kong",),
    "ktm": ("kathmandu",),
    "cmb": ("colombo",),
    "lhr": ("london",),
    "cdg": ("paris",),
    "jfk": ("new york",),
    "sfo": ("san francisco",),
    "yyz": ("toronto",),
    "syd": ("sydney",),
    "hnd": ("tokyo",),
}
CODES = frozenset(_CITIES)
_ALIAS: dict[str, str] = {n: code for code, names in _CITIES.items() for n in names}
_NAMES = sorted(_ALIAS, key=len, reverse=True)  # longest first: "new delhi" before "delhi"
_PLACE_RX = re.compile(r"(?<![a-z])(" + "|".join(re.escape(n) for n in _NAMES) + r"|[a-z]{3})(?![a-z])")

# Words that follow "from/to" or precede "se/ko/tak" without being a place.
_NOT_PLACES = frozenset("""the a an my me us we i you it this that there here next on at in of for by with and or
    flight flights ticket tickets fly book booking go going travel trip check find search see show get want need
    please also then today tomorrow tonight morning evening night kal aaj parson parso mujhe ek hai hain karo karna
    kar do de dena chahiye jana jaana jaane jaao yaha wahan ghar one two three cheap cheapest best direct economy
    january february march april may june july august september october november december
    jan feb mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday""".split())

from . import dates as _dates

_NOT_PLACES = _NOT_PLACES | frozenset(_dates._WEEKDAYS) | frozenset(_dates._MONTHS) | frozenset(
    ("tareekh", "tarikh", "taarikh", "tareek", "date", "raat", "subah", "shaam", "din", "week", "weekend"))

_FROM = re.compile(r"\bfrom\s+$")
_ORIGIN_AFTER = re.compile(r"^\s*se\b")
_DEST_BEFORE = re.compile(r"\b(?:to|for|towards)\s+$")
_DEST_AFTER = re.compile(r"^\s*(?:ko|tak|jana|jaana|jaane|jaakar|ja|jau|jaun)\b")


@dataclass(frozen=True)
class Route:
    origin: str = ""  # IATA code, lowercase ("" = not found)
    destination: str = ""
    ask: str = ""  # a question for the user, worded by code, when anything is missing or unknown
    unknown: tuple[str, ...] = ()  # place names it doesn't know


def resolve_place(text: str) -> str:
    """A place name or a 3-letter code -> its code, or "" when unknown."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if t in _ALIAS:
        return _ALIAS[t]
    return t if t in CODES else ""


def name_of(code: str) -> str:
    names = _CITIES.get(code)
    return names[0].title() if names else code.upper()


def extract_route(text: str) -> Route:
    """Origin and destination from the user's own words. English ("from Delhi to Mumbai", "DEL to BOM") and
    Hinglish ("Dilli se Mumbai", "Mumbai jaana hai Delhi se"). Anything missing, unknown or the same twice asks."""
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    found: list[tuple[int, int, str]] = []  # (start, end, code)
    taken = []
    for m in _PLACE_RX.finditer(t):
        tok = m.group(1)
        code = _ALIAS.get(tok) or (tok if tok in CODES else "")
        if not code:
            continue  # a 3-letter word that isn't a code we know
        if tok in _NOT_PLACES:
            continue
        found.append((m.start(1), m.end(1), code))
        taken.append((m.start(1), m.end(1)))

    # A name the table doesn't know right after from/to, or right before se/ko/tak: ask, never guess.
    unknown = []
    for m in re.finditer(r"\b(?:from|to)\s+([a-z]+)\b|\b([a-z]+)\s+(?:se|ko|tak)\b", t):
        g = 1 if m.group(1) else 2
        w = m.group(g)
        if w in _NOT_PLACES or resolve_place(w) or any(s <= m.start(g) < e for s, e in taken):
            continue
        unknown.append(w)
    unknown = tuple(dict.fromkeys(u for u in unknown if u))
    if unknown:
        return Route(ask=f"I don't know the airport for {', '.join(s.title() for s in unknown)}. "
                         f"Which city or airport code do you mean?", unknown=unknown)

    # keep the first mention of each distinct place, in the order said
    order: list[tuple[int, int, str]] = []
    for s, e, c in found:
        if all(c != x[2] for x in order):
            order.append((s, e, c))
    if len(order) == 0:
        return Route(ask="Which cities should I search flights between?")
    if len(order) == 1:
        c = order[0][2]
        s, e, _ = order[0]
        before, after = t[:s], t[e:]
        if _FROM.search(before) or _ORIGIN_AFTER.match(after):
            return Route(origin=c, ask=f"Where do you want to fly to from {name_of(c)}?")
        return Route(destination=c, ask=f"Where are you flying to {name_of(c)} from?")
    if len(order) > 2:
        return Route(ask="I found more than two places. Which one is the start and which is the end?")

    a, b = order
    def role(item):
        s, e, _ = item
        before, after = t[:s], t[e:]
        if _FROM.search(before) or _ORIGIN_AFTER.match(after):
            return "o"
        if _DEST_BEFORE.search(before) or _DEST_AFTER.match(after):
            return "d"
        return ""
    ra, rb = role(a), role(b)
    if ra == "d" or rb == "o":
        if ra == "o" or rb == "d":
            return Route(ask="Which place is the start and which is the end?")
        a, b = b, a
    o, d = a[2], b[2]
    if o == d:
        return Route(ask="Those are the same place. Where are you flying from and to?")
    return Route(origin=o, destination=d)
