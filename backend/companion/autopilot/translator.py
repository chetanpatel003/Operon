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
from .types import DIRECTIONS, KEYS, REQUIRES, Command, CommandKind

log = logging.getLogger("oculiz.autopilot.translator")

MAX_REPLY = 4000
MAX_TEXT = 500  # type / select / wait_for
MAX_WORDS = 400  # say / ask / done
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
}
_KEYS_BY_LOWER = {k.lower(): k for k in KEYS}

# Shell or code shapes outside quotes. A reply with one is code, not a step.
_CODE_OUTSIDE = re.compile(r"[;|&`<>{}$\\]|\$\(|&&|\|\||\bimport\b|\bdef\b|\bexec\b|\beval\b|\bos\.|\bsubprocess\b")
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


def _text(tok: tuple[str, str], limit: int, what: str) -> str:
    if tok[0] != "str":
        raise _Bad(errors.BAD_ARGUMENT, f"{what} must be in quotes")
    v = tok[1]
    if len(v) > limit or _CONTROL.search(v) or "\n" in v or "\r" in v:
        raise _Bad(errors.BAD_ARGUMENT, f"{what} too long or has control characters")
    return v


def _ref(tok: tuple[str, str]) -> int:
    m = re.fullmatch(r"@(\d{1,7})", tok[1]) if tok[0] == "word" else None
    if not m or int(m.group(1)) > MAX_REF:
        raise _Bad(errors.BAD_ARGUMENT, "ref must look like @12")
    return int(m.group(1))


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


def _parse(reply: str) -> Command:
    if not isinstance(reply, str) or not reply.strip():
        raise _Bad(errors.MISSING_ARGUMENT, "empty reply")
    if len(reply) > MAX_REPLY:
        raise _Bad(errors.BAD_ARGUMENT, "reply too long")
    s = reply.strip()
    if "```" in s:
        raise _Bad(errors.CODE_REFUSED, "code fence")
    if "\n" in s or "\r" in s:
        raise _Bad(errors.BAD_ARGUMENT, "more than one line")
    toks = _tokens(s)
    if not toks:
        raise _Bad(errors.MISSING_ARGUMENT, "empty reply")
    head = toks[0]
    if head[0] != "word":
        raise _Bad(errors.UNKNOWN_COMMAND, "no verb")
    verb = head[1].lower()
    rest = toks[1:]
    if verb == "open":
        if not rest or rest[0][0] != "word" or rest[0][1].lower() not in ("url", "app"):
            raise _Bad(errors.UNKNOWN_COMMAND if rest else errors.MISSING_ARGUMENT, "open what")
        verb = "open_" + rest[0][1].lower()
        rest = rest[1:]
    kind = _VERBS.get(verb)
    if kind is None:
        raise _Bad(errors.UNKNOWN_COMMAND, f"verb {verb[:20]!r}")

    def need(count: int) -> None:
        if len(rest) < count:
            raise _Bad(errors.MISSING_ARGUMENT, f"{kind.value} needs {count} more")

    def exactly(count: int) -> None:
        need(count)
        if len(rest) > count:
            raise _Bad(errors.BAD_ARGUMENT, "extra words after the command")

    if kind is CommandKind.CLICK:
        exactly(1)
        cmd = Command(kind, ref=_ref(rest[0]))
    elif kind is CommandKind.CLICK_AT:
        # H0: "click_at 920,715" or "click_at 920 715": logical points of this turn's screenshot (the Driver checks
        # they're inside the app in front, not on a secure field or a sensitive region)
        label_tok = rest[-1] if rest and rest[-1][0] == "str" else None
        if label_tok is None:
            raise _Bad(errors.MISSING_ARGUMENT, 'click_at needs x,y "label"')
        label = " ".join(str(label_tok[1]).split())
        if not label or len(label) > 40:
            raise _Bad(errors.BAD_ARGUMENT, "click_at's label is 1-40 characters")
        rest = rest[:-1]
        words = "".join(str(t[1]) for t in rest).replace(" ", "")
        parts = words.split(",") if "," in words else [str(t[1]) for t in rest]
        if len(parts) != 2:
            raise _Bad(errors.MISSING_ARGUMENT, "click_at needs x,y")
        try:
            x, y = float(parts[0]), float(parts[1])
        except ValueError:
            raise _Bad(errors.BAD_ARGUMENT, "click_at x,y must be numbers") from None
        if not (abs(x) < 100000 and abs(y) < 100000):
            raise _Bad(errors.BAD_ARGUMENT, "click_at point out of range")
        cmd = Command(kind, x=x, y=y, text=label)
    elif kind in (CommandKind.TYPE, CommandKind.SELECT):
        exactly(2)
        cmd = Command(kind, ref=_ref(rest[0]), text=_text(rest[1], MAX_TEXT, "text"))
    elif kind is CommandKind.KEY:
        exactly(1)
        k = _text(rest[0], 20, "key") if rest[0][0] == "str" else rest[0][1]
        if k.lower() not in _KEYS_BY_LOWER:
            raise _Bad(errors.BAD_ARGUMENT, "key not allowed")
        cmd = Command(kind, key=_KEYS_BY_LOWER[k.lower()])
    elif kind is CommandKind.SCROLL:
        exactly(1)
        d = rest[0][1].lower()
        if rest[0][0] == "str" or d not in DIRECTIONS:
            raise _Bad(errors.BAD_ARGUMENT, "direction")
        cmd = Command(kind, direction=d)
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
        cmd = Command(kind, text=_text(rest[0], MAX_WORDS, "text"))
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


def translate(reply: str) -> Parsed:
    """The reply's one Command, or a refusal. Never raises, never runs anything."""
    try:
        cmd = _parse(reply)
        return Parsed(command=cmd)
    except _Bad as e:
        # The log holds the code and the reason only: not the reply (it may hold what the page told the model).
        log.warning("autopilot translator refused a reply: %s (%s)", e.reason, e.detail)
        return Parsed(reason=e.reason, detail=e.detail)
    except Exception:  # a bug here must still be a refusal, never a crash or a run
        log.exception("autopilot translator failed")
        return Parsed(reason=errors.BAD_ARGUMENT, detail="internal")
