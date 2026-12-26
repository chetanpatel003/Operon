"""E7, instant commands: a small grammar matched before any model call (no model, no network, no credits).

Chetan, 16 Dec 2026 ("keep … instant commands"): an exception to "the model decides, no word table", for the engine
only. Autopilot's Decide and the intent router are unchanged. Anything that doesn't match exactly goes to the planner as
before.

    scroll up|down [N] [times]                  N scrolls (at most 10)        neeche/upar scroll (karo)
    page up|down, scroll up|down [N] pages      PageUp / PageDown, N times    agla page
    half a page [up|down]                       one scroll
    next|previous tab                           ctrl+tab / ctrl+shift+tab      agla tab, pichla tab
    find, go back, go forward, reload, new tab  cmd+f, back, cmd+], cmd+r, cmd+t: only in a supported browser
                                                (dhundo, wapas jao, aage jao, reload/refresh karo, naya tab)
    undo                                        cmd+z (any app)                 undo karo
    press <key or combination>                  any key autopilot/keys.canonical knows
    click                                       the control under the pointer   click karo
    type <text>                                 into the focused field
    again | a little more                       within REPEAT_S of a scroll, a zoom, or the volume or brightness moved:
                                                the same way again (more: a small step)
    another page                                within REPEAT_S of a page: that way
                                                (phir se, thoda aur)
    play <x> on youtube|spotify                 E9: the play lookup (connected account, then the worker's /ai/play),
    <x> youtube pe chalao / spotify pe bajao    no planner call; <x> itself has no joiner or punctuation

Freefall parity (engine/freefall-parity):
    double click | right click [here|it|that]   the control under the pointer, double- or right-clicked (Drive only:
                                                the pointer; Background refuses it as any pointer click)
    scroll left|right [N]                       N sideways scrolls at the pointer's control (Drive only)
    zoom in | zoom out | reset zoom             cmd+= / cmd+- / cmd+0 (ctrl on Windows)

Opening is the planner's (Chetan, 25 Dec 2026, changing the decision of 16 Dec for these two kinds only): "open",
"start" or "launch" and a name can mean a control on the screen, what was just talked about, an installed app or a
site, and these rules read only the words ("start screen sharing" in a call opened the Mac's Screen Sharing app). "open <app>" and
"open <site>" (<x> kholo) are still matched, as a backup (BACKUP): loop._open_anyway runs them only when the planner
can't be reached, an installed app before the website of the same name. The same goes for a settings page and one of
the user's own folders ("open display settings", "open my downloads"), alone or with other commands (is_backup).

Not instant (to the planner): words with a joiner (and, then, to, in, into, on, with, for, from, at, after, before,
until, that, which, if) or the punctuation , ; : ! ? (a few fixed phrases, "undo that" and "click that", are fine).
Polite words are stripped first: please, can you, could you, hey Oculiz, and Hinglish karo / kar do / kijiye.

A match is a list of ordinary Commands (autopilot/types.py, the contract unchanged). The engine runs them exactly like
planner lines: safety, the mode (dry run: the plan card, nothing done; Background: no pointer click), act() and the
gate, Esc twice. The trace marks them "instant:<kind>", never with typed text.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, replace
from typing import Optional

from . import direct
from ..autopilot.keys import canonical
from ..autopilot.types import Command, CommandKind, Control, KEYS, Lane, MAX_SCROLL, Observation

REPEAT_S = 15.0
FOLLOW_S = 120.0  # "keep scrolling", "scroll more": these say what they are, so the last scroll's direction holds this
# long (a spoken conversation pauses); a bare "more" or "again" says nothing by itself and keeps REPEAT_S
MAX_SCROLLS = 10
MORE_STEP = 10  # "a little more" volume or brightness: at most this much, however big the last step was
MAX_PAGES = 10
MAX_TYPE = 200
MAX_PRESSES = 20
MAX_APP = 40

_NUM = {"a": 1, "an": 1, "one": 1, "once": 1, "two": 2, "twice": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9, "ten": 10, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5}
_N = r"(\d{1,2}|" + "|".join(_NUM) + r")"

_POLITE_HEAD = re.compile(r"^(?:(?:please|pls|plz|can you|could you|would you|hey oculiz|oculiz|ok oculiz)[\s,]+)+",
                          re.I)
_POLITE_TAIL = re.compile(r"(?:\s+(?:please|pls|plz|karo|kar do|kardo|kijiye|kariye|na|zara))+$", re.I)
_JOINER = re.compile(r"\b(?:and|then|to|in|into|on|with|for|from|at|after|before|until|that|which|if)\b", re.I)
_PUNCT = re.compile(r"[,;:!?]")

_LEFT = {"left", "leftward", "leftwards", "baayein", "baaye"}
_RIGHT = {"right", "rightward", "rightwards", "daayein", "daaye"}
_DOWN = {"down", "downward", "downwards", "neeche", "niche", "nichay", "neechay"}
_UP = {"up", "upward", "upwards", "upar", "oopar", "uppar"}

_SCROLL = re.compile(r"^(?:scroll\s+(?P<d1>\w+)|(?P<d2>\w+)\s+scroll)(?:\s+" + _N + r"(?:\s+times?)?)?$", re.I)
_PAGES = re.compile(r"^(?:scroll\s+(?P<d>\w+)\s+(?:(?P<n>" + _N[1:-1] + r")\s+)?(?:full\s+)?pages?|page\s+(?P<d2>up|down))$",
                    re.I)
_HALF = re.compile(r"^(?:scroll\s+(?P<d>\w+)\s+)?half\s+a\s+page(?:\s+(?P<d2>up|down))?$", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+(?:to\s+)?)?(?:the\s+)?(?P<w>next|previous|prev|agla|agle|pichla|pichhla|"
                  r"pichle)\s+tab$", re.I)
_CLICK = re.compile(r"^click(?:\s+(?:here|there|it|that))?$", re.I)
_CLICK2 = re.compile(r"^(?P<k>double|right)[\s-]?click(?:\s+(?:here|there|it|that))?$", re.I)
_ZOOM = {"zoom in": "cmd+=", "zoom out": "cmd+-", "reset zoom": "cmd+0", "actual size": "cmd+0",
         "zoom reset": "cmd+0"}
_SIZES = frozenset(canonical(k) for k in ("cmd+=", "cmd++", "cmd+-"))  # bigger and smaller: zoom, or a page's text
_TYPE = re.compile(r"^type\s+(?P<t>.+)$", re.I | re.S)
_OPEN = re.compile(r"^(?:open|launch|start)\s+(?P<a>.+)$|^(?P<b>.+?)\s+(?:kholo|khol do|chalu karo)$", re.I)
_OPENED = re.compile(r"^(?:open(?:\s+up)?|launch|go\s+to|take\s+me\s+to)\s+(?:the\s+|my\s+)?(?P<a>.+)$", re.I)
_ON_THE_WEB = re.compile(r"\b(?:browser|web|website|site|page|account)\b", re.I)
_PRESS = re.compile(r"^(?:press|hit|tap)\s+(?P<k>.+)$", re.I)
_TIMES = re.compile(r"^(?P<k>.+?)\s+(?:(?P<w>once|twice|thrice)|" + _N.replace("(", "(?P<n>", 1) + r"\s+times?)$", re.I)
_AGAIN = re.compile(r"^(?:again|once more|one more time|do it again|phir se|fir se|dobara|ek baar aur)$", re.I)
_MORE = re.compile(r"^(?:a\s+(?:little(?:\s+bit)?|bit|tad)\s+more|little\s+more|bit\s+more|"
                   r"thoda\s+(?:aur|or)|thora\s+aur)$", re.I)
_ASK_FOR_SOME = re.compile(r"^(?:some|any|a\s+(?:little\s+)?bit\s+of|a\s+little|a\s+few|a\s+couple\s+of)\s+(?=\S)", re.I)
_KIND_OF_MUSIC = re.compile(r"\b(?:music|songs?|tunes?|beats|tracks?|playlists?|vibes|hits|instrumentals?|mix)\b", re.I)


def play_query(what: str) -> str:
    """What to search for. "play some lofi music", "a bit of jazz": the words before it ask for a kind of music and
    are no part of any title. Live, 19 Dec, twice: "some jazz" and "some lofi music" played tracks literally named
    "Some Jazz" and "Some Lofi". A request naming an artist ("by ...") with no word for a kind of music is taken as
    a title and kept whole ("some nights by fun.")."""
    w = " ".join((what or "").split())
    if not _ASK_FOR_SOME.match(w):
        return w
    if re.search(r"\bby\b", w, re.I) and not _KIND_OF_MUSIC.search(w):
        return w
    rest = _ASK_FOR_SOME.sub("", w, count=1).strip()
    return rest or w


_PLAY = re.compile(r"^play\s+(?P<q>.+?)\s+on\s+(?P<s>youtube|spotify)$", re.I)
_PLAY_HI = re.compile(r"^(?P<q>.+?)\s+(?P<s>youtube|spotify)\s+(?:pe|par|pr|mein|me|main)\s+"
                      r"(?:chalao|chala do|chalado|bajao|baja do|bajado|lagao|laga do|play)$", re.I)
# Scrolling as people say it, to a page or out loud (live ask, 19 Dec: "I say scroll down, it scrolls; I say continue
# scrolling, it goes on. Seamless."). Three parts, each a whole phrase: going on (in the last direction), how far (a
# bit, a lot), and the page's ends.
_DIR = r"(?P<d>down|downward|downwards|up|upward|upwards|neeche|niche|upar|oopar)"
_GO_ON = re.compile(r"^(?:scroll(?:\s+(?:some|a\s+bit|a\s+little))?"
                    r"\s+(?:more|further)|(?:keep|continue|carry\s+on)\s+scrolling|scroll\s+(?:again|on))"
                    r"(?:\s+(?:back\s+)?" + _DIR + r")?$|^scroll\s+(?:back\s+)?" + _DIR.replace("<d>", "<d2>") +
                    r"\s+(?:some\s+|a\s+(?:bit|little)\s+|a\s+lot\s+)?(?:more|further)$", re.I)
_BARE_ON = re.compile(r"^(?:more|some\s+more|further|keep\s+going|go\s+on|carry\s+on|aur|aur\s+neeche|aur\s+upar)$", re.I)
_MOVE = re.compile(r"^(?:(?:scroll|go|move)\s+)?(?:back\s+)?" + _DIR + r"(?:\s+(?P<how>a\s+(?:little\s+)?bit|a\s+little|"
                   r"slightly|a\s+touch|a\s+lot|a\s+long\s+way|lots|way\s+down|way\s+up))?$", re.I)
_ENDS = re.compile(r"^(?:(?:scroll|go|jump|take\s+me|move)\s+)?(?:(?:back|all\s+the\s+way)\s+)?(?:(?:up|down)\s+)?"
                   r"(?:to\s+)?the\s+(?P<e>top|bottom|end|start|beginning)(?:\s+of\s+(?:the\s+|this\s+)?"
                   r"(?:page|screen|document|list|feed|article))?$", re.I)
_FAR = {"a lot": 5, "a long way": 5, "lots": 5, "way down": 5, "way up": 5}


def scroll_words(low: str, mem: "Memory", now: float) -> Optional["Instant"]:
    """Going on, how far, and the ends: see _GO_ON. None when the words are none of these."""
    m = _ENDS.match(low)
    if m:  # Home / End: a page's own keys, so in a browser only (in an editor they move the caret in its line)
        key = "Home" if m.group("e").lower() in ("top", "start", "beginning") else "End"
        return Instant("page", (Command(CommandKind.KEY, key=key),), direction="up" if key == "Home" else "down",
                       browser_only=True)
    m = _GO_ON.match(low)
    if m:
        d = _dir(m.group("d") or m.group("d2")) or (mem.direction if mem.recent(now, FOLLOW_S) else "down")
        n = min(3, mem.count) if mem.recent(now, FOLLOW_S) and mem.unit == "scroll" else 3
        return _scrolls(d, max(n, 2))
    if _BARE_ON.match(low):  # by itself it could mean anything: only right after a scroll
        if not mem.recent(now, FOLLOW_S) or mem.after_something_else():
            return None
        return _scrolls(mem.direction, max(min(3, mem.count), 2)) if mem.unit == "scroll" else _pages(mem.direction, 1)
    m = _MOVE.match(low)
    if m and (low.startswith(("scroll", "go", "move", "back")) or mem.recent(now, FOLLOW_S)):
        # "down" or "up" alone is a scroll only in a scrolling conversation; "go down", "move up", "scroll back up" are.
        # A size said is that size; a bare "down" goes on as the last scroll did (at most 3); otherwise one
        how = " ".join((m.group("how") or "").lower().split())
        bare = not low.startswith(("scroll", "go", "move"))
        n = _FAR.get(how, 1) if how else min(3, max(1, mem.count)) if bare and mem.unit == "scroll" else 1
        return _scrolls(_dir(m.group("d")), n)
    return None


_ANOTHER_PAGE = re.compile(r"^(?:another|one\s+more|next|agla|agle)\s+(?:full\s+)?(?:page|screen)$", re.I)

# Fixed phrases with an answer of their own (checked before the joiner test, since they are whole phrases).
_FIXED = {
    "find": "find", "find bar": "find", "open find": "find", "dhundo": "find", "dhoondo": "find", "dhundho": "find",
    "back": "back", "go back": "back", "wapas": "back", "wapas jao": "back", "peeche jao": "back", "piche jao": "back",
    "forward": "forward", "go forward": "forward", "aage jao": "forward", "aage": "forward",
    "reload": "reload", "refresh": "reload", "reload page": "reload", "reload the page": "reload",
    "refresh page": "reload", "refresh the page": "reload",
    "new tab": "new_tab", "open new tab": "new_tab", "open a new tab": "new_tab", "a new tab": "new_tab",
    "naya tab": "new_tab", "naya tab kholo": "new_tab", "nayi tab": "new_tab",
    "undo": "undo", "undo that": "undo", "undo it": "undo",
}
# Editing, said plainly: what is selected, in the app in front. Whole phrases only ("copy the second row" is a task).
_THIS = r"(?:\s+(?:it|this|that|the\s+selection|the\s+selected\s+text|selected\s+text|the\s+text|here))?"
_EDIT = tuple((k, re.compile(r"^(?:" + w + r")$", re.I)) for k, w in (
    ("cmd+a", r"select\s+(?:all|everything)(?:\s+(?:the\s+)?text)?|select\s+all\s+of\s+(?:it|this)"),
    ("cmd+c", r"copy" + _THIS), ("cmd+x", r"cut" + _THIS), ("cmd+v", r"paste" + _THIS),
    ("cmd+shift+z", r"redo" + _THIS), ("cmd+b", r"(?:make\s+(?:it|this|that)\s+)?bold" + _THIS),
    ("cmd+i", r"(?:make\s+(?:it|this|that)\s+)?italics?" + _THIS), ("cmd+u", r"underline" + _THIS),
    ("Backspace", r"backspace"),
))
BROWSER_ONLY = {"find", "back", "forward", "reload", "new_tab"}
_FIXED_KEYS = {"find": "cmd+f", "forward": "cmd+]", "reload": "cmd+r", "new_tab": "cmd+t", "undo": "cmd+z"}

_KEY_NAMES = {"enter": "Enter", "return": "Enter", "tab": "Tab", "escape": "Escape", "esc": "Escape",
              "space": "Space", "spacebar": "Space", "backspace": "Backspace", "up": "ArrowUp", "down": "ArrowDown",
              "left": "ArrowLeft", "right": "ArrowRight", "up arrow": "ArrowUp", "down arrow": "ArrowDown",
              "left arrow": "ArrowLeft", "right arrow": "ArrowRight", "arrow up": "ArrowUp",
              "arrow down": "ArrowDown", "arrow left": "ArrowLeft", "arrow right": "ArrowRight",
              "page up": "PageUp", "page down": "PageDown", "pageup": "PageUp", "pagedown": "PageDown",
              "home": "Home", "end": "End"}
_MODS = {"cmd": "cmd", "command": "cmd", "⌘": "cmd", "ctrl": "ctrl", "control": "ctrl", "shift": "shift",
         "alt": "alt"}
_MOD_ORDER = ("cmd", "ctrl", "alt", "shift")
_COMBO_KEYS = {"delete": "delete", "del": "delete", "tab": "tab", "[": "[", "]": "]"}


# Live, 18 Dec ("can things like this happen in the background?"): pause, play, next and previous go to the player's
# own media controls (platform/media.win_sessions): no window comes forward, the pointer never moves.
_M_APP = r"(?:\s+(?:on|in)\s+(?:the\s+)?(?P<app>spotify|youtube|browser|edge|chrome))?"
_M_THING = r"(?:\s+(?:the|my|this|that))?(?:\s+(?:music|song|songs|track|video|playback|audio|podcast|gaana|gana|it|" \
           r"(?:spotify|youtube)(?:\s+(?:video|song|music))?))?"
_MEDIA = (
    ("pause", re.compile(r"^(?:pause|hold)" + _M_THING + _M_APP + r"$")),
    ("pause", re.compile(r"^stop\s+(?:the\s+|my\s+|this\s+)?(?:music|song|track|video|playback|audio|podcast|"
                         r"(?:spotify|youtube)(?:\s+(?:video|song|music))?)" + _M_APP + r"$")),
    ("pause", re.compile(r"^(?:(?:music|gaana|gana|song)\s+)?(?:roko|rok\s+do|pause)$|^(?:music|gaana|gana|song)\s+band$")),
    ("play", re.compile(r"^(?:resume|unpause|continue|play)" + _M_THING + r"(?:\s+again)?" + _M_APP + r"$")),
    ("next", re.compile(r"^(?:(?:play\s+)?(?:the\s+)?next|skip)(?:\s+(?:the|this))?(?:\s+(?:song|track|video|one|gaana))?"
                        + _M_APP + r"$")),
    ("next", re.compile(r"^(?:agla|agle|next)\s+(?:gaana|gana|song)$")),
    ("previous", re.compile(r"^(?:(?:play|go\s+to)\s+)?(?:the\s+)?(?:previous|prev|last)(?:\s+(?:song|track|video|one))?"
                            r"(?:\s+again)?" + _M_APP + r"$")),
    ("previous", re.compile(r"^(?:go\s+)?back\s+(?:a|one)\s+(?:song|track)$|^(?:pichla|pichhla|pichli)\s+(?:gaana|gana|song)$")),
)


def media_words(low: str) -> Optional[tuple]:
    """(action, app) for words that are a player's control ("pause", "next song on spotify", "gaana roko"), else None.
    app: spotify | youtube | browser | "" (the one playing)."""
    for action, rx in _MEDIA:
        m = rx.match(low)
        if m:
            app = (m.groupdict().get("app") or "").lower()
            if not app:  # live, 18 Dec: "pause youtube" paused whatever was playing
                named = re.search(r"\b(spotify|youtube)\b", low)
                app = named.group(1) if named else ""
            return action, {"edge": "browser", "chrome": "browser"}.get(app, app)
    return None


@dataclass(frozen=True)
class Instant:
    kind: str  # scroll, page, tab, browser, undo, press, click, type, open, again, media, direct, settings
    commands: tuple = ()  # ready Commands; click and type are bound to the look (bind()); direct: its Calls
    text: str = ""  # type: the text; open: the app
    direction: str = ""  # scroll/page: up | down
    count: int = 0
    unit: str = ""  # scroll | page (for again)
    browser_only: bool = False
    site: str = ""  # E9, play: youtube | spotify
    app: str = ""  # open_site: the name the words gave, when it may be an app's too ("" for an address or "website")


BACKUP = frozenset({"open", "open_site", "settings"})  # never before the planner: only when it can't be reached


def is_backup(inst: Optional[Instant]) -> bool:
    """It opens something by its name (an app, a site, a settings page, a folder of the user's): the planner's to weigh."""
    return inst is not None and (inst.kind in BACKUP or inst.kind == "direct"
                                 and any(getattr(c, "kind", "") in ("page", "folder") for c in inst.commands))


@dataclass(frozen=True)
class Change:
    """The last thing a task did that worked, whoever chose it (these rules or the planner). Bug 154: "decrease" turned
    the volume down, and "a little bit more" turned it up."""
    words: str               # as the task list says it, for the planner
    again: Optional[Instant]  # the same once more; None: not something to do again without being asked for by name
    more: Optional[Instant]   # a small step of it, the same way
    at: float = 0.0


def _change(done, words: str, now: float) -> Change:
    """`done`: a direct.Call or a Command."""
    again = more = None
    if isinstance(done, direct.Call):
        m = re.fullmatch(r"([+-])(\d+)|(up|down)", done.value.strip().lower()) if done.kind == "set" else None
        if m:
            sign = m.group(1) or ("+" if m.group(3) == "up" else "-")
            words = f"{done.what.replace('_', ' ')} {'up' if sign == '+' else 'down'}"
            again = Instant("direct", (done,))
            small = f"{sign}{min(int(m.group(2)), MORE_STEP)}" if m.group(2) else done.value
            more = Instant("direct", (replace(done, value=small),))
        else:
            words = f"{done.what} {done.value}".replace("_", " ").strip()
    elif done.kind == CommandKind.SCROLL:
        def scroll(n):
            return Instant("scroll", (replace(done, amount=n),), direction=done.direction or "down", count=1,
                           unit="scroll")
        again, more = scroll(done.amount), scroll(max(1, (done.amount or 1) // 2))
    elif done.kind == CommandKind.KEY and canonical(done.key or "") in _SIZES:
        again = more = Instant("press", (done,))
    return Change(" ".join(words.split())[:120], again, more, now)


@dataclass
class Memory:
    """The last instant scroll, for keep scrolling / another page, and the last change of any kind, for again / a little
    more (in memory, per app run)."""
    at: float = 0.0
    direction: str = ""
    count: int = 0
    unit: str = ""
    extra: dict = field(default_factory=dict)
    last: Optional[Change] = None

    def did(self, done, words: str, now: float) -> None:
        self.last = _change(done, words, now)

    def new_task(self) -> Optional[Change]:
        """What the task before did last; from here on it is this task's own."""
        was, self.last = self.last, None
        return was

    def after_something_else(self) -> bool:
        """A bare "more" or "down" isn't about the last scroll: something else was done since."""
        return self.last is not None and (self.last.again is None or self.last.again.unit not in ("scroll", "page"))

    def recent(self, now: float, within: float = REPEAT_S) -> bool:
        return bool(self.direction) and 0 <= now - self.at <= within

    def note(self, inst: Instant, now: float) -> None:
        if inst.unit in ("scroll", "page"):
            self.at, self.direction, self.count, self.unit = now, inst.direction, inst.count, inst.unit
            more = _scrolls(inst.direction, max(1, inst.count // 2) if inst.unit == "scroll" else 1)
            self.last = Change(f"{inst.unit} {inst.direction}", replace(inst, browser_only=False), more, now)


MEMORY = Memory()


def _num(s: Optional[str], default: int = 1) -> int:
    if not s:
        return default
    s = s.lower()
    return int(s) if s.isdigit() else _NUM.get(s, default)


def _dir(word: Optional[str]) -> str:
    w = (word or "").lower()
    return "down" if w in _DOWN else "up" if w in _UP else ""


def normalize(words: str) -> str:
    s = " ".join(str(words or "").split())
    s = s.rstrip(".").strip()
    for _ in range(2):
        s = _POLITE_HEAD.sub("", s).strip()
        s = _POLITE_TAIL.sub("", s).strip()
    return s


def _scrolls(direction: str, n: int) -> Instant:
    n = max(1, min(MAX_SCROLLS, n))
    return Instant("scroll", tuple(Command(CommandKind.SCROLL, direction=direction) for _ in range(n)),
                   direction=direction, count=n, unit="scroll")


def _pages(direction: str, n: int) -> Instant:
    n = max(1, min(MAX_PAGES, n))
    key = "PageDown" if direction == "down" else "PageUp"
    return Instant("page", tuple(Command(CommandKind.KEY, key=key) for _ in range(n)), direction=direction, count=n,
                   unit="page")


def _key(spec: str) -> str:
    """A key or combination from the user's words, as the contract names it; "" when it is no key, or
    one only the user presses."""
    s = spec.strip().strip('"').strip("'").lower()
    if s in _KEY_NAMES:
        return _KEY_NAMES[s]
    s = re.sub(r"\s+(?:key|button)$", "", s)
    got = canonical(s)
    if got:
        return got
    if len(s) == 1 and s.isalnum():
        return s if s in KEYS else ""
    parts = [p for p in re.split(r"\s*\+\s*|\s+|-", s) if p]
    if len(parts) < 2:
        return ""
    mods = [_MODS.get(p) for p in parts[:-1]]
    if any(m is None for m in mods) or len(set(mods)) != len(mods):
        return ""
    last = parts[-1]
    last = _COMBO_KEYS.get(last, last)
    combo = "+".join([m for m in _MOD_ORDER if m in mods] + [last])
    return canonical(combo)


def match(words: str, *, now: Optional[float] = None, memory: Optional[Memory] = None) -> Optional[Instant]:
    """The instant command these words are, or None (the planner decides)."""
    now = time.monotonic() if now is None else now
    mem = MEMORY if memory is None else memory
    s = normalize(words)
    if not s or len(s) > 240 or "\n" in s:
        return None
    low = s.lower()

    # -- fixed phrases (whole phrases; may contain a word like "that") ---------------------------------------------
    if low in _FIXED:
        what = _FIXED[low]
        if what == "back":
            return Instant("browser", (Command(CommandKind.BACK),), browser_only=True)
        if what == "undo":
            return Instant("undo", (Command(CommandKind.KEY, key="cmd+z"),))
        return Instant("browser", (Command(CommandKind.KEY, key=_FIXED_KEYS[what]),), browser_only=True)
    if _CLICK.match(low) or low in ("click karo", "yahan click", "yaha click"):
        return Instant("click")
    for key, words_re in _EDIT:
        if words_re.match(low):
            return Instant("press", (Command(CommandKind.KEY, key=key),))
    m = _CLICK2.match(low)
    if m:
        return Instant("click", text=m.group("k").lower())  # Freefall parity: double / right
    if low in _ZOOM:
        return Instant("press", (Command(CommandKind.KEY, key=_ZOOM[low]),))
    if _AGAIN.match(low):
        return mem.last.again if mem.last and 0 <= now - mem.last.at <= REPEAT_S else None
    if _MORE.match(low):
        return mem.last.more if mem.last and 0 <= now - mem.last.at <= REPEAT_S else None
    got = scroll_words(low, mem, now)  # before the joiners: "scroll to the top", "go to the bottom of the page"
    if got is not None:
        return got
    if _ANOTHER_PAGE.match(low):
        d = mem.direction if mem.recent(now) and mem.unit == "page" else "down"
        return _pages(d, 1)

    m = _TAB.match(low)  # a whole fixed phrase too ("go to the next tab")
    if m:
        nxt = m.group("w").lower() in ("next", "agla", "agle")
        return Instant("tab", (Command(CommandKind.KEY, key="ctrl+tab" if nxt else "ctrl+shift+tab"),))

    got = media_words(low)  # the player's own controls, in the background (no window, no pointer)
    if got is not None:
        return Instant("media", text=got[0], site=got[1])
    calls = direct.match(words)  # this computer and its players, in the background (engine/direct.py)
    if calls is not None and len(calls) == 1 and calls[0].kind == "page":
        return Instant("settings", commands=tuple(calls), text=calls[0].what)
    if calls is not None:
        return Instant("direct", commands=tuple(calls))

    m = _PLAY.match(s) or _PLAY_HI.match(s)  # E9: a whole shape (its "on" isn't a joiner); what to play has none
    if m:
        what = m.group("q").strip().strip('"').strip()
        if what and len(what) <= 120 and not _PUNCT.search(what) and not _JOINER.search(what):
            return Instant("play", text=play_query(what), site=m.group("s").lower())
        return None

    # -- a task for the model: punctuation or a joiner ---------------------------------------------------------------
    if _PUNCT.search(s):
        return None
    site = _site(s)  # G1: "open youtube", "go to example.com", "youtube kholo": the old fast path's own site table
    if site is not None:
        return Instant("open_site", (Command(CommandKind.OPEN_URL, url=site[1]),), text=site[0], app=site[2])
    if _JOINER.search(low):
        return None

    m = _SCROLL.match(low)
    if m:
        word = (m.group("d1") or m.group("d2") or "").lower()
        d = _dir(word)
        if d:
            return _scrolls(d, _num(m.group(3)))
        if word in _LEFT or word in _RIGHT:  # Freefall parity: sideways, at the pointer (bind())
            n = max(1, min(MAX_SCROLLS, _num(m.group(3))))
            return Instant("sideways", direction="left" if word in _LEFT else "right", count=n)
    m = _PAGES.match(low)
    if m:
        d = _dir(m.group("d") or m.group("d2"))
        if d:
            return _pages(d, _num(m.group("n")))
    m = _HALF.match(low)
    if m:
        d = _dir(m.group("d") or m.group("d2")) or "down"
        return _scrolls(d, 1)
    m = _PRESS.match(s)
    if m:
        # "press backspace 5 times", "hit tab twice" (live, 19 Dec: a count went to the AI, 3.6 s)
        n, words = 1, m.group("k")
        c = _TIMES.match(words)
        if c:
            words, n = c.group("k"), {"once": 1, "twice": 2, "thrice": 3}.get((c.group("w") or "").lower()) or _num(c.group("n"))
        k = _key(words)
        return Instant("press", (Command(CommandKind.KEY, key=k),) * max(1, min(MAX_PRESSES, n))) if k else None
    m = _TYPE.match(s)
    if m:
        text = m.group("t").strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
        if not text or len(text) > MAX_TYPE:
            return None
        return Instant("type", text=text)
    m = _OPEN.match(s)
    if m:
        app = re.sub(r"\s+(?:app|application)$", "", (m.group("a") or m.group("b") or "").strip().strip('"'), flags=re.I)
        if (not app or len(app) > MAX_APP or "." in app or "/" in app or ":" in app
                or re.match(r"^(?:a|an|the|my|some|this|new|website|site|page|file|folder|tab)\b", app, re.I)
                or not re.match(r"^[\w .'&+-]+$", app)):
            return None  # a site, a file, "my …" or "the …": a task for the model
        return Instant("open", (Command(CommandKind.OPEN_APP, app=app),), text=app)
    return None


def _site(s: str) -> Optional[tuple]:
    """(name, URL, the name as said) of a site the words open, by sites.open_command (the old companion's
    words:open_site table), with
    the Hinglish "<site> kholo / khol do" read as "open <site>"."""
    from .. import sites

    hi = re.match(r"^(?P<t>.+?)\s+(?:kholo|khol do|kholdo|chalu karo)$", s, re.I)
    words = f"open {hi.group('t')}" if hi else s
    got = sites.open_command(words)
    if got is None:
        return None
    m = _OPENED.match(words)
    said = m.group("a").strip() if m else ""
    return (*got, "" if "." in said or _ON_THE_WEB.search(said) else re.sub(r"\s+app$", "", said, flags=re.I))


def bind(inst: Instant, obs: Observation, pointer: Optional[tuple] = None, browser: bool = False) -> Optional[list]:
    """The instant's Commands on this look, or None (the planner decides): click needs a control under the pointer,
    type needs a focused field, the browser phrases need a supported browser in front."""
    if inst.kind == "open_site":
        return list(inst.commands)  # G1: needs no window
    if inst.browser_only and obs.lane != Lane.WEB:
        # `browser`: a known browser's window is the task's, though its page couldn't be read as a page (Windows
        # reads no browser page yet: live, 19 Dec, "scroll to the top" in Edge went to the AI, 20 s). Its keys work
        # there as in the web lane; "back" is a web-lane command the window lane has no way to do
        if not browser or any(c.kind != CommandKind.KEY for c in inst.commands):
            return None
    if inst.kind == "type":
        f = focused_field(obs)
        if f is None:
            return None
        # a box that already holds words: typed at the cursor, as a person would (`type @N` replaces what is in it)
        return [Command(CommandKind.TYPE, ref=None if f.value else f.ref, text=inst.text)]
    if inst.kind == "click":
        c = control_at(obs, pointer)
        if c is None:
            return None
        if inst.text == "double":
            return [Command(CommandKind.CLICK, ref=c.ref, count=2)]
        if inst.text == "right":
            return [Command(CommandKind.CLICK, ref=c.ref, button="right")]
        return [Command(CommandKind.CLICK, ref=c.ref)]
    if inst.kind == "sideways":
        if not pointer:
            return None
        x, y = int(pointer[0]), int(pointer[1])
        return [Command(CommandKind.SCROLL, direction=inst.direction, amount=min(MAX_SCROLL, 3 * inst.count), x=x,
                        y=y)]
    return list(inst.commands) or None


_FIELD_ROLES = {"textbox", "searchbox", "textfield", "text field", "textarea", "combobox", "search field"}


def focused_field(obs: Observation) -> Optional[Control]:
    return next((c for c in obs.controls if "focused" in c.state and (c.role or "").lower() in _FIELD_ROLES), None)


def control_at(obs: Observation, pointer: Optional[tuple]) -> Optional[Control]:
    """The smallest listed control whose box holds the pointer (boxes and the pointer in the same screen points)."""
    if not pointer:
        return None
    x, y = pointer
    hits = [c for c in obs.controls if c.box and c.box[0] <= x < c.box[0] + c.box[2]
            and c.box[1] <= y < c.box[1] + c.box[3]]
    return min(hits, key=lambda c: c.box[2] * c.box[3]) if hits else None
