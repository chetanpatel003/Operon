"""The background lane: this computer and its players, done by the system's own controls.

"how much RAM is being used", "dark mode on and volume 30", "snap Chrome left and Word right", "skip ahead 30 seconds",
"play my Gym playlist". No mouse, no keyboard, no picture of the screen: the user keeps working while it happens, and
nothing they type or click stops it.

One grammar, two ways in:
  - the user's own words, before any model call (match(); every part must be understood, or None and the planner decides);
  - the planner's `pc "<command>"` line, for any other wording or language, in this same grammar (PLANNER_HELP).

Each Call is carried out by the platform layer (Windows and macOS): platform/recipes.py (settings, through act() and
the gate, so "undo that" works), media.py and spotify.py (players), arrange.py (windows), system.py and health.py (facts)."""

from __future__ import annotations

import asyncio
import re
import sys
import time
from dataclasses import dataclass
from typing import Optional

MAX_PARTS = 5


@dataclass(frozen=True)
class Call:
    kind: str        # set | info | media | window | spotify | page
    what: str        # set: the recipe; info: the fact; media: the action; window: where; spotify: the kind to play
    value: str = ""  # set: the value; media: seconds, on, off; spotify: the name; window: "app" for an app's name only
    app: str = ""    # media: the player; window: the app ("" the one in front, "*" every window)


@dataclass(frozen=True)
class Outcome:
    ok: bool
    line: str
    unsure: bool = False  # it couldn't be done here, but the screen way may (the planner decides)
    missing: bool = False  # the app it is about has no window open


# -- the words -------------------------------------------------------------------------------------------------------------
_NUMBERS = {"zero": 0, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
            "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "half": 50, "max": 100,
            "maximum": 100, "full": 100, "min": 0, "minimum": 0, "a minute": 60, "one minute": 60}
_N = r"(?P<n>\d{1,3}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_PC = r"(?:\s*(?:percent|%))?"
_UP = r"(?:increase|raise|turn\s+up|up|boost|bump\s+up|bump)"
_DOWN = r"(?:decrease|reduce|lower|turn\s+down|down|drop|cut)"
_VOL = r"(?:(?:the|my|pc|system|computer)\s+)*(?:volume|sound|audio)(?:\s+level)?"
_BRI = r"(?:(?:the|my|screen|display|monitor)\s+)*brightness(?:\s+level)?"

# Filler in a question about this computer; what is left decides the fact. "how much RAM do I need" keeps "need": the
# planner answers that one.
_FILL = set("how much many what whats what's is are the my me of being be used consumed consuming using use usage in i do does have has "
            "free left available there on this pc computer laptop system machine right now currently current tell show "
            "check percent percentage total got all level at a an it s status amount see give please and kitna kitni "
            "kitne hai mera meri mere batao remaining any getting by to taken up across each connected ho raha rahi rahe".split())
_FACTS = (
    ("ram", {"ram", "memory"}), ("disk", {"disk", "disks", "drive", "drives", "space", "storage", "ssd", "hdd", "hard"}),
    ("cpu", {"cpu", "processor", "load"}), ("battery", {"battery", "charge", "charging", "plugged"}),
    ("network", {"ip", "address", "wifi", "wi-fi", "network", "which", "name"}),
    ("uptime", {"uptime"}), ("volume", {"volume"}), ("brightness", {"brightness", "screen"}),
    ("dark_mode", {"dark", "mode", "theme"}), ("bluetooth", {"bluetooth"}),
)
_FACT_NEEDS = {"network": {"ip", "wifi", "wi-fi", "network"}, "brightness": {"brightness"}, "dark_mode": {"dark"},
               "battery": {"battery"}, "cpu": {"cpu", "processor"},
               "disk": {"disk", "disks", "drive", "drives", "space", "storage", "ssd", "hdd"}}
_TOP = re.compile(r"^(?:(?:what|which)(?:\s+(?:app|apps|program|programs|process|processes))?(?:\s+(?:is|are|'s))?|what's|"
                  r"whats|show(?:\s+me)?)\s+(?:the\s+)?(?:apps?\s+|programs?\s+)?(?:(?:using|eating|taking|hogging|consuming)"
                  r"\s+(?:up\s+)?(?:(?:the\s+)?most\s+|(?:up\s+)?(?:all\s+)?(?:of\s+)?(?:my\s+|the\s+)?)?"
                  r"|slowing\s+down\s+my\s+)(?P<w>ram|memory|cpu|processor|pc|computer|laptop)$")

_SPLIT = re.compile(r"\s*(?:[,;]|\band\s+then\b|\bthen\b|\band\s+also\b|\band\b|\baur\b|&)\s*")
_HEAD = re.compile(r"^(?:(?:hey|ok|okay|oculiz|please|pls|can\s+you|could\s+you|would\s+you|will\s+you|just|also|now|go\s+ahead\s+and|"
                   r"i\s+want\s+(?:you\s+)?to|i'd\s+like\s+(?:you\s+)?to|let's)[\s,]+)+")
_TAIL = re.compile(r"(?:[\s,]+(?:please|pls|for\s+me|right\s+now|now|thanks|thank\s+you|karo|kar\s+do|kardo|on\s+my\s+(?:pc|computer|laptop)|"
                   r"in\s+the\s+background))+$")

