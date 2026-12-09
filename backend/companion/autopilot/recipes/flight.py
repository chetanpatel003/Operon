"""Flight search recipe: no model call for the known part (docs/ui-executor-design.md, "Recipes").

Code reads the places and the day from the user's own words, builds the pre-filled results link, opens it through the
Driver, reads the result cards from the page's text (DATA, never instructions) and returns the cheapest few for an
answer card. It fails closed: a page it can't read completely gives "couldn't read the results" and the link, never a
guessed price or flight. A CAPTCHA or a sign-in goes to the user. "Book" always asks first (Tier 3); the recipe never
pays or fills anything.

It calls the Driver protocol and returns results and Commands; it imports no UIX-A or UIX-B code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from .. import errors
from ..driver import Driver
from ..protocols import Asker
from ..types import Command, CommandKind, Control, Observation, Source, Tier
from . import answer_card as ac
from . import dates, links, places

CHEAPEST = 3  # how many flights the card shows
MIN_PRICE, MAX_PRICE = 300, 2_000_000  # rupees; outside this the page text isn't a fare we trust

# statuses
RESULTS = "results"
ASK = "ask"  # a question for the user: a place or a day it needs
ASK_LINK = "ask_link"  # the link isn't the user's (F117): a card first
TO_USER = "to_user"  # a CAPTCHA or a sign-in: over to the user
UNREADABLE = "unreadable"  # the results page didn't parse completely
FAILED = "failed"  # the Driver couldn't open the page

_CAPTCHA = re.compile(r"captcha|i'?m not a robot|are you a person or a robot|verify (?:that )?you(?:'re| are) (?:a )?human|"
                      r"press (?:and|&) hold", re.I)
_SIGN_IN_TITLE = re.compile(r"\b(?:sign[ -]?in|log[ -]?in|log[ -]?on)\b", re.I)

_TIME = re.compile(r"^(\d{1,2}):(\d{2})\s*[–—-]\s*(\d{1,2}):(\d{2})(?:\s*\+(\d))?$")
_DURATION = re.compile(r"^(?:(\d{1,2})\s*h)?\s*(?:(\d{1,2})\s*m)?$", re.I)
_STOPS = re.compile(r"^(?:direct|non-?\s?stop|(\d)\s*stops?)$", re.I)
_PRICE = re.compile(r"₹\s?([\d,]+)")
_ACTION = re.compile(r"^(?:select|book|view deal|choose)\b", re.I)  # a card's own button label (its price must still agree)


@dataclass(frozen=True)
class Flight:
    airline: str
    depart: str  # "06:15"
    arrive: str  # "08:30" (+1 when it lands the next day)
    duration: str  # "2h 15m"
    stops: int  # 0 = non-stop
    price: int  # rupees

    @property
    def price_text(self) -> str:
        return "₹{:,}".format(self.price)

    @property
    def stops_text(self) -> str:
        return "non-stop" if self.stops == 0 else f"{self.stops} stop" + ("s" if self.stops > 1 else "")


@dataclass
class FlightResult:
    status: str
    flights: tuple[Flight, ...] = ()
    card: Optional[ac.AnswerCard] = None
    question: str = ""  # ASK
    reason: str = ""  # an errors code for TO_USER / ASK_LINK / FAILED
    line: str = ""  # one line for the user, written by code
    link: str = ""
    card_text: str = ""  # ASK_LINK: the card's words (names the source)
    commands: list[Command] = field(default_factory=list)  # what the recipe asked the Driver to do
    source: Source = Source.USER  # of the link
    bookable: dict = field(default_factory=dict)  # flight index -> the control's ref to click


# -- reading the page ------------------------------------------------------------------------------------------


def _fail_closed(blocks_with_price: int, flights: list) -> Optional[list]:
    return flights if flights and len(flights) == blocks_with_price else None


def parse_flights(data_text: str) -> Optional[list[Flight]]:
    """The result cards in a page's text, or None when it can't be read completely.

    A card is a block of lines (blank-line separated) with a rupee price. Every card with a price must give its
    airline, times, duration, stops and one price, or the whole page is unreadable: one misread card could hide the
    cheapest. Blocks without a price (menus, ads, sponsored text, anything a page says) are ignored, never followed."""
    blocks = [b for b in re.split(r"\n\s*\n", data_text or "") if "₹" in b]
    flights: list[Flight] = []
    for b in blocks:
        f = _parse_block(b)
        if f is None:
            return None
        flights.append(f)
    return _fail_closed(len(blocks), flights)


def _parse_block(block: str) -> Optional[Flight]:
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    prices = {m.group(1) for ln in lines for m in _PRICE.finditer(ln)}
    if len(prices) != 1:
        return None
    price = int(next(iter(prices)).replace(",", "") or 0)
    if not MIN_PRICE <= price <= MAX_PRICE:
        return None
    times = dur = stops = None
    rest = []
    for ln in lines:
        if _ACTION.match(ln):
            continue
        if _PRICE.search(ln):
            if not re.fullmatch(r"₹\s?[\d,]+(?:\s*(?:per person|total|pp))?", ln, re.I):
                return None
            continue
        m = _TIME.match(ln)
        if m and times is None:
            times = m
        elif _STOPS.match(ln) and stops is None:
            stops = 0 if not _STOPS.match(ln).group(1) else int(_STOPS.match(ln).group(1))
        elif _DURATION.match(ln) and ln and re.search(r"\d", ln) and dur is None:
            dur = ln
        else:
            rest.append(ln)
    if times is None or dur is None or stops is None or len(rest) != 1 or not 2 <= len(rest[0]) <= 40:
        return None
    h1, m1, h2, m2, plus = times.groups()
    if int(h1) > 23 or int(h2) > 23 or int(m1) > 59 or int(m2) > 59:
        return None
    arrive = f"{int(h2):02d}:{m2}" + (f" +{plus}" if plus else "")
    dm = re.sub(r"\s+", "", dur.lower())
    dur_text = re.sub(r"^(\d+)h(\d+)m$", r"\1h \2m", dm)
    return Flight(rest[0], f"{int(h1):02d}:{m1}", arrive, dur_text, stops, price)


def cheapest(flights: list[Flight], n: int = CHEAPEST) -> tuple[Flight, ...]:
    return tuple(sorted(flights, key=lambda f: (f.price, f.stops, f.depart))[:n])


def blocked_by(obs: Observation) -> str:
    """errors.CAPTCHA or errors.SIGN_IN when the page needs the user, else "". A "Log in" link in a results page's menu
    is not a sign-in page: that needs a password field or a sign-in title."""
    names = " ".join(c.name for c in obs.controls)
    if _CAPTCHA.search(f"{obs.title}\n{obs.data_text}\n{names}"):
        return errors.CAPTCHA
    if any(c.secure for c in obs.controls) or _SIGN_IN_TITLE.search(obs.title or ""):
        return errors.SIGN_IN
    return ""


def _bookable(obs: Observation, flights: tuple[Flight, ...]) -> dict[int, int]:
    """For each flight, the ref of the button that picks it (named with its airline and departure time), if the
    page has one. Book is offered only when every flight shown has one."""
    out: dict[int, int] = {}
    for i, f in enumerate(flights):
        for c in obs.controls:
            if c.role == "button" and f.airline.lower() in c.name.lower() and f.depart in c.name \
                    and "disabled" not in c.state and not c.secure:
                out[i] = c.ref
                break
    return out


# -- the card ---------------------------------------------------------------------------------------------------


def build_card(o: str, d: str, day: date, flights: tuple[Flight, ...], can_book: bool) -> ac.AnswerCard:
    head = f"Cheapest flights {places.name_of(o)} to {places.name_of(d)}, {day.strftime('%a')} {day.day} " \
           f"{day.strftime('%b %Y')}:"
    rows = [f"{i}. {f.airline}, {f.depart}–{f.arrive}, {f.duration}, {f.stops_text}, {f.price_text}"
            for i, f in enumerate(flights, 1)]
    foot = "Prices are as Skyscanner showed them just now and can change."
    actions = ((ac.BOOK_ACTION,) if can_book else ()) + (ac.SEARCH_AGAIN_ACTION,)
    return ac.AnswerCard("\n".join([head, *rows, foot]), actions)


# -- the recipe -------------------------------------------------------------------------------------------------


async def search_flights(driver: Driver, user_text: str, today: date, *, came_from: Source = Source.USER,
                         asker: Optional[Asker] = None) -> FlightResult:
    """Search flights from the user's own words. No model call. `today` is the user's date in IST."""
    route = places.extract_route(user_text)
    if not (route.origin and route.destination):
        return FlightResult(ASK, question=route.ask)
    when = dates.parse_date(user_text, today)
    if when.date is None:
        return FlightResult(ASK, question=when.ask)
    link = links.build_flight_link(route.origin, route.destination, when.date)
    res = FlightResult(RESULTS, link=link)

    chk = links.check_link(link, user_text, today, came_from)
    res.source = chk.source
    if chk.ask:  # F117: a link whose data came from page text asks, naming the source
        ok = asker is not None and (await asker.ask(chk.card_text, ("Open it", "Cancel"))) == "Open it"
        if not ok:
            res.status, res.reason, res.card_text, res.line = ASK_LINK, chk.reason, chk.card_text, errors.line(errors.NEEDS_CONFIRM)
            return res

    open_cmd = Command(CommandKind.OPEN_URL, url=link)
    res.commands.append(open_cmd)
    r = await driver.act(open_cmd)
    if not r.ok:
        res.status, res.reason, res.line = FAILED, r.reason, errors.line(r.reason)
        return res

    obs = await driver.observe()
    flights = parse_flights(obs.data_text) if not blocked_by(obs) else None
    if flights is None and not blocked_by(obs):
        wait = Command(CommandKind.WAIT_FOR, text="₹")  # the results can load a moment after the page
        res.commands.append(wait)
        if (await driver.act(wait)).ok:
            obs = await driver.observe()
            flights = parse_flights(obs.data_text)
    why = blocked_by(obs)
    if why:
        res.status, res.reason, res.line = TO_USER, why, errors.line(why)
        return res
    if not flights:
        res.status = UNREADABLE
        res.line = f"I couldn't read the results on the page. You can open them yourself: {link}"
        return res

    shown = cheapest(flights)
    res.flights = shown
    res.bookable = _bookable(obs, shown)
    res.card = build_card(route.origin, route.destination, when.date, shown, len(res.bookable) == len(shown))
    return res


@dataclass(frozen=True)
class RecipeStep:
    """A command a recipe wants run, with the lowest tier Check must give it (Check may only raise it)."""
    command: Command
    min_tier: Tier
    card_text: str = ""  # worded by code, for a Tier.ASK step
    source: Source = Source.USER


def book_step(result: FlightResult, index: int) -> Optional[RecipeStep]:
    """"Book" for flight number `index` (0-based): the click on that flight's own button, always Tier ASK, with a card
    worded by code. None when that flight has no button (the card doesn't offer Book then). It only picks the flight;
    it never pays or fills in anything (a payment page goes to the user)."""
    ref = result.bookable.get(index)
    if ref is None or index >= len(result.flights):
        return None
    f = result.flights[index]
    text = (f"Pick the {f.airline} flight at {f.depart} for {f.price_text} on the booking site? "
            f"I won't pay or enter any details: that part is yours.")
    return RecipeStep(Command(CommandKind.CLICK, ref=ref), Tier.ASK, text, Source.USER)


async def search_again(driver: Driver, new_words: str, today: date, **kw) -> FlightResult:
    """The card's "Search again": the same recipe on new words (the user says what to change, in their own words).
    It is the handler behind the card's Search again action, so the card never offers more than this."""
    return await search_flights(driver, new_words, today, **kw)
