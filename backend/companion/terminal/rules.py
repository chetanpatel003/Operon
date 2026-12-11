"""Phase 8 (step f): the rules fast path. Clear requests are answered by code
with no model call: opening a known site, a search on a named site, an installed
app by its name, a folder by name, or a file found by its name (typos forgiven), plus "find the PDFs in
Downloads"; in English and Hinglish. Anything vague (a time, "the biggest",
an app to open it with, "all", contents) is the model's.

answer(text, home, win) returns None (not a rules request) or a Rules:
  lines  command lines the engine runs as round 1 (an open URL, a find)
  open   the paths that match: one opens, several show the picker, none
         offers to search Documents and Downloads
Pure reading: listing folders (never-touch skipped), no changes, no OS calls
beyond reading the disk.
"""

from __future__ import annotations

import difflib
import ntpath
import os
import posixpath
import re
from dataclasses import dataclass, field
from urllib.parse import quote_plus

from .. import folders, names, sites
from ..platform import apps
from ..platform import files as F
from ..platform import links
from . import words

_I = re.I
MAX_ENTRIES = 5000
MAX_DEPTH = 3


@dataclass
class Rules:
    rule: str                               # open_site, site_search, open_app, open_folder, open_match, find_kind
    lines: list[str] = field(default_factory=list)
    open: list[str] | None = None
    where: list[str] = field(default_factory=list)   # the folders searched (for the trace: count only)
    query: dict = field(default_factory=dict)        # for "Search Documents and Downloads too?" (name glob, kind)


_OPEN_VERB = (r"(?:open(?:\s+up)?|pull\s+up|bring\s+up|launch|view|load|show\s+me|khol(?:o|\s+do|\s+de|na)|"
              r"open\s+kar(?:o|\s+do|\s+de)|dikha(?:o|\s+do))")
_LEAD = words._LEAD
_OPEN_START = re.compile(_LEAD + _OPEN_VERB + r"\b\s*", _I)
_OPEN_END = re.compile(r"\s*\b" + _OPEN_VERB + r"\W*$", _I)
_FIND_HINGLISH = re.compile(r"\s*\b(?:dh(?:u|oo)n(?:d|dh)(?:o|\s+do|\s+de)|search\s+kar(?:o|\s+do)|"
                            r"find\s+kar(?:o|\s+do))\W*$", _I)
_FIND_START = re.compile(_LEAD + r"(?:find|show\s+me|list)\s+(?:all\s+)?(?:the\s+|my\s+)?", _I)

# Anything here makes it the model's: times, order, an app, contents, more than one, follow-ups.
_VAGUE = re.compile(
    r"\b(?:yesterday|today|tonight|tomorrow|morning|afternoon|evening|week|month|year|recent(?:ly)?|latest|last|"
    r"newest|oldest|biggest|largest|smallest|first|second|third|other|again|working\s+on|downloaded|"
    r"with\s+the|mentions?|about|containing|contains|all|every|both|two|three|\d+\s+\w+s\b|"
    r"in\s+(?:numbers|excel|word|preview|chrome|safari|firefox|edge|photoshop|keynote|pages|acrobat|vs\s*code)|"
    r"with\s+\w+|using\s+\w+|it|them|that\s+one|this|these|those|meeting|from\s+my\s+external)\b", _I)

_PLACES = {"desktop": "Desktop", "downloads": "Downloads", "download": "Downloads", "documents": "Documents",
           "docs": "Documents", "pictures": "Pictures", "photos folder": "Pictures", "movies": "Movies",
           "videos": "Movies", "music": "Music", "home": ""}
_PLACE_WORDS = ("desktop", "downloads", "download", "documents", "pictures", "movies", "music")
_KIND_WORDS = {
    "pdf": "pdf", "pdfs": "pdf",
    "spreadsheet": "sheet", "spreadsheets": "sheet", "sheet": "sheet", "sheets": "sheet",
    "excel": "sheet", "xlsx": "sheet",
    "presentation": "slides", "presentations": "slides", "deck": "slides", "slides": "slides",
    "document": "doc", "documents": "doc", "doc": "doc", "docs": "doc",
    "photo": "image", "photos": "image", "picture": "image", "pictures": "image", "image": "image",
    "images": "image", "pics": "image", "screenshot": "screenshot", "screenshots": "screenshot",
    "video": "video", "videos": "video", "folder": "folder", "folders": "folder",
    "installer": "installer", "installers": "installer", "zip": "archive", "zips": "archive",
}
_KIND_EXTS = {
    "pdf": {"pdf"}, "sheet": {"xlsx", "xls", "numbers", "csv", "ods"}, "slides": {"pptx", "ppt", "key", "odp"},
    "doc": {"doc", "docx", "pages", "txt", "rtf", "md", "odt", "pdf"},
}
_STOP = set("""a an the my mera meri mere me i please can could would you hey hi ok okay so now just quickly up
file files thing stuff on in at from of to for pe par mein me main ka ki ke wala wali wale and that called named
open kholo karo kar do de view launch load bring pull show dikhao find dhundo dhoondo search list""".split())