_WHERE = (  # longest first
    ("other screen", r"(?:the\s+|my\s+)?(?:other|second|next|external|left|right)\s+(?:screen|monitor|display)"),
    ("left two thirds", r"left\s+two[\s-]thirds"), ("right two thirds", r"right\s+two[\s-]thirds"),
    ("left third", r"left\s+third"), ("middle third", r"(?:middle|center|centre)\s+third"), ("right third", r"right\s+third"),
    ("top left", r"(?:top|upper)[\s-]left(?:\s+(?:corner|quarter))?"), ("top right", r"(?:top|upper)[\s-]right(?:\s+(?:corner|quarter))?"),
    ("bottom left", r"(?:bottom|lower)[\s-]left(?:\s+(?:corner|quarter))?"),
    ("bottom right", r"(?:bottom|lower)[\s-]right(?:\s+(?:corner|quarter))?"),
    ("left", r"left(?:[\s-]+(?:half|side))?"), ("right", r"right(?:[\s-]+(?:half|side))?"),
    ("top", r"(?:top|upper)(?:[\s-]+half)?"), ("bottom", r"(?:bottom|lower)(?:[\s-]+half)?"),
    ("center", r"(?:center|centre|middle)"),
)
_OF_SCREEN = r"(?:\s+(?:of|on)\s+(?:the\s+|my\s+)?(?:screen|monitor|display))?"
_TO = r"(?:\s+(?:to|on|in|onto|at)(?:\s+the)?)?\s+"
_APPNAME = r"(?P<a>[\w .'&+()-]{1,40}?)"
_STATE = {"maximize": "maximize", "maximise": "maximize", "full screen": "maximize", "minimize": "minimize",
          "minimise": "minimize", "hide": "minimize", "restore": "restore", "unminimize": "restore", "bring back": "restore"}
_ALL = re.compile(r"^(?:(?:minimi[sz]e|hide)\s+(?:all|everything|all\s+(?:the\s+|my\s+)?(?:windows|apps))|(?:show|go\s+to)\s+(?:the\s+|my\s+)?desktop)$")
_SIDE = re.compile(r"^(?:snap|put|arrange|place|show|open|tile)\s+" + _APPNAME + r"\s+(?:and|aur|&|next\s+to|beside|with)\s+"
                   r"(?P<b>[\w .'&+()-]{1,40}?)\s+side[\s-]by[\s-]side$")
_THIS = {"", "this", "it", "that", "this window", "the window", "that window", "this app", "window", "the current window",
         "current window", "my window"}

_PLAYER = r"(?:\s+(?:on|in)\s+(?:the\s+)?(?P<app>spotify|youtube|browser|edge|chrome|vlc(?:\s+(?:media\s+)?player)?|" \
          r"films?\s*(?:&|and)\s*tv|media\s+player|music|quicktime))?"
_THING = r"(?:\s+(?:the|this|my))?(?:\s+(?:song|track|video|movie|film|music|podcast|episode|it|spotify|youtube|vlc))?"
_SECS = r"(?:(?:by\s+)?" + _N + r"\s*(?P<u>seconds?|secs?|s|minutes?|mins?|m)?)?"


def _num(m, default: Optional[int] = None) -> Optional[int]:
    v = (m.groupdict().get("n") or "").strip()
    if not v:
        return default
    return int(v) if v.isdigit() else _NUMBERS[v]


def _player(name: Optional[str]) -> str:
    n = " ".join((name or "").split())
    if n.startswith("vlc"):
        return "vlc"
    if n.startswith("film"):
        return "films & tv"
    return {"edge": "browser", "chrome": "browser"}.get(n, n)


def _setting(s: str) -> Optional[list[Call]]:
    both = re.match(rf"^(?P<d>{_UP}|{_DOWN})\s+(?:the\s+)?(?:volume|brightness)\s+and\s+(?:the\s+)?(?:volume|brightness)$", s)
    if both:
        v = "up" if re.fullmatch(_UP, both.group("d")) else "down"
        return [Call("set", "volume", v), Call("set", "brightness", v)]
    for name, what, louder, softer in (
            ("volume", _VOL, r"louder|(?:make|turn)\s+it\s+(?:up|louder)", r"quieter|softer|(?:make|turn)\s+it\s+(?:down|quieter|softer)"),
            ("brightness", _BRI, r"brighter|make\s+(?:it|the\s+screen|my\s+screen)\s+brighter|brighten\s+(?:the\s+|my\s+)?screen",
             r"dimmer|make\s+(?:it|the\s+screen|my\s+screen)\s+(?:dimmer|darker)|dim\s+(?:the\s+|my\s+)?(?:screen|display)")):
        m = re.match(rf"^(?:set\s+|change\s+|turn\s+|make\s+|keep\s+|put\s+)?{what}(?:\s+(?:to|at|up\s+to|down\s+to))?\s+{_N}{_PC}$", s) \
            or re.match(rf"^(?:{_UP}|{_DOWN}|set)\s+{what}\s+to\s+(?:the\s+)?{_N}{_PC}$", s)
        if m:
            return [Call("set", name, str(min(100, _num(m))))]
        for words, sign in ((_UP, "+"), (_DOWN, "-")):
            m = re.match(rf"^{words}\s+{what}(?:\s+(?:by\s+)?{_N}{_PC}|\s+a\s+(?:bit|little))?$", s) \
                or re.match(rf"^(?:turn\s+)?{what}\s+{words}(?:\s+(?:by\s+)?{_N}{_PC}|\s+a\s+(?:bit|little))?$", s)
            if m:
                n = _num(m)
                return [Call("set", name, f"{sign}{n}" if n else "up" if sign == "+" else "down")]
        bit = r"(?:a\s+(?:bit|little)\s+)?"
        if re.match(rf"^{bit}(?:{louder})(?:\s+a\s+(?:bit|little))?$", s):
            return [Call("set", name, "up")]
        if re.match(rf"^{bit}(?:{softer})(?:\s+a\s+(?:bit|little))?$", s):
            return [Call("set", name, "down")]
    if re.match(rf"^(?:mute|silence)(?:\s+(?:{_VOL}|my\s+(?:pc|computer|laptop)|the\s+(?:pc|computer)|it))?$|^turn\s+(?:the\s+)?sound\s+off$", s):
        return [Call("set", "mute", "on")]
    if re.match(rf"^unmute(?:\s+(?:{_VOL}|my\s+(?:pc|computer|laptop)|the\s+(?:pc|computer)|it))?$|^turn\s+(?:the\s+)?sound\s+(?:back\s+)?on$", s):
        return [Call("set", "mute", "off")]
    for name, what in (("dark_mode", r"(?:the\s+)?dark\s+(?:mode|theme)"), ("bluetooth", r"(?:the\s+|my\s+)?bluetooth"),
                       ("wifi", r"(?:the\s+|my\s+)?wi-?\s?fi"), ("night_shift", r"(?:the\s+)?night\s+(?:light|shift|mode)")):
        m = re.match(rf"^(?:turn|switch|put|set)\s+(?P<v1>on|off)\s+{what}$|^(?:(?:turn|switch|put|set)\s+)?{what}\s+(?:to\s+)?"
                     rf"(?P<v2>on|off)$|^(?P<v3>enable|disable|activate|disconnect|reconnect|connect)(?:\s+(?:to|from))?\s+{what}$", s)
        if m:
            v = m.group("v1") or m.group("v2") or ("off" if m.group("v3") in ("disable", "disconnect") else "on")
            return [Call("set", name, v)]
    m = re.match(r"^(?:turn|switch|put)\s+(?:it|that)\s+(?P<v>on|off)$|^(?:turn|switch|put)\s+(?P<v2>on|off)\s+(?:it|that)$", s)
    last = _last_toggle()
    if m and last:  # "turn it off" right after a setting was switched: that setting (a player's "it" is not one of these)
        return [Call("set", last, m.group("v") or m.group("v2"))]
    m = re.match(r"^(?:(?:turn|switch|change|go|set)\s+(?:on\s+|to\s+|it\s+to\s+)?)?(?P<t>dark|light)\s+(?:mode|theme)(?:\s+on)?$", s)
    if m:
        return [Call("set", "dark_mode", "on" if m.group("t") == "dark" else "off")]
    return None


