"""How a name the user (or the model) wrote matches a file's name, loosely: case, plurals, the extension
optional, word stems and near spellings ("reprots"). One place for it (step 10, F87): the rules fast path finds a
file by name with it (terminal/rules.py), and a find whose pattern matches nothing tries it once
(platform/files.search, loose=True): "*reports.pdf" also finds Report.pdf. Plain string logic, no files touched."""

from __future__ import annotations

import difflib
import re


def stem(w: str) -> str:
    w = w.lower()
    for suf in ("ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(name: str) -> list[str]:
    """A file name's words, stemmed, without its extension."""
    base = name.rsplit(".", 1)[0] if "." in name[1:] else name
    return [stem(t) for t in re.findall(r"[a-z0-9]+", base.lower())]


def term_matches(term: str, toks: list[str]) -> bool:
    """One word of a request against a name's words: the same word, inside the joined name (3+ letters), or a
    near spelling (4+ letters)."""
    s = stem(term)
    if s in toks or (len(s) >= 3 and s in "".join(toks)):
        return True
    return len(s) >= 4 and any(difflib.SequenceMatcher(None, s, x).ratio() >= 0.8 for x in toks)


def pattern_terms(pattern: str) -> tuple[list[str], str]:
    """A find's name pattern ("*reports.pdf", "Q3*", "*budget*.xlsx") as (words, extension or "")."""
    p = re.split(r"[\\/]", pattern or "")[-1]
    p = re.sub(r"\[[^\]]*\]", "", p)
    m = re.fullmatch(r"(.*?)\.([A-Za-z0-9]{1,5})", p.replace("*", "").replace("?", ""))
    base, ext = (m.group(1), m.group(2).lower()) if m else (p.replace("*", " ").replace("?", " "), "")
    return [t for t in re.findall(r"[a-z0-9]+", base.lower()) if t], ext


def loose_match(name: str, terms: list[str]) -> bool:
    """Every word of the pattern is in the name, loosely; the extension isn't required."""
    if not terms:
        return False
    toks = tokens(name)
    return all(term_matches(t, toks) for t in terms)
