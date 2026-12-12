"""Instant commands: everyday requests code can do with no AI call.

"play tum hi ho on spotify", "volume up", "brightness 60", "pause the video", "t shirts on myntra",
"cheapest flight from Delhi to Patna tomorrow" (a card of flights, flights.py). Words in, command lines out: the lines go through the
same parser, tiers, gate and trace as anything else Files runs (terminal/engine.py).

match(text) is pure (the router calls it). build(ask, home, win) writes the lines; the only thing it
reads from the computer is the current volume, for "louder" and "quieter".

Only a whole request that is clearly one of these is taken. Anything with "this", "that" or "my",
a how-to question, or words that point at a file stays with the model.

A document ("write a 1000 word essay on ... in word") is the one kind that needs the AI, and only to
write the words (terminal/writing.py); the file is made and opened by code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, quote_plus

from . import words as W

_I = re.I
VOLUME_STEP = 15


@dataclass(frozen=True)
class Ask:
    kind: str          # media, volume, brightness, play, shop, flight, open_result, write
    what: str = ""     # what to search for, or what to write about
    site: str = ""
    value: str = ""    # play-pause, next, up, down, a number
    count: int = 0     # words wanted in a document
    form: str = ""     # essay, report, letter ...


_TAIL = re.compile(r"(?:\s+(?:please|pls|plz|for me|right now|now))+$", _I)


def _clean(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip()).rstrip(" .!?")
    m = re.match(W._LEAD, t, _I)
    if m:
        t = t[m.end():]
    return _TAIL.sub("", t).strip(" ,.!?")


# -- media, volume, brightness ---------------------------------------------------------------------------------------
# Bare "next", "skip" and "resume" are left alone: they answer Oculiz's own cards and walkthroughs.
_THING = r"(?: it| (?:the |my )?(?:video|music|song|track|movie|playback))"
_PLAY_PAUSE = re.compile(
    r"^(?:(?:pause|unpause)" + _THING + r"?|resume" + _THING + r"|play[ /-]?pause|"
    r"(?:gaana|gana|music|video) (?:roko|band karo))$", _I)
_NEXT = re.compile(
    r"^(?:(?:play )?(?:the )?next (?:song|track)|skip (?:this |the )?(?:song|track)|agla (?:gaana|gana))$",
    _I)

_PREV = re.compile(
    r"^(?:(?:play )?(?:the )?(?:previous|last) (?:song|track)|(?:go )?back (?:a |one )?(?:song|track)|previous|prev|"
    r"pichla (?:gaana|gana))$", _I)

_VOL = r"(?:(?:the|my) )?(?:(?:system|computer|laptop|pc) )?(?:volume|sound)"
_VOL_SET = re.compile(r"^(?:(?:set|change|turn|put|make) )?" + _VOL + r"(?: (?:to|at))? (\d{1,3}) ?(?:%|percent)?$", _I)
_VOL_UP = re.compile(
    r"^(?:(?:increase|raise|boost|turn up) " + _VOL + r"|turn " + _VOL + r" up|" + _VOL +
    r" (?:up|badhao|badha do)|(?:make it |turn it )?louder)$", _I)
_VOL_DOWN = re.compile(
    r"^(?:(?:decrease|lower|reduce|turn down) " + _VOL + r"|turn " + _VOL + r" down|" + _VOL +
    r" (?:down|kam karo|kam kar do)|(?:make it |turn it )?(?:quieter|softer))$", _I)
_MUTE = re.compile(r"^mute(?: (?:" + _VOL + r"|(?:the |my )?(?:laptop|computer|pc|system|audio)))?$", _I)
_UNMUTE = re.compile(r"^unmute(?: (?:" + _VOL + r"|(?:the |my )?(?:laptop|computer|pc|system|audio)))?$", _I)

_BRI = r"(?:(?:the|my) )?(?:(?:screen|display) )?brightness"
_BRI_SET = re.compile(r"^(?:(?:set|change|turn|put|make) )?" + _BRI + r"(?: (?:to|at))? (\d{1,3}) ?(?:%|percent)?$", _I)
_BRI_UP = re.compile(
    r"^(?:(?:increase|raise|turn up) " + _BRI + r"|turn " + _BRI + r" up|" + _BRI +
    r" (?:up|badhao)|(?:make|turn) (?:the |my )?(?:screen|display) brighter)$", _I)
_BRI_DOWN = re.compile(
    r"^(?:(?:decrease|lower|reduce|turn down|dim) " + _BRI + r"|turn " + _BRI + r" down|" + _BRI +
    r" (?:down|kam karo)|dim (?:the |my )?(?:screen|display)|(?:make|turn) (?:the |my )?(?:screen|display) dimmer)$", _I)


def _device(t: str) -> Ask | None:
    if _PLAY_PAUSE.match(t):
        return Ask("media", value="play-pause")
    if _NEXT.match(t):
        return Ask("media", value="next")
    if _PREV.match(t):
        return Ask("media", value="previous")
    for rx, value in ((_VOL_UP, "up"), (_VOL_DOWN, "down"), (_MUTE, "mute"), (_UNMUTE, "unmute")):
        if rx.match(t):
            return Ask("volume", value=value)
    m = _VOL_SET.match(t)
    if m and int(m.group(1)) <= 100:
        return Ask("volume", value=str(int(m.group(1))))
    for rx, value in ((_BRI_UP, "up"), (_BRI_DOWN, "down")):
        if rx.match(t):
            return Ask("brightness", value=value)
    m = _BRI_SET.match(t)
    if m and int(m.group(1)) <= 100:
        return Ask("brightness", value=str(int(m.group(1))))
    return None


# -- play on a service -------------------------------------------------------------------------------------------------
# name -> (what Oculiz calls it, home page, search link with {q}; "" where the site has no link that fills its search)
SERVICES = {
    "spotify": ("Spotify", "https://open.spotify.com", "https://open.spotify.com/search/{p}"),
    "youtube": ("YouTube", "https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "netflix": ("Netflix", "https://www.netflix.com", "https://www.netflix.com/search?q={q}"),
    "prime": ("Prime Video", "https://www.primevideo.com", "https://www.primevideo.com/search?phrase={q}"),
    "hotstar": ("JioHotstar", "https://www.hotstar.com", "https://www.hotstar.com/in/explore?search_query={q}"),
    "sonyliv": ("Sony LIV", "https://www.sonyliv.com/search", ""),
}
_SERVICE_WORDS = {
    "spotify": "spotify", "youtube": "youtube", "you tube": "youtube", "netflix": "netflix",
    "prime video": "prime", "amazon prime video": "prime", "amazon prime": "prime", "prime": "prime",
    "jiohotstar": "hotstar", "jio hotstar": "hotstar", "disney hotstar": "hotstar", "disney+ hotstar": "hotstar",
    "hotstar": "hotstar", "sonyliv": "sonyliv", "sony liv": "sonyliv",
}
_SVC = "|".join(sorted((re.escape(w) for w in _SERVICE_WORDS), key=len, reverse=True))
_PLAY_ON = re.compile(r"^(?:play|watch|put on|stream) (?P<what>.+?) (?:on|in|from) (?P<svc>" + _SVC + r")(?: app)?$", _I)
_TRAILER = re.compile(r"^(?:play|watch) (?P<what>.+? (?:trailer|teaser))$", _I)
_POINTS = re.compile(r"^(?:it|this|that|these|those|him|her|them)\b|\b(?:this|that) (?:video|song|one)\b", _I)
_ANYTHING = re.compile(r"^(?:some |a |any )?(?:music|songs?|something|anything|videos?)$", _I)


def _title(what: str) -> str:
    w = re.sub(r"^(?:the |a )?(?:song|track|video|movie|show|series|web series)(?: called| named)? ", "", what.strip(),
               flags=_I)
    return re.sub(r"[\"'`“”‘’]", "", w).strip()


def _play(t: str) -> Ask | None:
    m = _PLAY_ON.match(t)
    site = _SERVICE_WORDS[m.group("svc").lower()] if m else ""
    if not m:
        m, site = _TRAILER.match(t), "youtube"
    if not m:
        return None
    what = m.group("what")
    if _POINTS.search(what) or re.match(r"^(?:my|the next|next)\b", what, _I):
        return None  # "play this", "play my liked songs": not a name to search for
    if _ANYTHING.match(what):
        return Ask("play", site=site)
    what = _title(what)
    return Ask("play", what=what, site=site) if what and len(what) <= 100 else None


# -- shopping and food -------------------------------------------------------------------------------------------------
SHOPS = {
    "amazon": ("Amazon", "https://www.amazon.in/s?k={q}"),
    "flipkart": ("Flipkart", "https://www.flipkart.com/search?q={q}"),
    "myntra": ("Myntra", "https://www.myntra.com/{h}?rawQuery={p}"),
    "snapdeal": ("Snapdeal", "https://www.snapdeal.com/search?keyword={q}"),
    "blinkit": ("Blinkit", "https://blinkit.com/s/?q={q}"),
    "swiggy": ("Swiggy", "https://www.swiggy.com/search?query={q}"),
    "zomato": ("Zomato", "https://www.zomato.com/search?q={q}"),
}
_SHOP = "|".join(SHOPS)
_BUY = (r"(?:search(?: for)?|find(?: me)?|look for|show(?: me)?|get(?: me)?|give me|i (?:want|need)(?: to (?:buy|order))?|"
        r"buy(?: me)?|order(?: me)?|shop for)")
_SHOP_AT_END = re.compile(r"^" + _BUY + r" (?P<what>.+?) (?:on|from|at) (?P<site>" + _SHOP + r")(?:\.com|\.in)?$", _I)
_SHOP_FIRST = re.compile(r"^(?:search|check|look) (?P<site>" + _SHOP + r")(?:\.com|\.in)? for (?P<what>.+)$", _I)
# About something the user already has (an order, a bill, a mail): never a new search.
_THEIRS = re.compile(r"\b(?:my|orders?|invoices?|receipts?|bills?|refunds?|returns?|packages?|parcels?|deliver(?:y|ies)|"
                     r"statements?|e-?mails?|mails?|files?|pdfs?|documents?|account|password|cart|wishlist)\b", _I)


def _shop(t: str) -> Ask | None:
    m = _SHOP_AT_END.match(t) or _SHOP_FIRST.match(t)
    if not m:
        return None
    what = re.sub(r"^(?:(?:some|a few|a couple of|a|an|the|good|nice)\s+)+", "", m.group("what").strip(), flags=_I)
    what = re.sub(r"[\"'`“”‘’]", "", what).strip()
    if not what or len(what) > 100 or _THEIRS.search(m.group("what")) or _POINTS.search(what):
        return None
    return Ask("shop", what=what, site=m.group("site").lower())


# -- flights -----------------------------------------------------------------------------------------------------------
_FLIGHT = re.compile(r"\bflights?\b", _I)
_FLIGHT_WANT = re.compile(r"^(?:search|find|show|get|give|check|look|book|cheap|cheapest|flights?|i (?:want|need)|"
                          r"what(?:'s| is| are) the cheapest)\b", _I)
_FLIGHT_NOT = re.compile(r"\b(?:cancel|refund|status|delayed|check[ -]?in|boarding|booking|my flights?|simulator|mode|"
                         r"e-?mail|ticket i|invoice)\b", _I)


def _trip(text: str):
    """(origin, destination, day) read from the words by the executor's own flight helpers, or None."""
    from ..autopilot.recipes import dates, places
    from .. import flights

    text = flights.COUNT.sub("flights", text)  # "top 3 flights": the 3 is not a date
    text = re.sub(r"\bfor (?=[a-z ]{3,30}? to )", "from ", text, flags=_I)  # "a flight for Delhi to Patna"
    route = places.extract_route(text)
    if route.ask or not route.origin or not route.destination:
        return None
    day = dates.parse_date(text, dates.ist_today())
    if day.ask or day.date is None:
        return None
    return route.origin, route.destination, day.date