_SCREENS = r"(?:screens?|displays?|monitors?|desktop)"
_LAPTOP = r"(?:(?:my|the|this)\s+)?(?:laptop|pc|computer|built-?\s?in|internal|main)(?:'s)?(?:\s+(?:screen|display|monitor))?"
_EXTERNAL = r"(?:(?:my|the)\s+)?(?:(?:external|second|other|big|connected)\s+(?:screen|display|monitor)|monitor|projector|tv)(?:\s+screen)?"
_AS_SCREEN = r"(?:\s+as\s+(?:(?:my|the|a)\s+)?(?:(?:only|main)\s+)?(?:screen|display))?"
_USE = r"(?:use|show(?:\s+on)?|display(?:\s+on)?|keep|switch\s+to|turn\s+on|project\s+to)"
_DISPLAYS = (  # Win+P's four choices
    ("duplicate", rf"(?:duplicate|mirror|clone)(?:\s+(?:my|the|both))?(?:\s+{_SCREENS})?(?:\s+(?:to|on|onto|with)\s+.{{1,30}})?"
                  rf"|(?:show\s+)?(?:the\s+)?same\s+(?:thing\s+|screen\s+)?on\s+both(?:\s+{_SCREENS})?"),
    ("extend", rf"extend(?:\s+(?:my|the))?(?:\s+{_SCREENS})?(?:\s+(?:to|on|onto)\s+.{{1,30}})?|use\s+(?:both|two)(?:\s+(?:my|the))?\s+{_SCREENS}"),
    ("pc_only", rf"(?:{_USE}\s+)?(?:only|just)\s+(?:use\s+|on\s+)?{_LAPTOP}{_AS_SCREEN}|(?:{_USE}\s+)?{_LAPTOP}\s+only|use\s+{_LAPTOP}{_AS_SCREEN}"
                rf"|turn\s+off\s+{_EXTERNAL}|(?:stop\s+using|disconnect)\s+{_EXTERNAL}"),
    ("second_only", rf"(?:{_USE}\s+)?(?:only|just)\s+(?:use\s+|on\s+)?{_EXTERNAL}{_AS_SCREEN}|(?:{_USE}\s+)?{_EXTERNAL}\s+only|use\s+{_EXTERNAL}{_AS_SCREEN}"
                    r"|turn\s+off\s+(?:(?:my|the)\s+)?(?:laptop|built-?\s?in|internal)(?:'s)?\s+(?:screen|display)"),
)


def _display(s: str) -> Optional[list[Call]]:
    m = re.match(rf"^(?:set|switch|change|put)\s+(?:my\s+|the\s+)?{_SCREENS}(?:\s+mode)?\s+(?:to|on)\s+(?P<w>.+?)(?:\s+mode)?$", s)
    x = re.sub(r"\s+mode$", "", m.group("w") if m else s)
    if not m and x in ("duplicate", "mirror", "clone", "extend", "only monitor", "just pc"):
        return None  # a bare word means something else in an app
    for mode, rx in _DISPLAYS:
        if re.fullmatch(rx, x):
            return [Call("set", "display", mode)]
    return None


def _page(s: str) -> Optional[list[Call]]:
    """"open display settings", "go to personalisation": that page opens. Only when it is asked for."""
    from ..platform import settings_pages

    key = settings_pages.match(s)
    return [Call("page", key)] if key else None


def _fact(s: str) -> Optional[list[Call]]:
    m = _TOP.match(s)
    if m:
        return [Call("info", "top_cpu" if m.group("w") in ("cpu", "processor") else "top_ram")]
    if re.match(r"^how\s+long\s+(?:has\s+(?:my|the|this)\s+(?:pc|computer|laptop)\s+been|have\s+i\s+been)\s+(?:on|running|up)$", s):
        return [Call("info", "uptime")]
    words = re.findall(r"[\w'-]+", s)
    left = {w for w in words if w not in _FILL and not re.fullmatch(r"[c-h]", w)}
    if not left or len(words) > 16 or re.match(r"^(?:free|clear|clean|use|give)\b", s):
        return None
    if re.match(r"^what(?:'s|\s+is)\s+(?:dark|bluetooth|wi-?fi|ram|cpu)(?:\s+mode)?$", s):
        return None  # what the thing is, not how this computer stands
    for name, topic in _FACTS:
        if left <= topic and left & _FACT_NEEDS.get(name, topic):
            if name in ("volume", "brightness", "dark_mode", "bluetooth") and not re.match(r"^(?:what|is|how|tell|show|check)", s):
                return None  # a bare "brightness": not a question
            return [Call("info", name)]
    if left <= {"ram", "memory", "cpu", "processor", "disk", "space", "storage", "drives", "battery"}:
        out = [n for n in ("ram", "cpu", "disk", "battery")
               if left & (dict(_FACTS)[n] & {"ram", "memory", "cpu", "processor", "disk", "space", "storage", "drives", "battery"})]
        return [Call("info", n) for n in out]
    return None


