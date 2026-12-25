"""References worked out in code (F106, step d): "the second one", "the last one", "the other one" and "it", against
the current task first. They reach an older task only when the user names it (the resolver's "back" then makes that
task the current one), so an older task's list never answers "open it" or "delete the second one".

The answer goes to the model as a line in the task packet (packet.Packet.resolved), and to the gate: a change whose
target only an older task showed asks on a card naming that task (terminal/seen.py, act.py)."""

from __future__ import annotations

import re

ORDINALS = {"first": 1, "1st": 1, "pehla": 1, "pehli": 1, "second": 2, "2nd": 2, "doosra": 2, "dusra": 2,
            "doosri": 2, "dusri": 2, "third": 3, "3rd": 3, "teesra": 3, "teesri": 3, "fourth": 4, "4th": 4,
            "fifth": 5, "5th": 5, "sixth": 6, "6th": 6, "seventh": 7, "7th": 7, "eighth": 8, "8th": 8, "ninth": 9,
            "9th": 9, "tenth": 10, "10th": 10, "last": -1, "aakhri": -1, "akhri": -1}
_WORDS = "|".join(sorted(ORDINALS, key=len, reverse=True))
_NOUN = r"(?:one|ones|file|item|row|pdf|picture|photo|image|document|folder|wala|wali)"
# "the second one", "the second", "second one", "number 3", "#3" (never "last week" or "first find ...")
_ORD = re.compile(rf"\bthe\s+({_WORDS})\b(?!\s+(?:week|month|year|day|time|night))(?:\s+{_NOUN})?"
                  rf"|\b({_WORDS})\s+{_NOUN}\b|\b(?:number|no\.|#)\s*(\d{{1,3}})\b", re.I)
_OTHER = re.compile(r"\b(?:the\s+)?other\s+(?:one|file)\b|\bdoosra\s+wala\b", re.I)
_IT = re.compile(r"\b(?:it|that|this one|that one|isko|ise|usko|uska|iska)\b", re.I)


def ordinal(text: str) -> tuple[int, str] | None:
    """(n, the words) for "the second one", "number 3", "the last one"; None when the words have none."""
    m = _ORD.search(text or "")
    if not m:
        return None
    if m.group(3):
        return int(m.group(3)), m.group(0).strip()
    return ORDINALS[(m.group(1) or m.group(2)).lower()], m.group(0).strip()


def nth(task, n: int) -> str:
    """Row n (1-based; -1 the last) of the newest list this task showed, or ""."""
    lists = getattr(task, "lists", None) or []
    if not lists:
        return ""
    rows = lists[-1]["paths"]
    if n == -1:
        return rows[-1] if rows else ""
    return rows[n - 1] if 1 <= n <= len(rows) else ""


# Bug 139: which one item the user's own words name or point at.
_IT_OBJECT = re.compile(r"\b(?:it|that|this one|that one)\b"
                        r"(?=\s*(?:$|[,.!?]|(?:too|also|as well|now|please|to|into)\b))|\b(?:isko|ise|usko)\b", re.I)
_EXCEPT = re.compile(r"\b(?:not|never|without|except|excluding|but|keep|leave|skip|spare|besides|unless|instead|"
                     r"other than|apart from|dont|nahi|nahin|mat|chhod\w*|bina|siva|sivay|siwa)\b|n['’]t\b", re.I)
_FILE_NAME = re.compile(r"[^\s*?\"'/\\]*[^\s*?\"'/\\.][^\s*?\"'/\\]*\.[a-z0-9]{1,5}\b", re.I)
_PLACE_BEFORE = re.compile(r"\b(?:to|into|in|inside|under|from|as|on)\s+(?:my\s+|the\s+)?[\"']?$", re.I)
_SEVERAL = re.compile(r"\s*(?:\d+|two|three|four|five|few|[a-z]{3,}s)\b", re.I)  # "the last images": not one row
_STEM_MIN = 3


def excepts(text: str) -> bool:
    """The words leave something out or forbid ("everything but the images", "don't trash todo.txt")."""
    return bool(_EXCEPT.search(text or ""))


