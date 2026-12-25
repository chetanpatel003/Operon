"""The translator: the model's one-line reply -> one Command, or a refusal with a reason code (UIX-A step 1).

The reply is data. It is split into words by this file's own tokenizer and matched against the command language in
docs/ui-executor-design.md; it is never run, evaluated or passed to a shell. Anything that isn't exactly one command of
that language is refused with one of errors' codes (unknown_command, missing_argument, bad_argument, code_refused) and
logged. Typed text and URLs inside quotes are values for the driver: they are checked for size and shape here, and
for where they came from in scope.py.

Nothing in this module starts a program (tests/terminal_guard.py still passes).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from . import errors
from .keys import NEVER_NOTE, canonical, never
from .types import DIRECTIONS, MAX_CLICKS, MAX_SCROLL, MODIFIERS, REQUIRES, Command, CommandKind

log = logging.getLogger("oculiz.autopilot.translator")

MAX_REPLY = 4000
MAX_TEXT = 500  # type / select / wait_for
MAX_WRITE = 3000  # type: a note, a list, an email written into an app
MAX_WORDS = 400  # ask (characters)
# say / done: the answer shown in the card. Live, 18 Dec: a correct summary of an email (430 characters) was refused as
# "too long" and the task went round until it timed out. An answer card holds a paragraph or two.
MAX_ANSWER = 1500
# F250b (UIX-R R4, the driver's D1): an ask with fewer than 2 choices gets these, written by code (the contract's
# choices stay required). The loop reads them as what they say: carry on, or stop the task.
CARRY_ON = "Done, carry on"
STOP_CHOICE = "Stop"
# R5.1 (the driver's D4): a bare `ask` (no question, or only spaces) is a hand-over, not a refusal. The loop puts the
# page's host (or the app) into this question by code; the choices are D1's.
BARE_ASK = "I need you for this step. Done, carry on, or Stop?"
MAX_URL = 2000
MAX_REF = 1_000_000
MAX_CHOICES = 6

# Verbs of the language, and the kind each means. "open" takes a second word (url or app).
_VERBS = {
    "click": CommandKind.CLICK, "click_at": CommandKind.CLICK_AT, "type": CommandKind.TYPE, "select": CommandKind.SELECT, "key": CommandKind.KEY,
    "scroll": CommandKind.SCROLL, "wait_for": CommandKind.WAIT_FOR, "back": CommandKind.BACK,
    "say": CommandKind.SAY, "ask": CommandKind.ASK, "done": CommandKind.DONE,
    "open_url": CommandKind.OPEN_URL, "open_app": CommandKind.OPEN_APP,
    # Freefall parity
    "drag": CommandKind.DRAG, "hover": CommandKind.HOVER, "point": CommandKind.POINT, "circle": CommandKind.CIRCLE,
    "arrow": CommandKind.ARROW, "highlight": CommandKind.HIGHLIGHT, "clear": CommandKind.CLEAR,
}
# The first words a line of the language can have.
FIRST_WORDS = frozenset(_VERBS) | {"open"}
MAX_COORD = 100000
_BUTTON_WORDS = {"left": "left", "right": "right", "middle": "middle"}
_COUNT_WORDS = {"double": 2, "triple": 3, "x2": 2, "x3": 3}
_MOD_WORDS = {"shift": "shift", "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "cmd": "cmd",
              "command": "cmd"}

# Shell or code shapes outside quotes. A reply with one is code, not a step.
_CODE_OUTSIDE = re.compile(r"[;|&`<>{}$\\]|\$\(|&&|\|\||\bimport\b|\bdef\b|\bexec\b|\beval\b|\bos\.|\bsubprocess\b")
_TYPES = re.compile(r'type\s+(?:@\d+\s+)?"', re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass(frozen=True)
class Parsed:
    """A translation: a Command, or a refusal (`reason` an errors code, `detail` for the log only)."""
    command: Optional[Command] = None
    reason: str = ""
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.command is not None


class _Bad(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def _tokens(s: str) -> list[tuple[str, str]]:
    """Words of one line as (kind, value): kind "str" for a "quoted string" (\\" and \\\\ escapes), "word" for a bare
    word, "[" and "]" and "," for a choice list. Nothing outside quotes may look like code."""
    out: list[tuple[str, str]] = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch.isspace():
            i += 1
        elif ch == '"':
            i += 1
            buf: list[str] = []
            while True:
                if i >= n:
                    raise _Bad(errors.BAD_ARGUMENT, "unterminated string")
                c = s[i]
                if c == "\\" and i + 1 < n and s[i + 1] in '"\\':
                    buf.append(s[i + 1])
                    i += 2
                elif c == '"':
                    i += 1
                    break
                else:
                    buf.append(c)
                    i += 1
            out.append(("str", "".join(buf)))
        elif ch in "[],":
            out.append((ch, ch))
            i += 1
        else:
            j = i
            while j < n and not s[j].isspace() and s[j] not in '"[],':
                j += 1
            word = s[i:j]
            if _CODE_OUTSIDE.search(word):
                raise _Bad(errors.CODE_REFUSED, "code outside quotes")
            out.append(("word", word))
            i = j
    return out


def _text(tok: tuple[str, str], limit: int, what: str, lines: bool = False) -> str:
    if tok[0] != "str":
        raise _Bad(errors.BAD_ARGUMENT, f"{what} must be in quotes")
    v = tok[1].replace("\\n", "\n") if lines else tok[1]
    if len(v) > limit:
        raise _Bad(errors.BAD_ARGUMENT, f"{what} too long: {len(v)} characters, at most {limit}; shorten it or do it in parts")
    if _CONTROL.search(v) or (not lines and "\n" in v) or "\r" in v:
        raise _Bad(errors.BAD_ARGUMENT, f"{what} has control characters")
    return v


def _ref(tok: tuple[str, str]) -> int:
    m = re.fullmatch(r"@(\d{1,7})", tok[1]) if tok[0] == "word" else None
    if not m or int(m.group(1)) > MAX_REF:
        raise _Bad(errors.BAD_ARGUMENT, "ref must look like @12")
    return int(m.group(1))


def _numbers(toks: list) -> list[float]:
    """Bare numbers, with or without commas between them ("920,715 40" or "920 715 40"); anything else is refused."""
    out: list[float] = []
    for t in toks:
        if t[0] == ",":
            continue
        if t[0] != "word":
            raise _Bad(errors.BAD_ARGUMENT, "points must be numbers")
        for part in t[1].split(","):
            if not part:
                continue
            try:
                v = float(part)
            except ValueError:
                raise _Bad(errors.BAD_ARGUMENT, "points must be numbers") from None
            if not abs(v) < MAX_COORD or v != v:
                raise _Bad(errors.BAD_ARGUMENT, "point out of range")
            out.append(v)
    return out


def _label(tok: tuple[str, str], what: str) -> str:
    if tok[0] != "str":
        raise _Bad(errors.MISSING_ARGUMENT, f'{what} needs a "label"')
    label = " ".join(str(tok[1]).split())
    if not label or _CONTROL.search(label):
        raise _Bad(errors.BAD_ARGUMENT, f"{what}'s label is 1-40 characters")
    if len(label) > 40:
        # Live, 18 Dec (Gmail): click_at with the email's 50-character subject as its label was refused and the turn
        # was planned again (~4.5 s). A label only describes the point: it is cut to 40 characters, never refused.
        label = label[:39].rstrip() + "…"
    return label


def _points_label(rest: list, what: str) -> tuple[list[float], str, list]:
    """Numbers, then one "label", then option words: (numbers, label, the words after the label)."""
    at = next((i for i, t in enumerate(rest) if t[0] == "str"), None)
    if at is None:
        raise _Bad(errors.MISSING_ARGUMENT, f'{what} needs x,y "label"')
    return _numbers(rest[:at]), _label(rest[at], what), rest[at + 1:]


def _click_options(words: list, allow_button: bool) -> dict:
    """Option words after a click or drag: a button (right, middle), presses (double, triple) and held keys (shift,
    ctrl, alt, cmd). Each at most once; anything else is refused."""
    button, count, mods = "left", 1, []
    seen: set = set()
    for t in words:
        if t[0] != "word":
            raise _Bad(errors.BAD_ARGUMENT, "extra words after the command")
        w = t[1].lower()
        if w in seen:
            raise _Bad(errors.BAD_ARGUMENT, "repeated option")
        seen.add(w)
        if allow_button and w in _BUTTON_WORDS:
            button = _BUTTON_WORDS[w]
        elif allow_button and w in _COUNT_WORDS:
            count = _COUNT_WORDS[w]
        elif w in _MOD_WORDS and _MOD_WORDS[w] not in mods:
            mods.append(_MOD_WORDS[w])
        else:
            raise _Bad(errors.BAD_ARGUMENT, "extra words after the command")
    if count > MAX_CLICKS:
        raise _Bad(errors.BAD_ARGUMENT, "too many presses")
    return {"button": button, "count": count, "mods": tuple(m for m in MODIFIERS if m in mods)}


def safe_url(url: str) -> bool:
    """http(s) with a host and no login in it; javascript:, file:, data: and the like are never a page to open."""
    if not url or len(url) > MAX_URL or _CONTROL.search(url) or any(c.isspace() for c in url):
        return False
    try:
        u = urlsplit(url)
        host = u.hostname
        return u.scheme in ("http", "https") and bool(host) and u.username is None and u.password is None
    except ValueError:
        return False


def _verb(toks: list[tuple[str, str]]) -> tuple[str, CommandKind, list]:
    """The command a line starts with: (its word, its kind, the words after it). "open" takes its second word: url, app."""
    if not toks:
        raise _Bad(errors.MISSING_ARGUMENT, "empty reply")
    if toks[0][0] != "word":
        raise _Bad(errors.UNKNOWN_COMMAND, "no verb")
    verb, rest = toks[0][1].lower(), toks[1:]
    if verb == "open":
        if not rest or rest[0][0] != "word" or rest[0][1].lower() not in ("url", "app"):
            raise _Bad(errors.UNKNOWN_COMMAND if rest else errors.MISSING_ARGUMENT, "open what")
        verb = "open_" + rest[0][1].lower()
        rest = rest[1:]
    kind = _VERBS.get(verb)
    if kind is None:
        raise _Bad(errors.UNKNOWN_COMMAND, f"verb {verb[:20]!r}")
    return verb, kind, rest


def _parse(reply: str) -> Command:
    if not isinstance(reply, str) or not reply.strip():
        raise _Bad(errors.MISSING_ARGUMENT, "empty reply")
    if len(reply) > MAX_REPLY:
        raise _Bad(errors.BAD_ARGUMENT, "reply too long")
    s = reply.strip()
    if "```" in s:
        raise _Bad(errors.CODE_REFUSED, "code fence")
    if ("\n" in s or "\r" in s) and not _TYPES.match(s):
        raise _Bad(errors.BAD_ARGUMENT, "more than one line")
    _, kind, rest = _verb(_tokens(s))

    def need(count: int) -> None:
        if len(rest) < count:
            raise _Bad(errors.MISSING_ARGUMENT, f"{kind.value} needs {count} more")

    def exactly(count: int) -> None:
        need(count)
        if len(rest) > count:
            raise _Bad(errors.BAD_ARGUMENT, "extra words after the command")

    if kind is CommandKind.CLICK:
        need(1)
        opts = _click_options(rest[1:], allow_button=True)
        cmd = Command(kind, ref=_ref(rest[0]), **opts)
    elif kind is CommandKind.CLICK_AT:
        # H0: "click_at 920,715" or "click_at 920 715": logical points of this turn's screenshot (the Driver checks
        # they're inside the app in front, not on a secure field or a sensitive region). Freefall parity: words after
        # the label choose the button, the presses and held keys: click_at 920,715 "Report.docx" double
        pts, label, after = _points_label(rest, kind.value)
        if len(pts) != 2:
            raise _Bad(errors.MISSING_ARGUMENT, "click_at needs x,y")
        cmd = Command(kind, x=pts[0], y=pts[1], text=label, **_click_options(after, allow_button=True))
    elif kind is CommandKind.DRAG:
        pts, label, after = _points_label(rest, kind.value)
        if len(pts) != 4:
            raise _Bad(errors.MISSING_ARGUMENT, "drag needs x1,y1 x2,y2")
        opts = _click_options(after, allow_button=False)
        cmd = Command(kind, x=pts[0], y=pts[1], x2=pts[2], y2=pts[3], text=label, mods=opts["mods"])
    elif kind is CommandKind.HOVER:
        pts, label, after = _points_label(rest, kind.value)
        if len(pts) != 2 or after:
            raise _Bad(errors.MISSING_ARGUMENT if len(pts) != 2 else errors.BAD_ARGUMENT, "hover x,y \"label\"")
        cmd = Command(kind, x=pts[0], y=pts[1], text=label)
    elif kind is CommandKind.POINT:
        if rest and rest[0][0] == "word" and rest[0][1].startswith("@"):
            exactly(2)
            cmd = Command(kind, ref=_ref(rest[0]), text=_label(rest[1], kind.value))
        else:
            pts, label, after = _points_label(rest, kind.value)
            if len(pts) != 2 or after:
                raise _Bad(errors.MISSING_ARGUMENT if len(pts) != 2 else errors.BAD_ARGUMENT, "point x,y \"label\"")
            cmd = Command(kind, x=pts[0], y=pts[1], text=label)
    elif kind is CommandKind.CIRCLE:
        pts = _numbers(rest)
        if len(pts) != 3:
            raise _Bad(errors.MISSING_ARGUMENT, "circle x,y r")
        if not 2 <= pts[2] <= 2000:
            raise _Bad(errors.BAD_ARGUMENT, "circle radius")
        cmd = Command(kind, x=pts[0], y=pts[1], r=pts[2])
    elif kind is CommandKind.ARROW:
        pts = _numbers(rest)
        if len(pts) != 4:
            raise _Bad(errors.MISSING_ARGUMENT, "arrow x1,y1 x2,y2")
        if pts[0] == pts[2] and pts[1] == pts[3]:
            raise _Bad(errors.BAD_ARGUMENT, "arrow with both ends on one point")
        cmd = Command(kind, x=pts[0], y=pts[1], x2=pts[2], y2=pts[3])
    elif kind is CommandKind.HIGHLIGHT:
        if rest and rest[0][0] == "word" and rest[0][1].startswith("@"):
            exactly(1)
            cmd = Command(kind, ref=_ref(rest[0]))
        else:
            pts = _numbers(rest)
            if len(pts) != 4:
                raise _Bad(errors.MISSING_ARGUMENT, "highlight x,y w,h or @N")
            if not (pts[2] > 0 and pts[3] > 0):
                raise _Bad(errors.BAD_ARGUMENT, "highlight size")
            cmd = Command(kind, x=pts[0], y=pts[1], w=pts[2], h=pts[3])
    elif kind is CommandKind.CLEAR:
        exactly(0)
        cmd = Command(kind)
    elif kind is CommandKind.TYPE and rest and rest[0][0] == "str":
        exactly(1)  # type "text": where the cursor is
        cmd = Command(kind, text=_text(rest[0], MAX_WRITE, "text", True))
    elif kind in (CommandKind.TYPE, CommandKind.SELECT):
        exactly(2)
        # text to write may be a list, a letter: it goes in as one paste, so a line break never presses Enter
        writes = kind is CommandKind.TYPE
        cmd = Command(kind, ref=_ref(rest[0]), text=_text(rest[1], MAX_WRITE if writes else MAX_TEXT, "text", writes))
    elif kind is CommandKind.KEY:
        exactly(1)
        k = _text(rest[0], 40, "key") if rest[0][0] == "str" else rest[0][1]
        name = canonical(k)
        if not name:
            raise _Bad(errors.BAD_ARGUMENT, NEVER_NOTE if never(k) else "no such key")
        cmd = Command(kind, key=name)
    elif kind is CommandKind.SCROLL:
        # scroll up|down|left|right [N] [at X,Y]: N notches (1-20); "at" a point of this screenshot moves the pointer
        need(1)
        d = rest[0][1].lower()
        if rest[0][0] == "str" or d not in DIRECTIONS:
            raise _Bad(errors.BAD_ARGUMENT, "direction")
        more = rest[1:]
        amount = 0
        if more and more[0][0] == "word" and more[0][1].isdigit():
            amount = int(more[0][1])
            if not 1 <= amount <= MAX_SCROLL:
                raise _Bad(errors.BAD_ARGUMENT, "scroll amount")
            more = more[1:]
        x = y = None
        if more:
            if more[0] != ("word", "at") and more[0][1].lower() != "at":
                raise _Bad(errors.BAD_ARGUMENT, "extra words after the command")
            pts = _numbers(more[1:])
            if len(pts) != 2:
                raise _Bad(errors.MISSING_ARGUMENT, "scroll at x,y")
            x, y = pts
        cmd = Command(kind, direction=d, amount=amount, x=x, y=y)
    elif kind is CommandKind.OPEN_URL:
        exactly(1)
        u = _text(rest[0], MAX_URL, "url")
        if not safe_url(u):
            raise _Bad(errors.BAD_ARGUMENT, "url not allowed")
        cmd = Command(kind, url=u)
    elif kind is CommandKind.OPEN_APP:
        exactly(1)
        cmd = Command(kind, app=_text(rest[0], 100, "app"))
    elif kind is CommandKind.WAIT_FOR:
        exactly(1)
        cmd = Command(kind, text=_text(rest[0], MAX_TEXT, "text"))
    elif kind is CommandKind.BACK:
        exactly(0)
        cmd = Command(kind)
    elif kind in (CommandKind.SAY, CommandKind.DONE):
        exactly(1)
        cmd = Command(kind, text=_text(rest[0], MAX_ANSWER, "text"))
    elif not rest or (rest[0][0] == "str" and not rest[0][1].strip() and len(rest) == 1):
        cmd = Command(kind, text=BARE_ASK, choices=(CARRY_ON, STOP_CHOICE))  # R5.1: a bare ask hands the step over
    else:  # ASK "question" ["a", "b"]; the list may be left out or short (F250b)
        need(1)
        q = _text(rest[0], MAX_WORDS, "question")
        body = rest[1:]
        items: list[str] = []
        if body:
            if body[0][0] != "[" or body[-1][0] != "]":
                raise _Bad(errors.BAD_ARGUMENT, "choices")
            expect_str = True
            for t in body[1:-1]:
                if expect_str:
                    items.append(_text(t, 100, "choice"))
                elif t[0] != ",":
                    raise _Bad(errors.BAD_ARGUMENT, "choices")
                expect_str = not expect_str
            if items and expect_str:  # a trailing comma
                raise _Bad(errors.BAD_ARGUMENT, "choices")
        if len(items) > MAX_CHOICES:
            raise _Bad(errors.BAD_ARGUMENT, "too many choices")
        cmd = Command(kind, text=q, choices=_with_code_choices(items))

    # The contract's own list of required fields must hold (defence against this file drifting from types.REQUIRES).
    for f in REQUIRES[kind]:
        v = getattr(cmd, f)
        if v is None or v == "" or v == ():
            raise _Bad(errors.MISSING_ARGUMENT, f)
    return cmd


def _with_code_choices(items: list[str]) -> tuple[str, ...]:
    """F250b: none -> carry on / stop; one -> it, plus stop (or carry on, if the one was stop); two or more: the
    model's own, unchanged."""
    if len(items) >= 2:
        return tuple(items)
    if not items:
        return (CARRY_ON, STOP_CHOICE)
    one = items[0]
    return (one, CARRY_ON) if one.strip().casefold() == STOP_CHOICE.casefold() else (one, STOP_CHOICE)


MAX_CHAIN = 3  # H3: commands in one reply


def translate_many(reply: str) -> list:
    """H3: a reply of up to MAX_CHAIN lines, one command each: their Parsed, in order. The first is the reply as
    translate() reads it when the reply is one line. A bad later line ends the list there (the lines before it stand);
    more than MAX_CHAIN lines, or a code fence anywhere, is a refusal of the whole reply."""
    if not isinstance(reply, str):
        return [translate(reply)]
    if "```" in reply:
        return [translate(reply)]
    lines = [ln.strip() for ln in reply.replace("\r", "\n").split("\n") if ln.strip()]
    if len(lines) <= 1:
        return [translate(reply)]
    if len(lines) > MAX_CHAIN:
        log.warning("autopilot translator refused a reply: %s (%s)", errors.BAD_ARGUMENT, "too many lines")
        return [Parsed(reason=errors.BAD_ARGUMENT, detail="too many lines")]
    out = []
    for ln in lines:
        p = translate(ln)
        if not p.ok:
            if not out:
                return [p]
            break
        out.append(p)
    return out


_OPTIONS = (*_BUTTON_WORDS, *_COUNT_WORDS, *_MOD_WORDS, "1", '"a"', '["a", "b"]')  # one of each thing a line can go on with


def may_become_another(line: str) -> bool:
    """A command line with no newline yet could still become another command, by this file's own grammar: its last
    number or bare word may be half of one ("click @2" of "click @22"), or options may follow it (a click's button, an
    ask's choices). An aside after it ("click @2 — the panel") says the command itself is over."""
    s = line.strip()
    if without_aside(s) and not _reads(s):
        return False
    return s[-1:] not in ('"', "]") or any(_reads(f"{s} {more}") for more in _OPTIONS)


def _reads(line: str) -> bool:
    try:
        return bool(_parse(line))
    except _Bad:
        return False


def without_aside(line: str) -> str:
    """A command line with the model's own aside after it ("click @12 "Text" — the panel opens"): the part before
    the first dash or semicolon outside quotes, or "" when there is no such aside. Live, 23 Dec (Canva)."""
    if not isinstance(line, str) or "\n" in line.strip():
        return ""
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif not quoted and (ch in "\u2014\u2013;" or (ch == "-" and line[i - 1:i + 2] in (" - ", " --"))):
            head = line[:i].rstrip()
            return head if head and head != line.strip() else ""
    return ""


def starts_command(line: str) -> bool:
    """This line is a command, not a sentence that starts with a command's word ("make 2 copies", "open the door"), by
    this file's own grammar: a whole command, one with an aside after it or its last quote missing, its word alone, or
    a word followed by what only a command has: an @ref, or a word with "_" in it and no plain word next."""
    s = without_aside(line) or line.strip()
    for text in (s, s + '"'):  # the closing quote may be missing
        try:
            verb, _, rest = _verb(_tokens(text))
        except _Bad:
            continue
        if rest and rest[0][0] == "word" and rest[0][1].startswith("@"):
            return True
        if not s[0].islower():
            return False  # a sentence of the answer: 'Type "hello"'
        if not rest or ("_" in verb and not (rest[0][0] == "word" and rest[0][1].isalpha())):
            return True
        try:
            _parse(text)
            return True
        except _Bad:
            continue
    return False


_SENTENCE = re.compile(r"\s*[A-Z][a-z]*[,:]?\s+(.+)")  # a word with a capital, then more words, on one line
_FULL_STOP = re.compile(r"[.!?:\u2026][\"'\u201d\u2019)]*\s*$")
# Their words may be the text itself, its quotes forgotten ("Type Hello, see you soon."), and what comes after them
# needs it typed, asked or waited for: never taken for a sentence.
_NEEDED = (CommandKind.TYPE, CommandKind.ASK, CommandKind.WAIT_FOR)
SENTENCE_WORDS = 5  # with no full stop: "Click the link to go on", not "Click Send"


def after_capital(line: str) -> str:
    """What follows the first word of a line that starts as a sentence does, with a capital; "" when it doesn't. The
    language is written in lower case, and so is every command in the logs (24 Dec: 810 of 810)."""
    m = _SENTENCE.fullmatch(line or "")
    return m.group(1).strip() if m else ""


def full_stop(line: str) -> bool:
    return bool(_FULL_STOP.search(line))


def is_sentence(line: str) -> bool:
    """A line that starts with one of this file's command words and is clearly a sentence, not a command written badly
    ("Click the link to go on"). A capital first, a plain word next (no quote, @ref or number: a command's), and a full
    stop, or enough words with no part of them a command. When it isn't clear it is a command (bug 75)."""
    rest = after_capital(line)
    if not rest[:1].isalpha() or re.search(r"@\d|://", rest):
        return False
    words, stop = line.split(), full_stop(line)
    try:
        _, kind, _ = _verb([("word", w) for w in words])
    except _Bad:  # "Open the inbox": the language has only open url and open app
        kind = None
    if kind in _NEEDED or kind in (CommandKind.OPEN_URL, CommandKind.OPEN_APP):
        return False
    if stop:
        return len(words) > 2 and not _reads(_FULL_STOP.sub("", line))
    return len(words) >= SENTENCE_WORDS and kind not in (CommandKind.SAY, CommandKind.DONE) and not _reads(" ".join(words[:2]))


def translate(reply: str) -> Parsed:
    """The reply's one Command, or a refusal. Never raises, never runs anything."""
    try:
        cmd = _parse(reply)
        return Parsed(command=cmd)
    except _Bad as e:
        head = without_aside(reply)
        if head:
            try:
                return Parsed(command=_parse(head))  # the command stands; the aside is dropped, never run
            except _Bad:
                pass
        # The log holds the code and the reason only: not the reply (it may hold what the page told the model).
        log.warning("autopilot translator refused a reply: %s (%s)", e.reason, e.detail)
        return Parsed(reason=e.reason, detail=e.detail)
    except Exception:  # a bug here must still be a refusal, never a crash or a run
        log.exception("autopilot translator failed")
        return Parsed(reason=errors.BAD_ARGUMENT, detail="internal")