def _folder(s: str) -> Optional[list[Call]]:
    """One of the user's own folders by name: opened at once (live, 18 Dec: 16 s through the AI)."""
    m = re.match(r"^(?:open|show|go\s+to|launch)\s+(?:up\s+)?(?:(?:my|the)\s+)?(?P<f>downloads?|documents|desktop|pictures|music|videos)"
                 r"(?P<w>\s+folder)?$", s)
    if not m or (m.group("f") in ("music", "desktop") and not m.group("w")):
        return None
    return [Call("folder", {"download": "Downloads", "videos": "Movies"}.get(m.group("f"), m.group("f").title()))]


_FULL = re.compile(r"^(?:(?:make|put|play|watch|turn)\s+)?(?:(?:it|this|that|the\s+(?:video|movie|film|show|episode))\s+)?(?:go\s+|to\s+|in\s+|on\s+)?"
                   r"full\s*screen(?:\s+(?:mode|the\s+video|it|please))?$")
_LEAVE_FULL = re.compile(r"^(?:exit|leave|close|get\s+out\s+of|come\s+out\s+of|turn\s+off|stop)\s+(?:the\s+)?full\s*screen(?:\s+mode)?$")


def _place(s: str, verb_given: bool = False) -> Optional[list[Call]]:
    if _ALL.match(s):
        return [Call("window", "minimize", app="*")]
    if _FULL.match(s) or _LEAVE_FULL.match(s):
        return [Call("window", "full screen" if _FULL.match(s) else "leave full screen")]
    m = _SIDE.match(s)
    if m:
        return [Call("window", "left", app=m.group("a").strip()), Call("window", "right", app=m.group("b").strip())]
    for word, what in _STATE.items():
        m = re.match(rf"^{word}\s+(?!all\b|every)" + _APPNAME + r"$|^" + word + "$", s)
        if m and (m.groupdict().get("a") or word in ("maximize", "maximise", "minimize", "minimise")):
            return [Call("window", what, app=_this(m.group("a") or ""))]
        if word == "full screen" and re.match(r"^make\s+(?P<a>.{1,40}?)\s+(?:full\s*screen|bigger\s+to\s+full)$", s):
            return [Call("window", what, app=_this(re.match(r"^make\s+(.{1,40}?)\s+full", s).group(1)))]
    m = re.match(r"^open\s+(?P<a>.{1,40}?)\s+(?:and\s+(?:snap|put|move|place)\s+it\s+)?(?P<r>(?:to|on|in)\s+the\s+.+)$", s)
    if m:  # "open Notepad on the left"
        got = _place(f"snap {m.group('a')} {m.group('r')}")
        return got if got and _installed(got[0].app) else None
    verb = r"(?:(?:snap|put|move|place|dock|send|shift|tile|drag|throw|keep|arrange)\s+)"
    verb += "?" if verb_given else ""
    for where, words in _WHERE:
        m = re.match(rf"^{verb}{_APPNAME}{_TO}(?:half\s+)?{words}{_OF_SCREEN}$", s)
        if m and not re.search(r"\band\b|,", m.group("a")):
            loose = "" if where == "other screen" or re.match(r"^(?:snap|dock|tile)\b", s) else "app"  # "move the title to the left": only an app's name
            return [Call("window", where, loose, _this(m.group("a")))]
        if re.match(rf"^snap\s+{words}{_OF_SCREEN}$", s):
            return [Call("window", where)]
    return None


def _this(app: str) -> str:
    a = re.sub(r"^(?:the|my)\s+|\s+(?:window|app)$", "", " ".join(app.split())).strip()
    return "" if app.strip() in _THIS or a in _THIS else a