def _flight(t: str) -> Ask | None:
    if not _FLIGHT.search(t) or not _FLIGHT_WANT.match(t) or _FLIGHT_NOT.search(t) or _trip(t) is None:
        return None
    return Ask("flight", what=t)


# "open it" right after a card of flights. Only taken while there is one (router, build).
_OPEN_RESULT = re.compile(
    r"^(?:(?:open|show)(?: me)? (?:it|that|that page|the page|the website|the webpage|the link|the source|"
    r"the (?:flight|flights) (?:page|website)|the (?:first|second|third|fourth|fifth|cheapest)(?: one| flight)?)"
    r"(?: in (?:the |my )?browser)?|book (?:it|now|that|the (?:first|cheapest)(?: one| flight)?))$", _I)


# -- documents ---------------------------------------------------------------------------------------------------------
_FORM = r"(?P<form>essay|article|report|letter|story|speech|blog(?: post)?|document|note|summary|application)"
_WRITE = re.compile(
    r"^(?:write|draft|compose|prepare|make|create)(?: me)?(?: an?| the)?"
    r"(?: (?P<n>\d{2,5})[ -]?words?)?(?: (?:detailed|short|long|formal|simple))? " + _FORM +
    r"(?: of (?P<n2>\d{2,5}) words)? (?:on|about|explaining|for|regarding) (?P<topic>.+)$", _I)
