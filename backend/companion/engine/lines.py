"""Cut a streamed planner reply into whole command lines, each handed on the moment its newline arrives.

A line counts only once it is ended: "click @2" never runs while "click @22" is still being written. The last line
of a reply, with no newline, is handed on only when the stream ends by itself (flush); one that stopped early leaves
it unfinished (cut). Blank lines and a code fence are
dropped here; the translator refuses anything else that isn't a command.
"""

from __future__ import annotations

import re
from typing import Optional

from ..autopilot.translator import FIRST_WORDS, MAX_REPLY, starts_command

# The one length limit here, for memory and junk: the most a whole reply may hold, so no real command meets it. What a
# command may hold (text to type, an address, a brief) is its own reader's limit, which tells the planner.
MAX_LINE = MAX_REPLY
KEEP = 80  # characters kept of each end of a longer line: how it starts, and whether its quote has closed


class TooLong(str):
    """A line over MAX_LINE, never run: its first words (the planner is told which line), and in `chars` its length."""
    chars = 0


_DONE = re.compile(r'\s*(?:done|type(?:\s+@\d{1,7})?)\s+"', re.IGNORECASE)  # an answer, or text to write: either may have lines
# a task handed on in words (live, 23 Dec: a 5-slide deck's brief, over several lines with a file name in quotes, was
# dropped as junk lines and the task failed): it may have lines and quotes, and only its last quote closes it
_TASK = re.compile(r'\s*(?:make|files|job|web)\s+"', re.IGNORECASE)


def _open_answer(s: str) -> bool:
    """`done "…` whose closing quote hasn't come: the answer goes on over the next lines (live, 18 Dec: a list of
    trains, one a line, was read as a command a line, and the task failed)."""
    m = _DONE.match(s) or _TASK.match(s)
    if m and s.lstrip()[:4].lower() == "done":
        return True  # the last thing a reply says: a line of it may end in a quoted word, so only the reply's end ends it
    rest = s[m.end():].rstrip() if m else ""
    return bool(m) and (not rest.endswith('"') or rest.endswith('\\"'))


# The first words of the lines the engine reads itself, and how what follows each begins; every other command is the
# translator's. A word is added here once: what is an attempt and what is cut off an answer both read this table.
_WORDS = r'"'
ENGINE_FORMS = {
    "step": _WORDS, "files": _WORDS, "make": _WORDS, "job": _WORDS, "web": _WORDS, "pc": _WORDS, "play": _WORDS,
    "routine": r'(?:save|run)\s+"', "screen": r"$",
    "office": r"[A-Za-z]\w*(?:\.\w|\(|\s*=)|each\s+\w+\s+in\b",  # a statement: Range("A1").Value = 1
}
ENGINE_WORDS = frozenset(ENGINE_FORMS)


def is_attempt(line: str) -> bool:
    """The line starts with a word of the command language: a command, or one written wrongly. Anything else is prose."""
    m = re.match(r"\s*([A-Za-z_]+)", line or "")
    return bool(m) and m.group(1).lower() in ENGINE_WORDS | FIRST_WORDS


def is_command(row: str) -> bool:
    """A line written as a command, not a sentence that only starts with one's word: "make 2 copies" is a sentence."""
    word, _, rest = row.strip().partition(" ")
    form = ENGINE_FORMS.get(word)
    return bool(re.match(form, rest.strip()) or not rest) if form else starts_command(row)


def _answer_only(s: str) -> str:
    """A `done "…"` as it was when the reply ended, without commands written after its closing quote."""
    rows = s.split("\n")
    for i in range(1, len(rows)):
        if rows[i - 1].rstrip().endswith('"') and is_command(rows[i]):
            return "\n".join(rows[:i])
    return s