def _pm(home: str):
    return ntpath if ("\\" in home or (len(home) > 1 and home[1] == ":")) else posixpath


def _q(p: str) -> str:
    return "'" + p.replace("'", "'\\''") + "'"


def _ps(p: str) -> str:
    return "'" + p.replace("'", "''") + "'"


def _strip(text: str) -> tuple[str, str]:
    """(verb, the rest): open / find / "" with the verb words taken off."""
    t = (text or "").strip().rstrip("?.!")
    m = _OPEN_START.match(t)
    if m:
        return "open", t[m.end():]
    m = _OPEN_END.search(t)
    if m:
        return "open", t[:m.start()]
    m = _FIND_HINGLISH.search(t)
    if m:
        return "find", t[:m.start()]
    m = _FIND_START.match(t)
    if m:
        return "find", t[m.end():]
    return "", t


def _site(text: str, win: bool) -> Rules | None:
    hit = sites.open_command(text)
    if hit:
        if sites.wants_sign_in(text):  # F108: open the sign-in page; the user signs in, nothing is typed
            return Rules("open_site", [_open_url(hit[1], win) + f"\nnote({sites.SIGN_IN_LINE!r})\ndone"])
        return Rules("open_site", [_open_url(hit[1], win)])
    verb, rest = _strip(text)
    if verb != "open":
        return None
    r = rest.strip()
    m = re.match(r"^(?:the\s+)?(.+?)\s+(?:on|in)\s+youtube$", r, _I) or re.match(r"^youtube\s+(?:video\s+)?(?:of|for)\s+(.+)$", r, _I)
    if m:
        return Rules("site_search", [_open_url("https://www.youtube.com/results?search_query=" + quote_plus(m.group(1)), win)])
    m = (re.match(r"^(?:the\s+)?(.+?)\s+(?:wikipedia|wiki)(?:\s+(?:page|article))?$", r, _I)
         or re.match(r"^(?:the\s+)?(.+?)\s+(?:page|article)\s+on\s+wikipedia$", r, _I)
         or re.match(r"^(?:the\s+)?(.+?)\s+on\s+wikipedia$", r, _I)
         or re.match(r"^(?:the\s+)?wikipedia\s+(?:page|article)\s+(?:for|on|about)\s+(.+)$", r, _I))
    if m:
        q = re.sub(r"\s+(?:page|article)$", "", m.group(1), flags=_I)
        return Rules("site_search", [_open_url("https://en.wikipedia.org/wiki/Special:Search?search="
                                               + quote_plus(q) + "&go=Go", win)])
    m = re.match(r"^(?:the\s+)?(.+?)\s+on\s+google$", r, _I)
    if m:
        return Rules("site_search", [_open_url("https://www.google.com/search?q=" + quote_plus(m.group(1)), win)])
    return None


_APP_NAME = re.compile(r"^(?:the\s+|my\s+)?([A-Za-z0-9][\w .+&-]{1,30}?)(?:\s+(?:app|application))?"
                       r"(?:\s+(?:please|for\s+me|now))?$", _I)


# "reports file on desktop" is about a file: don't even list the installed apps for it.
_NOT_AN_APP = re.compile(r"\b(?:files?|folders?|on|in|from|of|with|and|then|desktop|downloads|documents|pictures)\b", _I)


def _app(text: str, win: bool) -> Rules | None:
    """"open notepad", "open the word app": an installed app, named exactly. No model call. A folder or a kind of
    file by that name ("open music", "open downloads") stays what it was."""
    verb, rest = _strip(text)
    if verb != "open":
        return None
    m = _APP_NAME.match(rest.strip())
    if not m or _VAGUE.search(rest) or _place(m.group(1)) or m.group(1).lower() in _KIND_WORDS \
            or _NOT_AN_APP.search(m.group(1)):
        return None
    have = apps._win_apps() if win else apps._mac_apps()
    key = next((k for k in apps.also(m.group(1)) if k in have), None)
    if key is None:
        return None
    name = apps.app_name(have[key])
    line = f"```powershell\nStart-Process {_ps(name)}\n```" if win else f"```bash\nopen -a {_q(name)}\n```"
    return Rules("open_app", [line])


