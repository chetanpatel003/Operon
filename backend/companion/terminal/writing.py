"""A Word document from one AI reply (terminal/instant.py "write"): the AI writes the words, code does
the rest: makes the .docx with Oculiz's own writer (no Python or Word add-in needed), and says how long
it really came out. Files opens it."""

from __future__ import annotations

import datetime
import os
import re

from .. import folders

DEFAULT_WORDS = 500
MAX_WORDS = 1300     # what one reply on the server's Files route can hold
MAX_TOKENS = 2000    # that route's ceiling (worker/src/index.js)
TOO_SHORT = 40       # a refusal or a stray line, not a document

SYSTEM = (
    "You write documents for the user. Reply with the document only. The first line is its title. Then the "
    "paragraphs, separated by blank lines. No markdown, no lists of sources, no remarks about the document. "
    "Write what you are sure of; leave out any figure or quote you are not sure of.")


def wanted(count: int) -> int:
    return min(count or DEFAULT_WORDS, MAX_WORDS)


def user_prompt(topic: str, form: str, count: int) -> str:
    today = datetime.date.today().isoformat()
    return (f"Today is {today}.\nWrite this {form or 'document'} in about {wanted(count)} words.\n"
            f"Subject, in the user's words: {topic}")


def _plain(line: str) -> str:
    """One paragraph, safe inside a single-quoted command word."""
    s = line.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = s.replace("```", "").replace("**", "")
    return re.sub(r"\s+", " ", s).strip().lstrip("#").strip()


def paragraphs(reply: str) -> list[str]:
    return [p for p in (_plain(x) for x in re.split(r"\n+", reply or "")) if p]


def _file_name(title: str) -> str:
    name = re.sub(r"[^\w \-]", "", title)[:60].strip()
    return (name or "Oculiz document") + ".docx"


def _q(s: str, win: bool) -> str:
    return "'" + s.replace("'", "''" if win else "'\\''") + "'"


def documents(home: str) -> str:
    known = folders.known_folder("Documents") if os.name == "nt" else ""
    return known or os.path.join(home, "Documents")


def lines(reply: str, count: int, home: str, win: bool) -> list[str] | None:
    """The command lines that make and open the document, or None when the reply isn't one."""
    paras = paragraphs(reply)
    body = sum(len(p.split()) for p in paras[1:])
    if len(paras) < 2 or body < TOO_SHORT:
        return None
    path = os.path.join(documents(home), _file_name(paras[0]))
    stem, n = path[:-5], 2
    while os.path.exists(path):
        path, n = f"{stem} {n}.docx", n + 1
    note = f"{body} words, written by the AI from memory, so check the facts."
    asked = wanted(count) if count else 0
    if count > MAX_WORDS:
        note = f"{body} words: I can write up to about {MAX_WORDS} in one go. Check the facts."
    elif asked and body < asked * 0.85:
        note = f"It came out at {body} words, short of the {asked} you asked for. Check the facts."
    lang = "powershell" if win else "bash"
    make = "oculiz doc create " + " ".join([_q(path, win), *(_q(p, win) for p in paras)])
    return [f"```{lang}\n{make}\n```\nnote({note!r})"]  # Files opens a document it has just made
