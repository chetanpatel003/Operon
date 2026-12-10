"""Generic "search a site" recipe: a code-built search link from the user's own words, then read the results.

No model call. Only sites whose search link is known (links.SEARCH_SITES); any other site asks, a domain is never
guessed. The query is made only of the user's words, so the link is theirs (F117). The results are page text (DATA):
shown as text, never followed. A CAPTCHA or sign-in goes to the user. Unreadable results give the link, no guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from .. import errors
from ..driver import Driver
from ..protocols import Asker
from ..types import Command, CommandKind, Source
from . import answer_card as ac
from . import links
from .flight import blocked_by

MAX_RESULTS = 5
MAX_LINE = 120

ASK, ASK_LINK, TO_USER, UNREADABLE, FAILED, RESULTS = "ask", "ask_link", "to_user", "unreadable", "failed", "results"

_SITE_RX = "|".join(sorted(links.SEARCH_SITES, key=len, reverse=True))
_FILLER = r"(?:please|pls|zara|mujhe|me|for me|karo|kar do|karna|dhundo|dhoondo|dhundho|dikhao|batao|chahiye|search|find|look up|google it)"
_PATTERNS = (
    # search youtube for lofi beats / search on amazon for usb cable
    re.compile(rf"\bsearch\s+(?:on\s+|in\s+)?(?P<site>{_SITE_RX})(?:\.\w+)?\s+(?:for\s+)?(?P<q>.+)$"),
    # find lofi beats on youtube / lofi beats on youtube
    re.compile(rf"^(?:search\s+|find\s+|look up\s+)?(?:for\s+)?(?P<q>.+?)\s+(?:on|in|at)\s+(?P<site>{_SITE_RX})(?:\.\w+)?\s*$"),
    # Hinglish: youtube pe lofi beats search karo / amazon par usb cable dhundo
    re.compile(rf"^(?P<site>{_SITE_RX})(?:\.\w+)?\s+(?:pe|par|mein|me|per)\s+(?P<q>.+?)\s*(?:search|dhundo|dhoondo|dhundho|dikhao|karo|kar do)?\s*(?:karo|do)?$"),
    # Hinglish: lofi beats youtube pe search karo
    re.compile(rf"^(?P<q>.+?)\s+(?P<site>{_SITE_RX})(?:\.\w+)?\s+(?:pe|par|mein|per)\b.*$"),
)


@dataclass(frozen=True)
class SearchAsk:
    site: str = ""
    query: str = ""
    ask: str = ""


def extract_search(user_text: str) -> SearchAsk:
    """The site and the search words, from the user's own words. A site we don't know, or no search words, asks."""
    t = re.sub(r"\s+", " ", (user_text or "").strip().lower()).strip(" .!?")
    for rx in _PATTERNS:
        m = rx.search(t)
        if not m:
            continue
        q = re.sub(rf"^(?:{_FILLER}\s+)+|(?:\s+{_FILLER})+$", "", m.group("q")).strip(" '\"")
        if q:
            return SearchAsk(site=m.group("site"), query=q) if len(q) <= links.MAX_QUERY else \
                SearchAsk(ask="That search is too long. What are the main words to search for?")
    if re.search(r"\b(?:search|find|look up|dhundo|dhoondo)\b", t):
        return SearchAsk(ask="Which site should I search, and for what? I can search " +
                             ", ".join(sorted(links.SEARCH_SITES)) + ".")
    return SearchAsk(ask="What should I search for, and on which site?")


@dataclass
class SearchResult:
    status: str
    results: tuple[str, ...] = ()
    card: Optional[ac.AnswerCard] = None
    question: str = ""
    reason: str = ""
    line: str = ""
    link: str = ""
    card_text: str = ""
    commands: list[Command] = field(default_factory=list)
    source: Source = Source.USER


def parse_results(data_text: str) -> list[str]:
    """Result entries from a page's text: each blank-line separated block's first two lines, trimmed. Empty when the
    page has no text blocks at all (then the recipe says it couldn't read them)."""
    out = []
    for b in re.split(r"\n\s*\n", data_text or ""):
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 2:  # a lone word is a menu item or a heading, not a result
            continue
        s = " — ".join(lines[:2])
        out.append(s if len(s) <= MAX_LINE else s[:MAX_LINE - 1].rstrip() + "…")
    return out[:MAX_RESULTS]


def build_card(site: str, query: str, results: tuple[str, ...]) -> ac.AnswerCard:
    host = links.SEARCH_SITES[site][0].removeprefix("www.")
    rows = [f"{i}. {r}" for i, r in enumerate(results, 1)]
    # Only "Search again": opening a result or filtering isn't something this recipe can do (F122's rule).
    return ac.AnswerCard("\n".join([f'Top results for "{query}" on {host}:', *rows]), (ac.SEARCH_AGAIN_ACTION,))


async def search_site(driver: Driver, user_text: str, today: date, *, came_from: Source = Source.USER,
                      asker: Optional[Asker] = None) -> SearchResult:
    ask = extract_search(user_text)
    if ask.ask:
        return SearchResult(ASK, question=ask.ask)
    link = links.build_search_link(ask.site, ask.query)
    res = SearchResult(RESULTS, link=link)
    chk = links.check_link(link, user_text, today, came_from)
    res.source = chk.source
    if chk.ask:
        ok = asker is not None and (await asker.ask(chk.card_text, ("Open it", "Cancel"))) == "Open it"
        if not ok:
            res.status, res.reason, res.card_text, res.line = ASK_LINK, chk.reason, chk.card_text, errors.line(errors.NEEDS_CONFIRM)
            return res
    cmd = Command(CommandKind.OPEN_URL, url=link)
    res.commands.append(cmd)
    r = await driver.act(cmd)
    if not r.ok:
        res.status, res.reason, res.line = FAILED, r.reason, errors.line(r.reason)
        return res
    obs = await driver.observe()
    why = blocked_by(obs)
    if why:
        res.status, res.reason, res.line = TO_USER, why, errors.line(why)
        return res
    found = parse_results(obs.data_text)
    if not found:
        res.status = UNREADABLE
        res.line = f"I couldn't read the results on the page. You can open them yourself: {link}"
        return res
    res.results = tuple(found)
    res.card = build_card(ask.site, ask.query, res.results)
    return res