def _open_url(url: str, win: bool) -> str:
    return f"```powershell\nStart-Process {_ps(url)}\n```" if win else f"```bash\nopen {_q(url)}\n```"


def _place(word: str) -> str | None:
    w = word.lower()
    if w in _PLACES:
        return w
    near = difflib.get_close_matches(w, _PLACE_WORDS, n=1, cutoff=0.8)  # "dekstop", "downlods"
    return near[0] if near else None


def _folder_of(rest: str, home: str) -> tuple[str, str]:
    """(the folder the words name, the words left). A path wins; then a named place, typos forgiven,
    with a subfolder after it ("Pictures/Goa")."""
    pm = _pm(home)
    m = re.search(r"(?:^|\s)((?:~[\\/]|/|[A-Za-z]:[\\/])[^\s\"']*)", rest)
    if m:
        p = m.group(1).rstrip(".,")
        p = pm.join(home, p[2:]) if p.startswith(("~/", "~\\")) else p
        return p, (rest[:m.start()] + " " + rest[m.end():])
    m = re.search(r"\b(onedrive)\s+(desktop|documents|pictures)\b", rest, _I)
    if m:
        known = folders.known_folder(m.group(2).title()) if pm is ntpath or os.name == "nt" else ""
        return known or pm.join(home, "OneDrive", m.group(2).title()), rest[:m.start()] + " " + rest[m.end():]
    for m in re.finditer(r"\b([A-Za-z]+)((?:[\\/][^\s\\/\"']+)*)", rest):
        place = _place(m.group(1))
        if place is None or (place == "home" and not m.group(2)):
            continue
        sub = [x for x in re.split(r"[\\/]", m.group(2) or "") if x]
        return pm.join(home, _PLACES[place], *sub), rest[:m.start()] + " " + rest[m.end():]
    return "", rest


def _terms(rest: str) -> tuple[list[str], str, str]:
    """(name terms, a kind, an exact file name) from the words left."""
    exact = ""
    m = re.search(r"([\w][\w .()\-]*\.[A-Za-z0-9]{2,5})\b", rest)
    if m and "." in m.group(1) and not re.search(r"\.(?:com|org|net|io)$", m.group(1), _I):
        exact = re.sub(r"^(?:the|my|open)\s+", "", m.group(1).strip(), flags=_I)
    kind = ""
    terms = []
    for w in re.findall(r"[\w']+", rest.lower()):
        if w in _KIND_WORDS and not exact:
            kind = kind or _KIND_WORDS[w]
            continue
        if w in _STOP or len(w) < 2 and not w.isdigit():
            continue
        terms.append(w)
    return terms, kind, exact


_stem, _tokens = names.stem, names.tokens  # step 10: shared with find's loose match (backend/companion/names.py)


def _matches(name: str, is_dir: bool, terms: list[str], kind: str, exact: str) -> bool:
    if exact:
        return name.lower() == exact.lower()
    if kind:
        if kind == "folder":
            if not is_dir:
                return False
        elif is_dir:
            return False
        else:
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            k = F.kind_of(name, False)
            if kind in _KIND_EXTS:
                if ext not in _KIND_EXTS[kind]:
                    return False
            elif k != kind and not (kind == "image" and k == "screenshot"):
                return False
    toks = _tokens(name)
    return all(names.term_matches(t, toks) for t in terms)  # "reprots" too


def _walk(root: str, depth: int = MAX_DEPTH):
    seen = 0
    stack = [(root, 0)]
    while stack:
        d, n = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            seen += 1
            if seen > MAX_ENTRIES:
                return
            if e.name.startswith(".") or folders.never(e.path):
                continue
            is_dir = e.is_dir(follow_symlinks=False)
            yield e.path, e.name, is_dir
            if is_dir and n + 1 < depth and not e.name.lower().endswith((".app", ".photoslibrary")) \
                    and e.name != "node_modules" and not links.is_junction(e.path):
                stack.append((e.path, n + 1))


def _search_roots(home: str) -> list[str]:
    roots = [str(folders.normalise(f)) for f in folders.saved()]  # "open my resume": the folders the user allowed
    return [r for r in roots if os.path.isdir(r) and not folders.never(r)]