_WRITE_THAT = re.compile(
    r"^(?:write|put|save|make)(?: me)? (?:that|the|this) " + _FORM + r" (?:in|into|as|to) (?:an? )?"
    r"(?:(?:ms|microsoft) )?(?:word(?: (?:file|doc|document))?|docx)$", _I)
_AS_WORD = re.compile(
    r"(?:[,.]? (?:and )?(?:(?:give|save|put|send)(?: me)?(?: it| that)? )?(?:in|into|as|to)(?: an?| the)? |"
    r"[,.]? (?:and )?(?:give|send)(?: me)?(?: that| the| an?)? )"
    r"(?:(?:ms|microsoft) )?(?:word(?: (?:file|doc|document))?|docx(?: file)?)(?: file| format)?$", _I)
LONG_ENOUGH = 150  # words: more than anyone wants read aloud, so it becomes a file even without "in word"


def _write(t: str) -> Ask | None:
    m = _WRITE_THAT.match(t)
    if m:
        return Ask("write", form=m.group("form").lower())  # the topic comes from the task (engine)
    as_word = _AS_WORD.search(t)
    body = t[:as_word.start()].strip(" ,.") if as_word else t
    m = _WRITE.match(body)
    if not m:
        return None
    count = int(m.group("n") or m.group("n2") or 0)
    if not as_word and count < LONG_ENOUGH:
        return None
    return Ask("write", what=m.group("topic").strip(), count=count, form=m.group("form").lower())