def _media(s: str) -> Optional[list[Call]]:
    if re.match(r"^(?:what(?:'s|\s+is|s)|which\s+song\s+is)\s+(?:(?:this|that)\s+(?:song|track|music)|(?:this\s+)?(?:song\s+)?(?:is\s+)?(?:currently\s+)?playing(?:\s+(?:right\s+)?now)?"
                r"(?:\s+on\s+spotify)?|the\s+(?:song|track)(?:\s+(?:name|playing))?)$|^(?:now|currently)\s+playing$"
                r"|^(?:what|which)\s+(?:song|track|music)\s+is\s+(?:this|that|on|it|playing)(?:\s+(?:right\s+)?now)?$", s):
        return [Call("media", "")]
    ahead = r"(?:(?:fast[\s-]?)?forward|skip\s+(?:ahead|forward)|jump\s+(?:ahead|forward)|go\s+forward|seek\s+forward|skip)"
    behind = r"(?:rewind|skip\s+back(?:ward)?s?|jump\s+back(?:ward)?s?|go\s+back|seek\s+back(?:ward)?s?)"
    for rx, action in ((ahead, "forward"), (behind, "back")):
        m = re.match(rf"^{rx}{_THING}(?:\s+{_SECS})?{_PLAYER}$", s)
        if m:
            n = _num(m)
            bare = re.match(r"^(?:skip|go\s+back|go\s+forward|forward)\b", s)
            if n is None and bare:
                return None  # "skip" is the next song; "go back" is the browser's
            if n is not None and bare and not m.group("u") and re.match(r"^go", s):
                return None
            mins = (m.group("u") or "s").startswith("m")
            return [Call("media", action, str(n * 60 if mins else n) if n is not None else "", _player(m.group("app")))]
    m = re.match(rf"^(?:go|jump|seek|skip|take\s+(?:it|me)|move)(?:{_THING})\s+to\s+(?:(?P<h>\d{{1,2}}):)?(?P<mm>\d{{1,3}}):(?P<ss>\d{{2}}){_PLAYER}$", s)
    if m:
        t = int(m.group("h") or 0) * 3600 + int(m.group("mm")) * 60 + int(m.group("ss"))
        return [Call("media", "seek", str(t), _player(m.group("app")))]
    if re.match(rf"^(?:restart|start\s+over|replay|play\s+from\s+the\s+(?:start|beginning)){_THING}(?:\s+(?:again|from\s+the\s+(?:start|beginning)))?$", s) \
            and not re.match(r"^restart$", s):
        return [Call("media", "seek", "0")]
    m = re.match(rf"^(?:(?:turn|switch)\s+(?P<v1>on|off)\s+shuffle|(?:turn\s+)?shuffle(?:\s+(?P<v2>on|off))?|(?P<v3>un)shuffle){_PLAYER}$", s)
    if m:
        return [Call("media", "shuffle", m.group("v1") or m.group("v2") or ("off" if m.group("v3") else "on"),
                     _player(m.group("app")))]
    m = re.match(rf"^(?:turn\s+)?(?:repeat|loop)(?:\s+(?P<w>on|off|one|this\s+(?:song|track|one)|(?:the\s+)?(?:playlist|album|all)|it))?{_PLAYER}$"
                 rf"|^(?:turn|switch)\s+(?P<w2>on|off)\s+(?:repeat|loop)$", s)
    if m:
        w = m.group("w") or m.group("w2") or "on"
        return [Call("media", "repeat", "off" if w == "off" else "on" if re.search(r"on$|playlist|album|all", w) else "track",
                     _player(m.group("app")))]
    from .instant import media_words

    got = media_words(s)
    if got is None:
        m = re.match(rf"^(?P<v>pause|play|resume|stop|next|previous|skip){_THING}{_PLAYER}$", s)
        if not m:
            return None
        inner = re.search(r"\b(spotify|youtube|vlc)$", s)
        if not m.group("app") and not inner and not re.search(r"\b(?:movie|film|episode)\b", s):
            return None
        if not m.group("app"):
            return [Call("media", {"resume": "play", "skip": "next"}.get(m.group("v"), m.group("v")),
                         app=inner.group(1) if inner else "")]
        got = {"resume": "play", "skip": "next"}.get(m.group("v"), m.group("v")), _player(m.group("app"))
    return [Call("media", got[0], app=got[1])]


def _spotify(s: str) -> Optional[list[Call]]:
    on = r"(?:\s+(?:on|from|in)\s+(?:my\s+)?spotify)?"
    if re.match(rf"^(?:play|start|shuffle)\s+(?:my\s+)?(?:liked|saved|favou?rite)\s+(?:songs?|music|tracks?){on}$", s):
        return [Call("spotify", "playlist", "liked songs")]
    m = re.match(rf"^(?:play|start|put\s+on|shuffle)\s+(?:my\s+|the\s+|a\s+)?(?:playlist\s+(?:called\s+|named\s+)?(?P<a>.{{1,60}}?)|(?P<b>.{{1,60}}?)\s+playlist)"
                 rf"{on}$", s)
    if m:
        name = (m.group("a") or m.group("b")).strip()
        if name not in ("my", "a", "the", "some"):
            return [Call("spotify", "playlist", name)]
    m = re.match(rf"^play\s+(?:the\s+)?album\s+(?P<a>.{{1,80}}?){on}$", s)
    if m:
        return [Call("spotify", "album", m.group("a"))]
    m = re.match(r"^(?:queue|add)\s+(?P<a>.{2,80}?)(?:\s+(?:to|in)\s+(?:the\s+|my\s+)?(?:spotify\s+)?queue)$|^queue\s+(?:up\s+)?(?P<b>.{2,80})$", s)
    if m:
        return [Call("spotify", "queue", re.sub(r"\s+(?:on|in)\s+spotify$", "", m.group("a") or m.group("b")))]
    m = re.match(rf"^(?:set\s+|turn\s+)?spotify(?:'s)?\s+volume\s+(?:to\s+|at\s+)?{_N}{_PC}$|^set\s+(?:the\s+)?volume\s+(?:on|of|in)\s+spotify\s+to\s+(?P<n2>\d{{1,3}}){_PC}$", s)
    if m:
        return [Call("spotify", "volume", str(min(100, int(m.group("n2")) if m.group("n2") else _num(m))))]
    return None


# "turn wifi back on", "set the brightness back to 100", "extend my screens again": "back" and "again" say the setting
# returns to where it was, which is what any value already says. Only settings and screens read the words without them
# (a page's "go back" is a different command).
_RETURN_WORDS = re.compile(r"\s+(?:back|again)\b")

# Live, 19 Dec: "turn on night light", then "turn it off". The last toggle switched by a command, for "it" (2 minutes).
TOGGLES = ("wifi", "bluetooth", "night_shift", "dark_mode", "mute")
IT_S = 120.0
_LAST_TOGGLE: list = [None, 0.0]


def _last_toggle() -> Optional[str]:
    name, at = _LAST_TOGGLE
    return name if name and time.monotonic() - at <= IT_S else None


def remember(call: "Call", ok: bool) -> None:
    """Every command run: a toggle setting becomes "it"; any other command means "it" is no longer that setting."""
    if ok:
        _LAST_TOGGLE[:] = [call.what if call.kind == "set" and call.what in TOGGLES else None, time.monotonic()]


def _one(s: str, after: Optional[Call] = None) -> Optional[list[Call]]:
    for read in (_spotify, _setting, _display, _page, _folder, lambda x: _place(x, after is not None and after.kind == "window"), _media, _fact):
        got = read(s)
        if got:
            return got
    bare = _RETURN_WORDS.sub("", s).strip()
    if bare != s:
        for read in (_setting, _display):
            got = read(bare)
            if got:
                return got
    return None


