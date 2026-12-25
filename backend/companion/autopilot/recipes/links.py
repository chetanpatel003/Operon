"""Code-built links, and whose they are (the F117 rule).

A link is the user's only if every piece of data in it is in the user's own words. A link whose data came from page
text (or can't be traced to the user's words) is not: opening it asks, and the card names the source. The check never
trusts a label: it re-reads the link and compares it with what the user said (check_link).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Optional
from urllib.parse import parse_qs, quote_plus, urlsplit

from ....same_name import words
from .. import errors
from ..types import Source
from . import dates, places

FLIGHT_HOST = "www.skyscanner.co.in"
_FLIGHT_BASE = "https://www.skyscanner.co.in/transport/flights/{o}/{d}/{ymd}/?adultsv2=1&cabinclass=economy&rtn=0"
_FLIGHT_PATH = re.compile(r"^/transport/flights/([a-z]{3})/([a-z]{3})/(\d{6})/?$")

# Sites whose own search link is known. A site not listed here asks: a domain is never guessed.
SEARCH_SITES: dict[str, tuple[str, str]] = {  # name -> (host, template with {q})
    "amazon": ("www.amazon.in", "https://www.amazon.in/s?k={q}"),
    "flipkart": ("www.flipkart.com", "https://www.flipkart.com/search?q={q}"),
    "youtube": ("www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "google": ("www.google.com", "https://www.google.com/search?q={q}"),
    "wikipedia": ("en.wikipedia.org", "https://en.wikipedia.org/w/index.php?search={q}"),
    "myntra": ("www.myntra.com", "https://www.myntra.com/{q}"),
}
_SEARCH_PARAM = {"www.amazon.in": "k", "www.flipkart.com": "q", "www.youtube.com": "search_query",
                 "www.google.com": "q", "en.wikipedia.org": "search"}
MAX_QUERY = 100  # characters (the gate asks over this)


class BadLinkData(ValueError):
    """A piece of link data that isn't valid (a code that isn't a code, a query that is empty)."""


def build_flight_link(origin: str, destination: str, day: date) -> str:
    o, d = (origin or "").lower(), (destination or "").lower()
    if not (re.fullmatch(r"[a-z]{3}", o) and re.fullmatch(r"[a-z]{3}", d)) or o == d:
        raise BadLinkData("origin and destination must be two different 3-letter codes")
    return _FLIGHT_BASE.format(o=o, d=d, ymd=dates.yymmdd(day))


def build_search_link(site: str, query: str) -> str:
    key = (site or "").strip().lower()
    key = re.sub(r"^www\.|\.(?:com|in|org|co\.in)$", "", key)
    if key not in SEARCH_SITES:
        raise BadLinkData("unknown site")
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q or len(q) > MAX_QUERY:
        raise BadLinkData("empty or too long a search")
    return SEARCH_SITES[key][1].format(q=quote_plus(q) if key != "myntra" else quote_plus(q).replace("+", "-"))


@dataclass(frozen=True)
class LinkCheck:
    source: Source  # USER: the user's own link; PAGE: it came from page text or can't be traced to the user
    ask: bool
    reason: str = ""  # errors.FROM_PAGE when it asks
    card_text: str = ""  # worded by code, names the source and the site (host only)


def _said(q: str, user_text: str) -> bool:
    """Every word of the search is the user's, in any script (bug 141); one with no words ("❤️") is said as it is."""
    return set(words(q)) <= set(words(user_text)) if words(q) else q in (user_text or "")


def _user_link(source=Source.USER) -> LinkCheck:
    return LinkCheck(Source.USER, False)


def _page_link(url: str, came_from: Source) -> LinkCheck:
    host = urlsplit(url).hostname or "a site"
    src = "the screen" if came_from == Source.SCREEN else "the page"
    return LinkCheck(came_from if came_from in (Source.PAGE, Source.SCREEN) else Source.PAGE, True, errors.FROM_PAGE,
                     f"This link came from {src}, not from you: {host}. Open it?")


def check_link(url: str, user_text: str, today: date, came_from: Source = Source.USER) -> LinkCheck:
    """Is this link the user's? Only when its data is in the user's own words (the F117 rule).

    came_from says where the idea for the link came from. A link whose idea came from page or screen text always
    asks and names that source, even if its data happens to match. Otherwise the link is re-read and compared with
    the user's words: a flight link must carry the route and the day they said; a search link must be one of the
    known sites' own search links with a query made only of their words. Any other link asks."""
    if came_from in (Source.PAGE, Source.SCREEN):
        return _page_link(url, came_from)
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname:
        return _page_link(url, Source.PAGE)
    host = parts.hostname.lower()

    if host == FLIGHT_HOST:
        m = _FLIGHT_PATH.match(parts.path)
        if not m:
            return _page_link(url, Source.PAGE)
        o, d, ymd = m.groups()
        route = places.extract_route(user_text)
        when = dates.parse_date(user_text, today)
        if (route.origin, route.destination) == (o, d) and when.date and dates.yymmdd(when.date) == ymd:
            return _user_link()
        return _page_link(url, Source.PAGE)

    param = _SEARCH_PARAM.get(host)
    if param:
        q = (parse_qs(parts.query).get(param) or [""])[0]
        if q and _said(q, user_text) and len(q) <= MAX_QUERY:
            return _user_link()
        return _page_link(url, Source.PAGE)
    return _page_link(url, Source.PAGE)