def answer(line: str) -> str:
    """The words of a `done "…"` or `say "…"` line, whatever quotes or line breaks are in them; "" when there are none."""
    m = re.match(r'\s*(?:done|say)\s+"(.*)$', line or "", re.IGNORECASE | re.DOTALL)
    if not m:
        return ""
    s = re.sub(r'"[\s.;]*$', "", m.group(1)) if not m.group(1).rstrip().endswith('\\"') else m.group(1)
    s = s.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
    # Live, 19 Dec: the AI closed its quote after "four items:" and wrote the list after it: a quote left alone at the
    # end of a line is that closing mark, never words
    s = "\n".join(x.rstrip()[:-1].rstrip() if x.rstrip().endswith('"') and x.count('"') % 2 else x for x in s.split("\n"))
    # Live, 19 Dec: the AI wrote each line as its own string, one after the other ('…on Windows:" "1. Right-click…."
    # "2. Open…'): a quote that closes a sentence (or a colon, a bracket) and opens again is a new line, never words.
    s = re.sub(r'(?<=[.:!?)])"[ \t]+"(?=\S)', "\n", s)
    s = "\n".join(x.lstrip()[1:] if x.lstrip().startswith('"') and x.count('"') % 2 else x for x in s.split("\n"))
    # The same strings one a line ('…Windows 11:' / '"1. Right-click…"' / '"2. Click Background."'): in an answer
    # of several lines, a line that is one whole quoted string is that string
    rows = s.split("\n")
    if len(rows) > 1:
        s = "\n".join(m.group(1) if (m := re.fullmatch(r'\s*"([^"]+)"\s*', x)) else x for x in rows)
    return tidy(re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", s))


def tidy(text: str) -> str:
    """An answer as the card shows it: no markdown marks, and every kind of bullet the same ("• "), one a line."""
    s = text.strip()
    if "\n" not in s and len(re.findall(r"(?:^|\s)•\s", s)) >= 2:  # a list written on one line
        s = re.sub(r"\s*•\s+", "\n• ", s).strip()
    out = []
    for x in s.split("\n"):
        x = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), x)
        x = re.sub(r"^\s*#{1,6}\s+", "", x)
        x = re.sub(r"^\s*(?:[-*•–]|\u25e6|\u25aa)\s+", "• ", x).rstrip()
        if x.strip():
            out.append(x)
    return "\n".join(out)


class LineReader:
    def __init__(self) -> None:
        self._buf = ""
        self._gone = 0  # characters of the line being read that were let go

    def feed(self, chunk: str) -> list[str]:
        if not chunk:
            return []
        self._buf += chunk.replace("\r\n", "\n").replace("\r", "\n")
        out: list[str] = []
        at = 0
        while (end := self._buf.find("\n", at)) >= 0:
            if _open_answer(self._buf[:end]):
                at = end + 1
                continue
            line, self._buf, at = self._buf[:end], self._buf[end + 1:], 0
            self._take(line, out)
        if len(self._buf) > MAX_LINE:
            self._shorten()
        return out

    def _shorten(self) -> None:
        """Let go of the middle of a line over the limit; the line itself goes on to its own end. Its rest is never read
        as new lines: an email's own words ("click @3") would run as commands. The backslash keeps the join from
        reading as a closing quote."""
        s = self._buf.lstrip()
        if len(s) > MAX_LINE:
            kept = s[:KEEP] + "\\" + s[-KEEP:]
            self._gone += len(s) - len(kept)
            s = kept
        self._buf = s

    def flush(self) -> list[str]:
        out: list[str] = []
        line, self._buf = self._buf, ""
        self._take(_answer_only(line) if _DONE.match(line) else line, out)
        return out

    def cut(self) -> tuple[list[str], str]:
        """The stream stopped early: (whole lines still held, the unfinished last line). Only an answer is held whole:
        its newline and its closing quote came, and it was waiting for the reply's end."""
        if self._buf.endswith("\n") and re.search(r'(?<!\\)"\s*$', self._buf):
            return self.flush(), ""
        tail, self._buf, self._gone = self._buf.strip(), "", 0
        return [], "" if tail.startswith("```") else tail

    def _take(self, line: str, out: list[str]) -> None:
        s = line.strip()
        if not s or s.startswith("```"):
            return
        chars, self._gone = len(s) + self._gone, 0
        if chars > MAX_LINE:
            s = TooLong(s[:KEEP])
            s.chars = chars
        out.append(s)


_SAY_DONE = re.compile(r'^\s*(say|done)\s+"(.*)"\s*$', re.I | re.S)
_FACT = re.compile(r"[₹$€£¥]?\d[\d,.:]*%?")


def said_of(line: str, kind: str) -> Optional[str]:
    """The text of a `say "..."` (kind "say") or `done "..."` (kind "done") line, else None."""
    m = _SAY_DONE.match(line or "")
    return m.group(2) if m and m.group(1).lower() == kind else None


def covers(done_text: str, say_text: str) -> bool:
    """The done line already tells what the say line before it told: every number and price in it, and most of its
    words. Live, 23 Dec (Amazon): 'say "Atomic Habits is ₹541..."' then 'done "...is ₹541 ... (40% off)..."' said
    the same answer twice."""
    d, s = (done_text or "").lower(), (say_text or "").lower()
    if not d or not s:
        return False
    facts = [f.strip(".,") for f in _FACT.findall(s)]
    if any(f and f not in d for f in facts):
        return False
    words = [w for w in re.findall(r"[a-z\u0900-\u097f]{3,}", s)]
    if not words:
        return bool(facts)
    return sum(w in d for w in words) >= 0.6 * len(words)