def clean(words: str) -> str:
    s = " ".join(str(words or "").replace("’", "'").split()).lower().strip(" .!?")
    for _ in range(3):
        s = _TAIL.sub("", _HEAD.sub("", s)).strip(" .!?,")
    return s


def match(words: str) -> Optional[list[Call]]:
    """What these words ask of this computer, in order; None unless every part is understood."""
    s = clean(words)
    if not s or len(s) > 200 or "\n" in str(words or "").strip():
        return None
    got = _one(s)
    if got:
        return got
    parts = [p for p in (_TAIL.sub("", _HEAD.sub("", x)).strip() for x in _SPLIT.split(s)) if p]
    if not 2 <= len(parts) <= MAX_PARTS:
        return None
    out: list[Call] = []
    for p in parts:
        got = _one(p, out[-1] if out else None)
        if not got:
            return None
        out += got
    return out


PLANNER_HELP = """pc "command"             this computer and its players, done in the background: the user's mouse, keyboard and
                         windows are left alone. Always this, never clicks, keys or files, for: "volume 40", "volume up 10",
                         "mute", "brightness 60", "dark mode on", "bluetooth on", "wifi off", "night light on"; which
                         screens are used: "use only my monitor", "use only my laptop screen", "duplicate display",
                         "extend display"; facts: "ram", "disk space",
                         "cpu", "battery", "what's using the most ram", "wifi name"; windows: "snap Chrome left", "snap
                         Word top right", "maximize Excel", "minimize Slack", "minimize everything", "move Chrome to the
                         other screen"; players (Spotify, a browser video, VLC, Films & TV, Media Player): "pause",
                         "play", "next", "previous", "stop", "forward 30 seconds", "rewind 10 seconds", "go to 1:20",
                         "shuffle on", "repeat one", "what's playing", each also "... on spotify"; Spotify: "play playlist
                         Quarkle", "play album Quarkle", "play my liked songs", "queue Quarkle Song", "spotify volume 30".
                         A setting is CHANGED with these and no Settings page ever opens for it. Only when the user asks
                         to see or open one: "open display settings", "open wifi settings", "open control panel".
                         One command a line, in English. Facts come back to you: answer with done."""


def planner_line(line: str) -> Optional[list[Call]]:
    m = re.match(r'^pc\s+"?(.+?)"?\s*$', line.strip(), re.I)
    return match(m.group(1)) if m else None


# -- doing it --------------------------------------------------------------------------------------------------------------
HARMLESS = ("volume", "mute", "brightness", "dark_mode", "night_shift", "display")  # put back with one word, and nobody is cut off


async def run(call: Call, turn=None, host=None, *, named: bool = True) -> Outcome:
    """Carry out one Call. named: the user's own words said it (else a planner's line did: Wi-Fi and Bluetooth then need
    the user's words, or the card)."""
    if call.kind == "set":
        out = await _run_set(call, turn, host, named)
        remember(call, out.ok)
        return out
    fn = {"info": _run_info, "media": _run_media, "window": _run_window, "spotify": _run_spotify,
          "page": _run_page, "folder": _run_folder}[call.kind]
    out = await asyncio.to_thread(fn, call)
    if call.kind == "window" and out.missing and (not call.value or not await asyncio.to_thread(_in_a_canvas)) \
            and await _open_first(call, turn, host):
        out = await asyncio.to_thread(fn, call)
    remember(call, out.ok)
    return out


OPEN_WAIT_S = 10.0


async def _open_first(call: Call, turn, host) -> bool:
    """"Snap Notepad left" with no Notepad open: it opens, then it is placed. True once its window is there."""
    from ..autopilot.desktop.driver import launch_app
    from ..autopilot.types import PROFILE_NAME
    from ..platform import arrange
    from . import private
    from .entry import app_window

    if turn is None or call.what in ("minimize", "restore") or not _installed(call.app) or not private.allows_app(call.app):
        return False
    if await launch_app(turn, host, call.app, profile=PROFILE_NAME, user_asked=True):
        return False
    end = time.monotonic() + OPEN_WAIT_S
    while time.monotonic() < end:
        await asyncio.sleep(0.3)
        if app_window(await asyncio.to_thread(arrange.windows), call.app) is not None:
            return True
    return False


_CANVASES = {"winword", "excel", "powerpnt", "onenote", "mspub", "visio", "figma", "photoshop", "illustrator", "canva",
             "mspaint", "keynote", "pages", "numbers", "word", "powerpoint", "com.microsoft.word",
             "com.microsoft.powerpoint", "com.microsoft.excel", "com.apple.iwork.keynote", "com.apple.iwork.pages"}


def _in_a_canvas() -> bool:
    """Is the user in an app where things themselves are moved about (a slide, a document, a web page)? "Put photos on
    the left" may then mean the pictures; anywhere else it can only mean the Photos app."""
    from ..platform import arrange
    from .entry import BROWSER_APPS, not_a_target

    front = next((w for w in arrange.windows() if not w.get("minimized") and not not_a_target(w)), None) or {}
    names = {re.sub(r"\.exe$", "", str(front.get(k) or "").lower()) for k in ("app", "process")}
    return bool(names & (_CANVASES | set(BROWSER_APPS)))


def _installed(app: str) -> bool:
    from ..platform import apps

    try:
        return bool(app) and bool(apps.find_app(app))
    except Exception:
        return False


_SAID = {"volume": "Volume is at {v}%.", "brightness": "Brightness is at {v}%.", "dark_mode": "Dark mode is {v}.",
         "mute": "Sound is {v}.", "wifi": "Wi-Fi is {v}.", "bluetooth": "Bluetooth is {v}.", "night_shift": "Night light is {v}."}


_SCREENS_SAID = {"pc_only": "Only your laptop's screen is in use.", "second_only": "Only your monitor is in use.",
                 "duplicate": "Both screens show the same thing.", "extend": "Your desktop is extended across both screens."}