# -- the whole thing ---------------------------------------------------------------------------------------------------
def match(text: str) -> Ask | None:
    """What these words ask for, when it is clearly one of the instant kinds. Pure."""
    raw = (text or "").strip()
    if not raw or len(raw) > 400 or W._GUIDE.search(raw):
        return None
    t = _clean(raw)
    if not t:
        return None
    if _OPEN_RESULT.match(t):
        return Ask("open_result")
    return _write(t) or (None if len(t) > 160 else _device(t) or _play(t) or _shop(t) or _flight(t))


def _block(line: str, win: bool) -> str:
    return f"```{'powershell' if win else 'bash'}\n{line}\n```"


def _say(line: str) -> str:
    return f"\nnote({line!r})\ndone"


def build(ask: Ask, win: bool):
    """The command lines for an Ask (terminal/rules.Rules), or None to leave it to the model."""
    from ..platform import recipes
    from .rules import Rules, _open_url

    if ask.kind == "media":
        return Rules("media", [_block(f"oculiz media {ask.value}", win)])
    if ask.kind == "brightness":
        return Rules("brightness", [_block(f"oculiz setting brightness {ask.value}", win)])
    if ask.kind == "volume":
        value = ask.value
        if value in ("up", "down", "unmute"):
            try:
                now = int(float(recipes.runner().read("volume")))
            except Exception:  # no way to read it here: the model path answers
                return None
            value = str(max(0, min(100, now + VOLUME_STEP if value == "up" else
                                   now - VOLUME_STEP if value == "down" else max(now, 30))))
        elif value == "mute":
            value = "0"
        return Rules("volume", [_block(f"oculiz setting volume {value}", win)])
    if ask.kind == "play":
        name, home, search = SERVICES[ask.site]
        if not ask.what:
            return Rules("play", [_open_url(home, win)])
        if not search:
            return Rules("play", [_open_url(home, win) + _say(f"Type {ask.what} in {name}'s search box.")])
        url = search.format(q=quote_plus(ask.what), p=quote(ask.what, safe=""))
        return Rules("play", [_open_url(url, win) + _say(
            f"That's {name}'s search for {ask.what}. Pick the one you want to play it.")])
    if ask.kind == "shop":
        name, search = SHOPS[ask.site]
        url = search.format(q=quote_plus(ask.what), p=quote(ask.what, safe=""),
                            h=quote(re.sub(r"\s+", "-", ask.what.lower()), safe="-"))
        return Rules("shop", [_open_url(url, win) + _say(
            f"For a narrower list, say it in one go with a size, budget or brand: black {ask.what} under 800 on {name}.")])
    if ask.kind == "flight":
        from .. import flights
        from ..autopilot.recipes import places

        trip = _trip(ask.what)
        if trip is None:
            return None
        origin, destination, day = trip
        city = places.name_of(destination)
        names = tuple(dict.fromkeys([city, *(n.title() for n in places._CITIES.get(destination, ()))]))
        return Rules("flights", [_open_url(flights.url(origin, destination, day), win)], query={
            "from": places.name_of(origin), "to": city, "names": names, "day": day, "rows": flights.count(ask.what)})
    if ask.kind == "open_result":
        from .. import flights

        page = flights.recent()
        return Rules("open_result", [_open_url(page, win) + _say("Pick your flight on that page to book it.")]) \
            if page else None
    if ask.kind == "write":
        return Rules("write_doc", [], query={"topic": ask.what, "words": ask.count, "form": ask.form})
    return None