def _says(name: str, text: str) -> re.Match | None:
    """`name` in the words, whole, as the thing meant and not as a place ("move it to Reports") or a new name."""
    if name.lower() not in text.lower():
        return None  # most files of a folder: no pattern made for each
    for m in re.finditer(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\w)", text, re.I):
        if not _PLACE_BEFORE.search(text[:m.start()]):
            return m
    return None


def _spoken_name(path: str, text: str) -> str:
    """How the words name this file: its whole name, or its name without the ending when that isn't a kind of file."""
    import os

    from .scope import file_kind
    from .terminal.seen import _GENERIC

    name = os.path.basename(path.rstrip("/\\"))
    if name and _says(name, text):
        return name
    stem = os.path.splitext(name)[0]
    if len(stem) < _STEM_MIN or stem.lower() in _GENERIC or not _says(stem, text):
        return ""
    return "" if file_kind(stem) else stem


def pointed(text: str, task) -> list[str]:
    """The rows "the second one", "the first and the third" or "delete it" mean in the newest list shown."""
    t = text or ""
    out = [nth(task, int(m.group(3)) if m.group(3) else ORDINALS[(m.group(1) or m.group(2)).lower()])
           for m in _ORD.finditer(t) if not _PLACE_BEFORE.search(t[:m.start()])
           and not re.match(r"s\b", t[m.end():], re.I)
           and (m.group(0).lower().split()[-1] not in ORDINALS or not _SEVERAL.match(t[m.end():]))]
    lists = getattr(task, "lists", None) or []
    if not out and _IT_OBJECT.search(text or "") and lists and len(lists[-1]["paths"]) == 1 \
            and not getattr(task, "files", ()) and not getattr(task, "automation", ""):
        out = [lists[-1]["paths"][0]]
    return [p for p in dict.fromkeys(out) if p]


NAMES_MAX = 2000


def named(text: str, task, folders) -> list[str]:
    """The files these words name, among those the task showed and those directly in its folders. A whole name wins
    over a name without its ending."""
    import itertools
    import os

    paths = [str(p) for p in task.shown()]
    for f in folders:
        try:
            with os.scandir(f) as rows:
                paths += [e.path for e in itertools.islice(rows, NAMES_MAX)]
        except OSError:
            continue
    found = [(p, _spoken_name(p, text or "")) for p in dict.fromkeys(paths) if os.path.lexists(p)]
    whole = [p for p, n in found if n and n.lower() == os.path.basename(p).lower()]
    return whole or [p for p, n in found if n]


def without_items(text: str, items) -> str:
    """The words without the files they name and the rows they point at: what is left may name a kind of file."""
    out = text or ""
    for p in items:
        n = _spoken_name(p, out)
        out = re.sub(re.escape(n), " ", out, flags=re.I) if n else out
    return _FILE_NAME.sub(" ", _ORD.sub(" ", out))


def lines(text: str, task, display) -> list[str]:
    """The packet's lines for what the words point at in `task` (display(path) -> how it is shown)."""
    if task is None:
        return []
    out = []
    o = ordinal(text)
    if o is not None:
        n, words = o
        row = nth(task, n)
        if row:
            where = "the last row" if n == -1 else f"row {n}"
            out.append(f'"{words}" = {where} of the newest list in this task: {display(row)}')
        elif getattr(task, "lists", None):
            out.append(f'"{words}": the newest list in this task has only {len(task.lists[-1]["paths"])} rows.')
    if _IT.search(text or "") and not getattr(task, "files", ()) and not getattr(task, "automation", ""):
        lists = getattr(task, "lists", None) or []
        if lists and len(lists[-1]["paths"]) == 1:
            out.append(f'IT (the one row this task just showed): {display(lists[-1]["paths"][0])}')
    return out


def older_owner(path: str, store, current) -> str:
    """The title of the older task that showed or touched `path`, when the current task never did ("")."""
    import os

    def key(p: str) -> str:
        return os.path.normcase(os.path.realpath(p))

    k = key(path)
    if current is not None and any(key(p) == k for p in current.shown()):
        return ""
    for t in reversed(list(getattr(store, "others", ()) or ())):
        if any(key(p) == k for p in t.shown()):
            return t.title or "an earlier task"
    return ""
