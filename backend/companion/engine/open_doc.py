"""The file open in front, read whole: "summarise the pdf", "explain this document", "what does this report say?".

Live, 18 Dec 2026: with a PDF open in Edge, "summarise the pdf" took 13 s (a picture, a hunt for the file, a second
picture) and could only ever see the page showing. The browser's address or the window's title says which file it is, so
code reads it from the disk, on this computer, and the planner answers from its words in one go.

Only a question about the document counts, and only the file in front is read: an address that is a file on this computer,
or a file name in the window's title that is found exactly once in the user's own folders. Anything else: "" (the picture
is used, as before). Mac and Windows alike: the address comes from platform.browser_page."""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

MAX_CHARS = 40000
KINDS = (".pdf", ".docx", ".txt", ".md")
FOLDERS = ("downloads", "documents", "desktop")

_ASKS = re.compile(r"\b(?:summar\w+|tl;?dr|explain|gist|overview|(?:key|main|important)\s+(?:points?|ideas?|takeaways?|things)"
                   r"|what(?:'?s|\s+is|\s+does|\s+are)|who|why|when|where|how|which|does|is\s+there|tell\s+me|read|batao|samjhao|"
                   r"matlab)\b", re.I)
_THING = re.compile(r"\b(?:pdf|document|doc|article|paper|report|essay|letter|contract|agreement|invoice|resume|cv|file|"
                    r"chapter|book|notes?)\b", re.I)
_MAKES = re.compile(r"\b(?:make|create|save|write|export|convert|turn|send|email|mail|print|rename|move|delete|find|open|"
                    r"merge|split|download|upload|type|add|put|edit|change|replace|fill|sign|highlight|select|copy|click|"
                    r"scroll|excel|spreadsheet|folder|latest|last|another)\b", re.I)
_NAME = re.compile(r"([^\\/:*?\"<>|]{1,150}?\.(?:pdf|docx|txt|md))\b", re.I)


def asks(goal: str) -> bool:
    """A question about the open document, and nothing to make or do with it."""
    g = goal or ""
    return bool(_THING.search(g) and _ASKS.search(g) and not _MAKES.search(g))


_QUESTION = re.compile(r"^(?:what|what's|whats|where|which|why|how|when|who|whose|does|do|did|is|are|was|were|will|would|"
                       r"should|shall|can\s+i|could\s+i|may\s+i|am\s+i|kya|kahan|kaise)\b|\?\s*$", re.I)
_ON_SCREEN = re.compile(r"\b(?:this|here|it|page|form|site|website|webpage|screen|button|link|field|box|tab|menu|option|"
                        r"setting|article|post|section|terms|policy|submit|click|press|tap|select|choose|tick|accept|agree|"
                        r"confirm|continue|next|send|cancel|delete|remove|sign\s+up|pay|buy|checkout|order)\b", re.I)


def about_screen(goal: str) -> bool:
    """A question about what is in front ("what will happen when I click submit?", "what does this page say about
    refunds?"): the window's whole text helps answer it, the part scrolled away too. Live, 19 Dec: a form said what
    Submit does above the fold; the answer said the screen didn't show it."""
    g = " ".join((goal or "").split())
    return bool(g) and len(g) <= 300 and bool(_QUESTION.search(g)) and bool(_ON_SCREEN.search(g))


def path_of(url: str) -> str:
    """The path of a file:// address on this computer (""for anything else, a file server included)."""
    s = (url or "").strip()
    if not s.lower().startswith("file:"):
        return ""
    u = urlsplit(s)
    if u.netloc and u.netloc.lower() != "localhost":
        return ""
    p = unquote(u.path)
    return p[1:] if re.match(r"^/[A-Za-z]:", p) else p


def by_title(title: str) -> str:
    """The one file of the title's name in the user's own folders."""
    m = _NAME.search(title or "")
    if not m:
        return ""
    from .. import folders

    name, hits = m.group(1).strip(), set()
    for key in FOLDERS:
        try:
            root = folders.known_folder(key)
        except Exception:
            root = None
        if root and os.path.isfile(os.path.join(str(root), name)):
            hits.add(os.path.realpath(os.path.join(str(root), name)))
    return hits.pop() if len(hits) == 1 else ""


LIVE_CHARS = 12000  # the window's own text (a page, a document not on disk): enough for a form, an article, terms


def read(window, task_id: str, live: bool = False) -> str:
    """The words of the file in front, or "". With live, a window that is no file on disk (a web page, an unsaved
    document) gives its own whole text, the parts not on the screen too (platform.document_text). Blocking: run in a
    thread."""
    text = _file_words(window, task_id)
    if text or not live or not isinstance(window, dict):
        return text
    from .. import platform

    try:
        got = platform.get().document_text(window, cap=LIVE_CHARS + 1) or ""
    except Exception:
        got = ""
    got = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", got).strip()
    if len(got) > LIVE_CHARS:
        got = got[:LIVE_CHARS] + "\n(THE PAGE GOES ON: this is only its first part; say so)"
    return got


def _file_words(window, task_id: str) -> str:
    if not isinstance(window, dict):
        return ""
    from .. import platform

    path = ""
    try:
        page = platform.get().browser_page(window)
        path = path_of(str((page or {}).get("url") or ""))
    except Exception:
        pass
    path = path or by_title(str(window.get("title") or ""))
    if not path or Path(path).suffix.lower() not in KINDS:
        return ""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", _words(path, task_id)).strip()
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n(THE FILE GOES ON: this is only its first part; say so)"


def _words(path: str, task_id: str) -> str:
    """Its text, behind the same guard as every file Oculiz reads (platform/files._guard)."""
    from ..platform import files as files_mod

    p = files_mod._guard(path, task_id, anywhere=True)
    kind = p.suffix.lower()
    if kind == ".pdf":
        from pypdf import PdfReader

        out, n = [], 0
        for page in PdfReader(str(p)).pages:
            out.append(page.extract_text() or "")
            n += len(out[-1])
            if n > MAX_CHARS:
                break
        return "\n".join(out)
    if kind == ".docx":
        from .. import officefiles

        return officefiles.office_text(p, MAX_CHARS + 1)
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read(MAX_CHARS + 1)


_WATCHES = re.compile(r"\b(?:wait|watch|monitor|keep\s+(?:an\s+eye|looking|watching|checking|telling)|notify|alert\s+me|"
                      r"let\s+me\s+know|(?:tell|warn|remind|ping)\s+me\s+(?:when|if|once|as)|whenever|until|as\s+soon\s+as|"
                      r"(?:every|each)\s+time|live\s+commentary)\b", re.I)


def watches(goal: str) -> bool:
    """The user wants the screen watched: having said something isn't the end."""
    return bool(_WATCHES.search(goal or ""))