# F102: "give me the disk analysis": free space plus the biggest folders in home (oculiz health disk), no model call.
_DISK = re.compile(
    r"\b(?:disk|drive|storage|space|ssd|hard\s*drive)\s+(?:analysis|analy[sz]e|usage|report|breakdown|summary|"
    r"overview|hogs?)\b|"
    r"\banaly[sz]e\s+(?:my\s+|the\s+)?(?:disk|drive|storage|ssd)\b|"
    r"\bwhat(?:'s|\s+is)\s+(?:taking|using|eating|filling)\s+(?:up\s+)?(?:all\s+)?(?:(?:my|the)\s+)?"
    r"(?:disk|space|storage|drive)\b|"
    r"\bwhere\s+(?:did|has|is)\s+(?:all\s+)?my\s+(?:disk\s+)?(?:space|storage)\s+(?:gone|go|going)\b|"
    r"\b(?:disk|storage|space)\s+(?:ka|ki)\s+(?:analysis|report|hisaab)\b", _I)
_DISK_NOT = re.compile(r"\b(?:ram|memory|cpu|battery|free\s+up|clean|clear|delete|remove|trash|empty|of\s+(?:my\s+)?"
                       r"(?:desktop|downloads?|documents|pictures|movies|music|videos)|in\s+(?:my\s+)?"
                       r"(?:desktop|downloads?|documents|pictures|movies|music|videos))\b", _I)


def disk_request(text: str) -> bool:
    t = text or ""
    return bool(_DISK.search(t)) and not _DISK_NOT.search(t) and not re.search(r"[~/\\]|[A-Za-z]:\\", t)


def answer(text: str, home: str, win: bool = False) -> Rules | None:
    t = (text or "").strip()
    from . import instant

    ask = instant.match(t)
    if ask is not None:
        built = instant.build(ask, win)
        if built is not None or ask.kind != "open_result":
            return built
    # "Open Skyscanner link" names a known site: the word "link" doesn't make it something on the screen.
    if not t or (words.screen_thing(t) and not sites.open_command(t)) or words._GUIDE.search(t):
        return None
    if disk_request(t):
        return Rules("disk_report", [f"```{'powershell' if win else 'bash'}\noculiz health disk\n```"], where=[home])
    site = _site(t, win)
    if site:
        return site
    app = _app(t, win)
    if app:
        return app
    verb, rest = _strip(t)
    if not verb or _VAGUE.search(rest) or re.search(r"https?://", rest):
        return None
    folder, rest = _folder_of(rest, home)
    terms, kind, exact = _terms(rest)
    if verb == "find":
        if not folder or not kind or terms or kind in ("folder",):
            return None  # "downloads mein pdfs dhundo": a kind in a folder; anything more is the model's
        exts = sorted(_KIND_EXTS.get(kind) or F.KINDS.get(kind, set()))
        if len(exts) != 1:
            return None  # one kind of file by extension (PDFs); the rest is the model's
        if win:
            line = f"Get-ChildItem {_ps(folder)} -Recurse -Filter *.{exts[0]}"
        else:
            line = f"find {_q(folder)} -iname '*.{exts[0]}'"
        return Rules("find_kind", [f"```{'powershell' if win else 'bash'}\n{line}\n```"], where=[folder])
    if folder and not terms and not exact and kind in ("", "folder"):
        if not os.path.isdir(folder):
            return None
        return Rules("open_folder", open=[folder], where=[folder])  # "open my Downloads folder", "open Pictures/Goa"
    if not terms and not exact:
        return None
    roots = [folder] if folder else _search_roots(home)
    if not roots or (folder and not os.path.isdir(folder)):
        return None
    hits = []
    for r in roots:
        for p, name, is_dir in _walk(r):
            if _matches(name, is_dir, terms, kind, exact):
                hits.append(p)
    if exact and not hits:
        # "Q3 report.xlsx" for "Q3 Reports.xlsx": the name's words, and its extension
        base, ext = exact.rsplit(".", 1)
        words_ = [w for w in re.findall(r"[a-z0-9]+", base.lower()) if w not in _STOP]
        for r in roots:
            for p, name, is_dir in _walk(r):
                if not is_dir and name.lower().endswith("." + ext.lower()) and _matches(name, False, words_, "", ""):
                    hits.append(p)
        if not hits:
            return None  # not here: the model looks further
    if not hits and not folder:
        return None  # nothing by that name in the allowed folders: maybe an app, or somewhere else (the model's)
    q = {"name": f"*{exact or terms[0]}*"}
    return Rules("open_match", open=hits[:200], where=roots, query=q)