def _said(name: str, value: str) -> str:
    if name == "display":
        return _SCREENS_SAID[value]
    if name == "mute":
        value = "muted" if value == "on" else "on"
    if name == "wifi" and value == "off":
        return "Wi-Fi is off. Say \"turn on Wi-Fi\" to reconnect: that works offline."
    return _SAID[name].format(v=value)


class OfficeHost:
    """The engine's hands in the user's open Office document (platform/office_live.py), off the event loop."""

    def __init__(self, turn, path: str, goal: str) -> None:
        from ..platform import office_live

        self.turn, self.live = turn, office_live.Session(path, goal)
        self.name, self.app = self.live.name, self.live.app

    @property
    def changes(self) -> int:
        return self.live.changes

    async def context(self) -> str:
        return await asyncio.to_thread(self.live.context)

    async def run(self, line: str) -> tuple[list[str], str]:
        """(what `show` read, why not). One line, done in the app in the background."""
        from ..platform.files import FilesError
        from ..platform.office_live import LiveError

        try:
            return await asyncio.to_thread(self.live.run, line), ""
        except LiveError as e:
            return [], str(e)
        except FilesError as e:
            return [], e.message

    async def close(self) -> None:
        """The request is over: the work is one step to undo, and a file that was saved before is saved again."""
        from .. import act as act_mod
        from ..platform import office_live
        from ..platform.files import FilesError

        if not self.changes:
            await asyncio.to_thread(self.live.drop)
            return
        try:
            await asyncio.to_thread(self.live.finish)
        except FilesError:
            pass  # changed, not saved: the app shows it as unsaved
        office_live.keep(self.live)
        task = getattr(self.turn, "task", None)
        if task is not None:
            task.work_office = self.live.path
        act_mod._keep_undo(self.turn, "office_undo", {"id": self.live.id}, f"the changes in {self.name}",
                           act_mod.Action("office_undo", {}))


async def _run_set(call: Call, turn, host, named: bool) -> Outcome:
    from .. import act as act_mod
    from .. import tasks as tasks_mod
    from ..platform import recipes

    try:
        value = recipes.normalise(call.what, call.value)
    except recipes.RecipeError as e:
        return Outcome(False, e.message)
    if named or call.what in HARMLESS:
        try:
            turn.task.add_user_rules([tasks_mod.ScopeRule("setting", call.what)])
        except Exception:
            pass  # the gate then asks, as for any other setting
    res = await act_mod.act(turn, host, act_mod.Action("setting", {"name": call.what, "value": value}), profile="files")
    if not res.ok:
        return Outcome(False, res.detail.get("message") or "OK, I left it as it was.")
    out = res.detail.get("data") or {}
    line = _said(call.what, out.get("new", value))
    if call.what == "volume" and out.get("new") != "0":
        try:  # "volume 40" on a muted computer means: let me hear it
            if recipes.runner().read("mute") == "on":
                turn.task.add_user_rules([tasks_mod.ScopeRule("setting", "mute")])
                await act_mod.act(turn, host, act_mod.Action("setting", {"name": "mute", "value": "off"}), profile="files")
        except Exception:
            pass
    return Outcome(True, line if not out.get("unchanged") else line.replace(" is ", " is already ", 1))


def _run_info(call: Call) -> Outcome:
    from ..platform import health, recipes, system
    from ..terminal import fmt

    what = call.what
    if what == "ram":
        m = system.memory()
        gb = 1024 ** 3
        most = ", ".join(f"{nice(n)} ({fmt.size(b)})" for n, b in system.most_memory(3))
        return Outcome(True, f"{m['used'] / gb:.1f} of {m['total'] / gb:.1f} GB of RAM is in use ({round(m['percent'])}%), "
                             f"{m['available'] / gb:.1f} GB is free. Using the most: {most}.")
    if what in ("top_ram", "top_cpu"):
        if what == "top_cpu":
            return Outcome(True, "Using the most processor: " + ", ".join(
                f"{nice(n)} ({p}%)" for n, p in system.busiest(5)) + ".")
        return Outcome(True, "Using the most RAM: " + ", ".join(
            f"{nice(n)} ({fmt.size(b)})" for n, b in system.most_memory(5)) + ".")
    if what == "disk":
        return Outcome(True, " ".join(f"{d['name']}: {fmt.size(d['free'])} free of {fmt.size(d['total'])}."
                                      for d in system.drives()) or "I couldn't read your drives.")
    if what == "cpu":
        return Outcome(True, f"The processor is {system.cpu()}% busy. Using the most: " + ", ".join(
            f"{nice(n)} ({p}%)" for n, p in system.busiest(3)) + ".")
    if what == "battery":
        b = system.battery()
        return Outcome(True, "This computer has no battery." if b is None else
                       f"The battery is at {b['percent']}%, {'plugged in' if b['plugged'] else 'not plugged in'}.")
    if what == "uptime":
        s = system.uptime()
        d, h, mins = s // 86400, s % 86400 // 3600, s % 3600 // 60
        bits = [f"{n} {w}{'' if n == 1 else 's'}" for n, w in ((d, "day"), (h, "hour"), (mins, "minute")) if n][:2]
        return Outcome(True, f"This computer has been on for {' and '.join(bits) or 'less than a minute'}.")
    if what == "network":
        from ..terminal import facts9

        os_name = "win" if sys.platform == "win32" else "mac"
        return Outcome(True, facts9._network(health.network(os_name), os_name))
    try:
        return Outcome(True, _said(what, recipes.runner().read(what)))
    except recipes.RecipeError as e:
        return Outcome(False, e.message)


_NICE = {"msedge": "Edge", "msedgewebview2": "web views inside apps", "chrome": "Chrome", "powerpnt": "PowerPoint",
         "winword": "Word", "olk": "Outlook", "claude": "Claude", "oculiz-backend": "Oculiz", "oculiz": "Oculiz's windows",
         "explorer": "File Explorer", "code": "VS Code", "msmpeng": "Windows Security", "memcompression": "Windows (compressed memory)",
         "eacefsubprocess": "EA app", "eadesktop": "EA app", "steamwebhelper": "Steam", "memory compression": "Windows (compressed memory)",
         "dwm": "Windows (the desktop)", "ms-teams": "Teams", "searchhost": "Windows Search", "svchost": "Windows services"}


def nice(process: str) -> str:
    """A process name as people say it."""
    p = re.sub(r"\.exe$", "", process or "", flags=re.I)
    return _NICE.get(p.lower()) or (p[:1].upper() + p[1:])


def _run_page(call: Call) -> Outcome:
    from ..platform import settings_pages

    if not settings_pages.open_page(call.what):
        return Outcome(False, f"I don't see a page for {call.what} here.", unsure=True)
    whole = call.what in ("Settings", "Control Panel")
    return Outcome(True, f"Opened {call.what}." if whole else f"Opened {call.what} settings.")


def _run_folder(call: Call) -> Outcome:
    from .. import folders
    from ..platform import opener
    from ..platform.files import FilesError
    from . import surface

    name = {"Movies": "Videos"}.get(call.what, call.what)
    path = folders.known_folder(call.what)
    try:
        if not path:
            raise FilesError("missing", "")
        opener.open_path(path)
    except (FilesError, OSError):
        return Outcome(False, f"I couldn't open your {name} folder.", unsure=True)
    surface.bring(path)
    return Outcome(True, f"Opened your {name} folder.")


def _full_screen(wins: list[dict], leave: bool) -> Optional[Outcome]:
    """The video's own full screen (F in YouTube, Netflix and the rest), when a browser plays one in the tab that shows;
    None: it isn't a video that is meant."""
    from ..platform import get, media
    from .entry import BROWSER_APPS

    got = media.sessions("", "browser")
    if not got.get("found"):
        return None
    title = " ".join(str(got.get("title") or "").lower().split())[:24]
    shown = [w for w in wins if str(w.get("app") or "").lower() in BROWSER_APPS and not w.get("minimized")]
    win = next((w for w in shown if title and title in " ".join(str(w.get("title") or "").lower().split())), None) or next(
        (w for w in shown if re.search(r"\b(?:netflix|prime video|hotstar|youtube)\b", str(w.get("title") or ""), re.I)), None)
    if win is None or not get().show_window(win):
        return None
    if not get().input("browser", what="key", key="escape" if leave else "f", pid=int(win.get("pid") or 0)):
        return None
    return Outcome(True, "Left full screen." if leave else "The video is full screen.")


def _run_media(call: Call) -> Outcome:
    from ..platform import media

    seconds = call.what in ("forward", "back", "seek")
    got = media.sessions(call.what, call.app, value=float(call.value) if seconds and call.value else call.value or None)
    ok, line = media.media_line(call.what, got)
    # nothing to resume, or a player that can't: the screen may still have a way
    unsure = not got.get("found") and call.what not in ("", "pause", "stop")
    return Outcome(ok or call.what == "", line, unsure=unsure)


def _run_spotify(call: Call) -> Outcome:
    from ..platform import media, spotify

    if not spotify.available():
        return Outcome(False, "I can't control Spotify in the background here: its app isn't on this computer.", unsure=True)
    try:
        if call.what == "volume":
            spotify.volume(int(call.value))
            return Outcome(True, f"Spotify's volume is at {call.value}%.")
        if call.what == "queue":
            return Outcome(True, f"Added {spotify.queue(call.value)['name']} to your Spotify queue.")
        got = spotify.play(call.value, call.what)
    except spotify.SpotifyError as e:
        return Outcome(False, e.message, unsure=e.code == "failed")
    media.sessions("", "spotify", pause_others=True)  # one player at a time
    return Outcome(True, f"Playing {got['name']} on Spotify.")


def _run_window(call: Call) -> Outcome:
    from ..platform import arrange
    from ..platform.files import FilesError
    from .entry import BROWSER_APPS, app_window, not_a_target

    wins = [w for w in arrange.windows() if not not_a_target(w)]
    if call.app == "*":
        n = sum(bool(arrange.arrange(w, "minimize")) for w in wins if not w.get("minimized"))
        return Outcome(True, "Everything is minimised." if n else "Nothing was open on the desktop.")
    if call.what in ("full screen", "leave full screen"):
        out = _full_screen(wins, call.what.startswith("leave"))
        if out is not None:
            return out
        if call.what.startswith("leave"):
            return Outcome(False, "I don't see a video in full screen.", unsure=True)
        call = Call("window", "maximize")
    if not call.app:
        win = next((w for w in wins if not w.get("minimized")), None)
        name = "that window"
    elif call.app in ("browser", "web browser", "internet"):
        win = next((w for w in wins if str(w.get("app") or "").lower() in BROWSER_APPS), None)
        name = "your browser"
    else:
        win = app_window(wins, call.app) or (None if call.value else next(
            (w for w in wins if re.search(rf"\b{re.escape(call.app)}\b", str(w.get("title") or ""), re.I)), None))
        name = call.app if any(c.isupper() for c in call.app) else " ".join(
            p[:1].upper() + p[1:] for p in call.app.split())
    if win is None:
        how = f' If {name} means the app: open app "{name}", then pc "snap {name} {call.what}".' if call.value and _installed(
            call.app) else ""  # for the planner, which sees whether a document's own thing was meant
        return Outcome(False, f"I don't see {name} open.{how}", unsure=bool(call.app), missing=bool(call.app))
    if not call.app:
        name = nice(str(win.get("process") or win.get("app") or "")) if "ApplicationFrameHost" not in str(win.get("process")) \
            else str(win.get("title") or "that window")
    try:
        ok = arrange.arrange(win, call.what)
    except FilesError as e:
        return Outcome(False, e.message)
    if not ok:
        return Outcome(False, f"{name} didn't move there: the app may not allow it.")
    done = {"maximize": "is maximised", "minimize": "is minimised", "restore": "is back", "other screen": "is on the other screen",
            "center": "is in the middle"}.get(call.what, f"is on the {call.what}" if call.what not in ("top", "bottom")
                                              else f"is in the {call.what} half")
    return Outcome(True, f"{name} {done}.")
