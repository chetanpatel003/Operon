"""Scope at task start (phase 4, step b): what the user's own words allow.

The lead turns the goal, in the user's words, into ScopeRules: a kind of
action and what it may act on. "reply to Priya" → send "email to Priya";
"clean up my Downloads" → move and delete "files in ~/Downloads".

- Rules first, for obvious phrasings (RULES); otherwise one light-model call
  with a strict JSON shape (at most MAX_TOKENS, TIMEOUT_S). A timeout, an
  error or anything that isn't exactly that shape gives an empty scope.
- Built from the goal alone: never from entries, screen, page or file text.
  Every rule has source=user, and the scope is set once per task
  (TaskRecord.set_scope). The model can add to it only by asking the user
  (the gate's confirmation, TaskRecord.widen_scope with the Approval).
- Matching is strict (covers):
  - hosts by registrable domain: youtube.com covers www.youtube.com, never
    youtube.com.evil.net or y0utube.com;
  - recipients exactly: a name covers only that name or an address the user
    gave, never a lookalike;
  - paths normalised first (~, .., symlinks), then a whole-component prefix;
  - an "on" of "" means the task's own app (a walkthrough's guided app).

The light-model call is like the router's (router_fallback): it never sets
a model cooldown and never touches the turn's meter.
This module makes no OS calls beyond resolving paths.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import time
from dataclasses import replace
from urllib.parse import parse_qsl, unquote, unquote_plus, urlsplit

from ..same_name import fold
from .tasks import Scope, ScopeRule

# The kinds of action a scope can allow.
ACTIONS = ("open", "copy", "click", "type", "send", "move", "rename", "trash", "write", "delete", "pay", "submit",
           "handoff")
MAX_RULES = 6
ON_MAX = 120
MAX_TOKENS = 160
TIMEOUT_S = 6.0  # live, 19 Dec: Haiku took 2.03 s, the 2 s limit cut it off, the list came back empty and the
#                  task's first drag asked "drag?" for no reason. It starts with the task and runs beside the plan
#                  (about 4 s), so the gate rarely waits for it at all.

SYSTEM = (
    "You read one request a user made to a desktop assistant and list what it allows the assistant to do. "
    "Answer with JSON only, exactly this shape and nothing else:\n"
    '{"rules": [{"action": "<one of: ' + ", ".join(ACTIONS) + '>", "on": "<what it acts on>"}]}\n'
    "on: a site's domain (example.com), \"email to <name or address>\", \"files in <folder>\", "
    "or \"\" for the app the user is in. Only what the request itself says; what it forbids (\"don't submit\", "
    "\"never send\") is not allowed, so leave it out. "
    'If it allows no action, answer {"rules": []}.'
)

# Live, 18 Dec: "fill the pizza order ... Don't submit it." came back with "submit" in the task's scope, so every
# button on the form (a time picker included) counted as one that commits and asked first. A forbidden action is
# never allowed, whoever read the words.
_FORBIDS = re.compile(r"\b(?:don'?t|do\s+not|never|without|not\s+to|no\s+need\s+to|stop\s+before|but\s+not)\s+"
                      r"(?:\w+\s+){0,2}?(submit\w*|send\w*|post\w*|pay\w*|buy\w*|purchas\w*|order\w*|book\w*|"
                      r"place\w*|delet\w*|remov\w*|confirm\w*|check\s*out)", re.I)
_FORBID_ACTIONS = {"submit": ("submit",), "send": ("send",), "post": ("send", "submit"), "pay": ("pay",),
                   "buy": ("pay",), "purchas": ("pay",), "order": ("pay", "submit"), "book": ("pay", "submit"),
                   "place": ("pay", "submit"), "delet": ("delete", "trash"), "remov": ("delete", "trash"),
                   "confirm": ("submit", "pay"), "check": ("pay",)}


def forbidden(goal: str) -> set[str]:
    """The scope actions the user's words rule out ("don't submit it", "stop before paying")."""
    out: set[str] = set()
    for m in _FORBIDS.finditer(goal or ""):
        w = m.group(1).lower()
        for stem, acts in _FORBID_ACTIONS.items():
            if w.startswith(stem):
                out.update(acts)
    return out


def _allowed(goal: str, rules):
    if rules is None:
        return None
    no = forbidden(goal)
    return tuple(r for r in rules if r.action not in no) if no else tuple(rules)

# Fake brain (OCULIZ_FAKE_BRAIN=1): the light model's reply for a goal, set by
# a test or the smoke harness. Unknown goals answer {"rules": []}.
FAKE_REPLIES: dict[str, str] = {}

# -- rules for obvious phrasings ----------------------------------------------------------
_NAME = r"([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*)?|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)"
_EMAIL_TO = re.compile(r"\b(?:reply to|respond to|write back to|answer|e-?mail|send (?:an? )?(?:e-?mail|message|note)"
                       r"(?: to)?|message|send (?:it|this|that) to|forward (?:it|this|that) to)\s+" + _NAME)
# "Email the summary to sam@example.com" (a job's task, F40): an explicit address only.
_SEND_THING_TO = re.compile(r"\b(?:e-?mail|send|forward|mail)\b[^.?!\n]{0,80}?\bto\s+([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", re.I)
# "Send that screenshot to Chetan on WhatsApp", "share the file with Priya": a send to a person, by code (live, 20 Dec:
# only "send it to Chetan" was read by rule, the rest waited on the light model, and its timeout left no send rule, so
# each step of the send asked)
_SEND_TO_PERSON = re.compile(r"\b(?:send|share|forward|message|whats?app)\b[^.?!\n]{0,80}?\b(?:to|with)\s+"
                             r"(?!(?:the|my|a|an|me|you|him|her|them|us|it|this|that|whatsapp|telegram|slack|teams|"
                             r"email|mail|downloads?|desktop|documents|folder)\b)([\w][\w.'-]*(?:\s+(?!(?:on|in|at|via|using|through|and|"
                             r"please|now|from|with|by|as|too|also|then)\b)[A-Za-z][\w.'-]*)?)",
                             re.I)
_FOLDER = re.compile(r"\b(?:clean(?:\s*up)?|tidy(?:\s*up)?|organi[sz]e|sort(?: out)?|empty|clear(?: out)?)\s+"
                     r"(?:up\s+)?(?:my\s+|the\s+)?(downloads|desktop|documents|trash)(?:\s+folder)?\b", re.I)
_PATH = re.compile(r"\b(?:delete|remove|move|clean(?:\s*up)?)\b.*?\b(?:in|from)\s+((?:~|/)[^\s,;]*)", re.I)
_DOMAIN = r"((?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?)"
_OPEN = re.compile(r"\b(?:open|go to|visit|navigate to|load)\s+" + _DOMAIN, re.I)
_OPEN_VERB = re.compile(r"\b(?:open(?:ing)?|go(?:ing)? to|visit(?:ing)?|navigat(?:e|ing) to)\b", re.I)
_PAY = re.compile(r"\b(?:pay|buy|order|purchase)\b.*?\b(?:on|from|at)\s+" + _DOMAIN, re.I)
_COPY = re.compile(r"\bcopy\b", re.I)
_BACKGROUND = re.compile(r"\b(?:in the background|background (?:job|task)|research|dig into|look into|"
                         r"find out (?:about|more)|write (?:me )?a report)\b", re.I)
_WALK = re.compile(r"\b(?:walk me through|guide me|show me how|how (?:do|can|should) i|help me)\b", re.I)
_FOLDERS = {"downloads": "~/Downloads", "desktop": "~/Desktop", "documents": "~/Documents", "trash": "~/.Trash"}


def send_to_person(goal: str) -> tuple[ScopeRule, ...]:
    """The fallback when the light model gives nothing (a timeout, an error, junk): "send/share ... to/with <name>" is a
    send to that person, read by code. The model's reading, when there is one, is kept instead (it names the way:
    email, message)."""
    g = goal or ""
    if re.search(r"\b(?:don'?t|do not|never|without)\s+(?:\w+\s+){0,2}send", g, re.I):
        return ()
    m = _SEND_TO_PERSON.search(g)
    return (ScopeRule("send", f"message to {m.group(1).strip().rstrip('.')}"),) if m else ()


def from_rules(goal: str) -> tuple[ScopeRule, ...] | None:
    """The scope for an obvious phrasing, or None when no rule applies."""
    g = (goal or "").strip()
    if not g:
        return ()
    settings = _settings_said(g)
    if settings is not None:
        return settings
    out: list[ScopeRule] = []
    m = _EMAIL_TO.search(g)
    if m:
        out.append(ScopeRule("send", f"email to {m.group(1).strip()}"))
    for a in _SEND_THING_TO.findall(g):
        rule = ScopeRule("send", f"email to {a.strip().rstrip('.')}")
        if rule not in out:
            out.append(rule)

    m = _FOLDER.search(g)
    if m:
        where = f"files in {_FOLDERS[m.group(1).lower()]}"
        out += [ScopeRule("move", where), ScopeRule("delete", where)]
    m = _PATH.search(g)
    if m and not _FOLDER.search(g):
        where = f"files in {m.group(1).rstrip('.')}"
        out += [ScopeRule("move", where), ScopeRule("delete", where)]
    m = _PAY.search(g)
    if m:
        out.append(ScopeRule("pay", domain_of(m.group(1))))
    m = _OPEN.search(g)
    if m and not _PAY.search(g):
        out.append(ScopeRule("open", domain_of(m.group(1))))
    elif _OPEN_VERB.search(g):
        # "walk me through opening the YouTube website": a site Oculiz knows by name.
        from . import sites

        low = g.lower()
        for key in (*sites.SITES, *sites.ALIASES):
            if re.search(rf"\b{re.escape(key)}\b", low):
                url = sites.SITES[sites.ALIASES.get(key, key)][1]
                rule = ScopeRule("open", domain_of(url))
                if rule not in out:
                    out.append(rule)
    if _COPY.search(g):
        out.append(ScopeRule("copy", ""))
    if _WALK.search(g):
        out += [ScopeRule("click", ""), ScopeRule("type", "")]
    if _BACKGROUND.search(g):
        out.append(ScopeRule("handoff", ""))
    return tuple(out) if out else None


# -- phase 7: a Files task's scope, from the user's words --------------------------------------
_F_TIDY = re.compile(r"\b(?:tidy|organi[sz]e|clean\s+up|declutter|sort|clear\s+out)\b", re.I)
_F_RENAME = re.compile(r"\brename\b|\b(?:add|put|append|prefix)\b.{0,40}?\b(?:to|in|before|after)\s+"
                       r"(?:the\s+|their\s+)?(?:file\s*)?names?\b", re.I)
_F_MAKE = re.compile(r"\b(?:make|create|add)\b.{0,25}?\b(?:new\s+)?folders?\b", re.I)  # phase 7.2: make_folder alone
# "file" moves things only as a verb ("file these invoices under Taxes", "file it away"); "find the file called X" and
# "the file named X" are the noun (live, 21 Dec: they asked "Which folder?" instead of searching).
_F_MOVE = re.compile(r"\b(?:move|put)\b|\bfile\s+(?:it|them|these|those|this|that|away|everything|all)\b|"
                     r"\bfile\s+(?:my|the|these|those|all)\b[^.?!]{0,40}?\b(?:in|into|under|away|by)\b", re.I)
_F_COPY = re.compile(r"\b(?:copy|duplicate|back\s*up)\b", re.I)
_F_TRASH = re.compile(r"\b(?:trash|delete|remove|get\s+rid\s+of|throw\s+away|bin)\b", re.I)
_F_WRITE = re.compile(r"\b(?:write|save\s+(?:a|the)\s+(?:list|note|summary)|make\s+a\s+(?:list|note|text\s+file))\b",
                      re.I)
_F_EMPTY = re.compile(r"\bempty\s+(?:the\s+|oculiz'?s\s+)?(?:trash|bin)\b", re.I)


# F68: the kind of file a request names. Each: (kind, the words, what kind_of() may say).
_F_KINDS = (
    ("installer", r"installers?|dmgs?|setup\s+files?|\.(?:dmg|pkg|exe|msi)\b", ("installer",)),
    ("PDF", r"pdfs?|\.pdf\b", ("pdf",)),
    ("screenshot", r"screen\s*shots?", ("screenshot",)),
    ("photo", r"photos?|pictures?|images?|pics?|\.(?:jpe?g|png|heic)\b", ("image", "screenshot")),
    ("invoice", r"invoices?", ()),          # by name: "invoice" in it
    ("receipt", r"receipts?", ()),
    ("archive", r"zips?|archives?", ("archive",)),
    ("video", r"videos?|movies?", ("video",)),
)
_F_OLDER = re.compile(r"\bolder\s+than\s+(\d+)\s+(day|week|month|year)s?\b", re.I)
_F_PATTERN = re.compile(r"(?<![\w/~])([\w.-]*[*?][\w.*?-]*)(?![\w/])")
_PER = {"day": 1, "week": 7, "month": 30, "year": 365}


def file_kind(goal: str) -> str:
    """The kind of file a Files request names, as "kind: installer,PDF; older: 30; name: IMG_*"
    ("" when it names none: "tidy this folder"). Folder names and paths in the words don't count."""
    from . import intent

    g = intent._NAMED.sub(" ", intent._strip_paths(goal or "", " "))
    kinds = [k for k, words, _ in _F_KINDS if re.search(r"(?<![\w])(?:" + words + r")(?![\w])", g, re.I)]
    if "photo" in kinds and "screenshot" in kinds:
        kinds.remove("photo")  # "screenshots" also says images; the narrower one
    parts = [f"kind: {','.join(kinds)}"] if kinds else []
    m = _F_OLDER.search(g)
    if m:
        parts.append(f"older: {int(m.group(1)) * _PER[m.group(2).lower()]}")
    pats = [p for p in _F_PATTERN.findall(g) if p.strip("*?")]
    if pats:
        parts.append("name: " + ",".join(pats[:3]))
    return "; ".join(parts)


# Bug 144: "everything except the images" was read as "only the images". The words settle a kind only when code can read
# all of them: what it knows is taken out (the change, kinds, dates, places, small plain words), and anything left, in
# any language ("except", "but keep", "chhodkar", "that isn't"), means they don't. A word missing here costs a limit, or
# a question; it never turns a request around.
_PLAIN_VERB = re.compile(r"\b(?:delet(?:e|ing)|remov(?:e|ing)|trash|bin|erase|get\s+rid\s+of|throw\s+away|"
                         r"hata(?:o|\s+do)|tidy(?:\s+up)?|organi[sz]e|clean(?:\s+(?:up|out))?|declutter|"
                         r"sort(?:\s+out)?|clear(?:\s+out)?|rename|move|put|copy|duplicate|back\s*up|zip|compress|"
                         r"kar(?:o|\s+do|\s+de|na)?|do|de)\b", re.I)
_PLAIN = re.compile(r"\b(?:the|my|all|these|those|this|that|a|an|some|of|in|on|from|to|into|inside|at|by|and|or|please|"
                    r"can|could|will|would|you|now|also|too|just|then|hey|ok(?:ay)?|oculiz|it|them|here|there|up|me|"
                    r"for|files?|folders?|documents?|ones?|old|new|big|large|recent|"
                    r"date|type|kind|name|size|day|week|month|year|last|today|yesterday|"
                    r"se|ko|mein|ki|ke|ka|mere|meri|wal[aei]|sab|saare|sabhi|"
                    r"desktop|downloads?|pictures|music|videos|movies|everything)\b(?!['’])", re.I)
_KIND_WORD = re.compile(r"(?<!\w)(?:" + "|".join(w for _, w, _ in _F_KINDS) + r")(?!\w)", re.I)
_ONLY_KIND = re.compile(r"\b(?:only|sirf)\s+(?:the\s+|my\s+)?(?=" + _KIND_WORD.pattern + ")", re.I)
_ALL_FILES = re.compile(r"\beverything\b|\b(?:all|every|sab|saare|sabhi)\s+(?:the\s+|my\s+)?files?\b", re.I)
_TO_TRASH = re.compile(r"\b(?:to|in|into)\s+(?:the\s+|my\s+|oculiz'?s\s+)?(?:trash|bin)\b", re.I)


def plain(words: str, folders=()) -> bool:
    """Code can read every word of this request, so a kind it names is "only these" (bug 144). Not when it also says
    "everything", or does two things to two kinds ("trash the images and move the pdfs")."""
    from . import intent

    t = intent._NAMED.sub(" ", intent._strip_paths(words or "", " "))
    for f in folders:  # the folder it is about, by its name ("in my Taxes folder")
        name = os.path.basename(str(f).rstrip("/\\"))
        t = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", " ", t, flags=re.I) if name else t
    kinds = [k for k, w, _ in _F_KINDS if re.search(r"(?<!\w)(?:" + w + r")(?!\w)", t, re.I)]
    does = _TO_TRASH.sub(" ", t)
    if re.search(r"!(?=\S)", t):
        return False  # "!pdf"
    if kinds and (_ALL_FILES.search(t) or len(kinds) > 1 and _F_TRASH.search(does)
                  and any(rx.search(does) for rx in (_F_MOVE, _F_COPY, _F_RENAME))):
        return False
    t = re.sub(r"(?<![\w.])[\w-]+(?:\.[\w-]+)*\.[a-z0-9]{1,5}\b", " ", t, flags=re.I)  # a file's own name
    for rx in (_ONLY_KIND, _F_OLDER, _F_PATTERN, _KIND_WORD, _PLAIN_VERB, _PLAIN):
        t = rx.sub(" ", t)
    return not re.sub(r"[\s\d,.;:?\"'“”‘’()&]|!(?=\s|$)", "", t)


def settled_kind(goal: str, folder: str = "") -> str:
    """The kind of file a request limits its changes to (file_kind), when its words settle one."""
    return file_kind(goal) if plain(goal, (folder,)) else ""


def _kind_spec(on: str) -> dict:
    m = re.search(r"\|\s*(.+)$", on or "")
    out: dict = {}
    for part in (m.group(1).split(";") if m else []):
        k, _, v = part.partition(":")
        out[k.strip()] = v.strip()
    return out


def names_kind(on: str) -> bool:
    """Does the rule name a kind of file ("... | kind: PDF")?"""
    return bool(_kind_spec(on))


def kind_label(on: str) -> str:
    """The kind in words, for "not a PDF": "an installer or PDF", "older than 30 days"."""
    spec = _kind_spec(on)
    bits = []
    if spec.get("kind"):
        ks = spec["kind"].split(",")
        bits.append(("an " if ks[0][0].lower() in "aeiou" else "a ") + " or ".join(ks))
    if spec.get("name"):
        bits.append("named " + " or ".join(spec["name"].split(",")))
    if spec.get("older"):
        bits.append(f"older than {spec['older']} days")
    return ", ".join(bits)


def fits_kind(on: str, path: str) -> bool:
    """Does the file at `path` fit the rule's kind of file? (No kind recorded: yes.)"""
    import fnmatch

    from .platform import files as files_mod

    spec = _kind_spec(on)
    if not spec:
        return True
    name = os.path.basename(path.rstrip("/\\"))
    low, is_dir = name.lower(), os.path.isdir(path) and not os.path.islink(path)
    if spec.get("kind"):
        k = files_mod.kind_of(name, is_dir)
        ok = False
        for kind, _w, says in _F_KINDS:
            if kind in spec["kind"].split(","):
                ok = ok or (k in says if says else (kind.lower() in low and not is_dir))
        if not ok:
            return False
    if spec.get("name") and not any(fnmatch.fnmatch(low, p.lower()) for p in spec["name"].split(",")):
        return False
    if spec.get("older"):
        age = files_mod.age_days(path)
        if age is None or age <= float(spec["older"]):
            return False
    return True


def off_kind(scope: Scope, action: str, path: str) -> str:
    """F68: the kind this file doesn't fit ("a PDF"), when the task's rule for `action`
    in the file's folder names a kind of file and the file isn't one; "" otherwise.

    Bug 139: a limit is lifted for exactly what the user's own words settled (ScopeRule.lifts: a kind, or one item):
    kinds they named add up, and a limit from any other words gives way to what they said after it."""
    file = normalise_path(path)
    said = [r for r in scope.rules if r.action == action and "|" in r.on and folder_of(r.on)
            and within(path, folder_of(r.on))]
    own = [r for r in said if (_opens(r, file) if r.on.endswith(OPEN) else r.lifts and r.allows
                               and fits_kind(r.on, file))]
    for r in said:
        if r.on.endswith((ITEM, OPEN)) or fits_kind(r.on, file):
            continue
        if not any((r.lifts and o.allows) or o.at > r.at for o in own):
            return kind_label(r.on)
    return ""


ITEM = " | item"  # "files in /d/todo.txt | item": exactly this file or folder, named or pointed at by the user


OPEN = " | open"  # bug 145: the user's own request that isn't plain; it allows nothing by itself


def _opens(r: ScopeRule, file: str) -> bool:
    return not any(within(file, folder_of(h)) and fits_kind(h, file) for h in r.held)


def opened(rules, words: str, items) -> tuple[ScopeRule, ...]:
    """Bug 145: "trash everything except todo.txt" after "trash the pdfs" is a request of its own, so the older limit
    doesn't rule it. Only for a change that says which files (a file, a kind, "everything"), in words that aren't plain:
    "clean up the rest" says none. What it names may be what to keep, so an older limit still holds that."""
    from . import refs

    rest, folders = refs.without_items(words, items), {folder_of(r.on) for r in rules} - {""}
    kind = file_kind(rest)
    if plain(rest, folders) or not (kind or items or _ALL_FILES.search(rest)):
        return ()
    named = tuple(f"files in {p}{ITEM}" for p in items if "|" not in p)
    return tuple(ScopeRule(r.action, f"files in {folder_of(r.on)}{OPEN}", allows=False,
                           held=(*named, *([f"files in {folder_of(r.on)} | {kind}"] if kind else [])))
                 for r in rules if folder_of(r.on))


def settled(rules, words: str, items) -> tuple[ScopeRule, ...]:
    """Bug 139: a request's rules, with what the user's own `words` (as typed or heard clearly) settle marked: the kind
    of file they name, and each of `items` (refs.items: paths) for the same actions. A kind only a file's own name says
    ("report.pdf") settles that file, not every PDF; words that aren't plain (an exception, a "don't") settle none."""
    from . import refs

    rest = refs.without_items(words, items)
    if not plain(rest, {folder_of(r.on) for r in rules}):
        return tuple(rules)
    kind = file_kind(rest)
    out = [replace(r, lifts=True) if kind and r.on.endswith(f" | {kind}") else r for r in rules]
    acts = dict.fromkeys(r.action for r in rules if folder_of(r.on))
    if kind:
        out += [ScopeRule(r.action, f"files in {folder_of(r.on)} | {kind}", lifts=True) for r in rules
                if names_kind(r.on) and not r.on.endswith(f" | {kind}")]
    return (*out, *(ScopeRule(a, f"files in {p}{ITEM}", lifts=True) for p in items if "|" not in p for a in acts))


def files_rules(goal: str, folder: str) -> tuple[ScopeRule, ...]:
    """What a Files request allows, in its folder: tidy = move, make (a
    folder), rename and trash; otherwise only the kinds of action its words
    name ("make a Projects folder": make; "add the date to their names": rename). "Find" and
    "what's in" allow no change (every change asks). Only "empty the trash"
    allows delete (and empty_trash still always asks)."""
    from .terminal import rules9

    if rules9.about_automation(goal):
        return ()  # phase 9: "delete the friday automation" is not permission to delete files
    g = goal or ""
    if not folder:
        return ()
    acts: list[str] = []
    if _F_TIDY.search(g):
        acts += ["move", "make", "rename", "trash"]
    if _F_RENAME.search(g):
        acts.append("rename")
    if _F_MOVE.search(g):
        acts += ["move", "make"]  # moving into a new folder makes it (as before phase 7.2, when make was a move)
    if _F_MAKE.search(g):
        acts.append("make")
    if _F_COPY.search(g):
        acts.append("copy")
    if _F_EMPTY.search(g):
        acts.append("delete")
    elif _F_TRASH.search(g):
        acts.append("trash")
    if _F_WRITE.search(g):
        acts.append("write")
    on = f"files in {folder}"
    kind = settled_kind(g, folder)
    # F68: the kind of file it names goes with every change except making a folder.
    return tuple(ScopeRule(a, on + (f" | {kind}" if kind and a != "make" else "")) for a in dict.fromkeys(acts))


_TERMINAL_ACTIONS = {"edit": ("make",), "make": ("make",), "zip": ("make",), "unzip": ("make",),
                     "convert": ("make",), "pdf": ("make",), "rename": ("rename",), "move": ("move", "make"),
                     "copy": ("copy",), "trash": ("trash",)}


def terminal_rules(goal: str, folder: str, have: tuple[ScopeRule, ...] = ()) -> tuple[ScopeRule, ...]:
    """Phase 8: the kinds of change a Files request's words name (terminal/words.change_kinds) that the phase-7
    rules above don't already cover: in the folder the words name, else in each folder the user approved. Every
    gate row still applies (out of the folder, traced to a file's text, not the kind the words named: asks)."""
    from .terminal import rules9

    if rules9.about_automation(goal):
        return ()  # phase 9: "delete the friday automation" is not permission to delete files
    from . import folders
    from .terminal import words

    acts = [a for k in sorted(words.change_kinds(goal)) for a in _TERMINAL_ACTIONS.get(k, ())]
    acts = [a for a in dict.fromkeys(acts) if not any(r.action == a for r in have)]
    if not acts:
        return ()
    where = [folder] if folder else [str(folders.normalise(f)) for f in folders.saved()]
    kind = settled_kind(goal or "", folder)
    return tuple(ScopeRule(a, f"files in {w}" + (f" | {kind}" if kind and a != "make" else ""))
                 for w in where if w for a in acts)


def within_task(rules, folders) -> tuple[ScopeRule, ...]:
    """Task-context widening: the rules whose folder is one of `folders` (or inside one); a rule with no folder
    (a setting, an app, a site) names its own target in the user's words and stays."""
    out = []
    for r in rules:
        f = folder_of(r.on)
        if not f or any(within(f, x) for x in folders):
            out.append(r)
    return tuple(out)


def _settings_said(goal: str) -> tuple[ScopeRule, ...] | None:
    """A request that is wholly settings changes this computer's own grammar understands ("turn wifi back on",
    "brightness 60 and dark mode on"): what it allows is those settings, known at once. Live, 19 Dec: every such
    request waited 2-3 s for the model's reading of its words, and with Wi-Fi off "turn on wifi" needed the network
    it was asked to bring back."""
    from .engine import direct

    try:
        calls = direct.match(goal)
    except Exception:
        return None
    if not calls or any(c.kind != "set" for c in calls):
        return None
    return tuple(dict.fromkeys(ScopeRule("setting", c.what) for c in calls))


def settings_rules(goal: str) -> tuple[ScopeRule, ...]:
    """Phase 7.2 (f): the settings recipes a request names ("turn on dark mode": setting dark_mode)."""
    from . import intent

    return tuple(ScopeRule("setting", n) for n in intent.settings_named(goal))


# -- the light-model call -----------------------------------------------------------------
def parse(text: str) -> tuple[ScopeRule, ...] | None:
    """The rules in the model's answer, or None when it isn't exactly the
    strict shape (junk gives an empty scope, never a partial one)."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        d = json.loads(t)
    except Exception:
        return None
    if not isinstance(d, dict) or set(d) != {"rules"} or not isinstance(d["rules"], list):
        return None
    if len(d["rules"]) > MAX_RULES:
        return None
    out = []
    for r in d["rules"]:
        if not isinstance(r, dict) or set(r) != {"action", "on"}:
            return None
        a, on = r["action"], r["on"]
        if a not in ACTIONS or not isinstance(on, str) or len(on) > ON_MAX or "\n" in on:
            return None
        out.append(ScopeRule(a, on.strip()))
    return tuple(out)


async def _ask(goal: str) -> tuple[ScopeRule, ...] | None:
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return parse(FAKE_REPLIES.get(goal, '{"rules": []}'))
    from ..clients import get_client
    from . import router_fallback

    picked = await router_fallback._light_model()
    if picked is None:
        return None
    tool, model = picked
    client = get_client(tool)
    extra = {"max_tokens": MAX_TOKENS} if "max_tokens" in inspect.signature(client.complete).parameters else {}
    out = ""
    agen = client.complete(model=model, messages=[{"role": "user", "content": f"Request: {goal.strip()[:400]}"}],
                           system=SYSTEM, **extra).__aiter__()
    try:
        async for chunk in agen:
            out += chunk
            if len(out) >= MAX_TOKENS * 4:
                break
    finally:
        try:
            await agen.aclose()
        except Exception:
            pass
    return parse(out)


async def build(goal: str) -> tuple[Scope, dict]:
    """The scope for a goal and how it was built ({"outcome": rules, model,
    timeout, junk, error or no_model, "latency_ms"}). Never raises, never
    takes longer than TIMEOUT_S."""
    t0 = time.perf_counter()
    rules = _allowed(goal, from_rules(goal))
    outcome = "rules"
    if rules is None:
        try:
            rules = _allowed(goal, await asyncio.wait_for(_ask(goal), timeout=TIMEOUT_S))
            outcome = "model" if rules is not None else "junk"
        except asyncio.TimeoutError:
            rules, outcome = None, "timeout"
        except Exception:
            rules, outcome = None, "error"
    if rules is None:
        rules = _allowed(goal, send_to_person(goal)) or None  # the model said nothing: a plain send is still read
    info = {"outcome": outcome, "latency_ms": round((time.perf_counter() - t0) * 1000)}
    return Scope(tuple(rules or ()), set_at=time.time()), info


# -- at task start ---------------------------------------------------------------------------
_pending: dict[str, asyncio.Task] = {}


def begin(rec) -> None:
    """Start building `rec`'s scope from its goal (once per task). Obvious
    phrasings are set at once; otherwise the model call runs in the
    background and the gate waits for it (ready) only when it needs it."""
    if rec is None or rec.scope.set_at or rec.id in _pending:
        return
    rules = _allowed(rec.goal, from_rules(rec.goal))
    if rules is not None:
        rec.set_scope(Scope(rules, set_at=time.time()))
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # no loop: ready() builds it when asked

    async def run():
        s, info = await build(rec.goal)
        if not rec.scope.set_at:
            rec.set_scope(s)
        rec.scope_info = info

    _pending[rec.id] = loop.create_task(run())


def widen_later(rec, words: str, keep=None) -> None:
    """A later turn of a task: what its words allow (the model's reading, as at a task's start) is added to the
    task's scope in the background (only the user's own words reach here; session.py checks). ready() waits for it,
    after anything already pending."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    before = _pending.pop(rec.id, None)

    async def run():
        if before is not None:
            try:
                await before
            except Exception:
                pass
        s, _info = await build(words)
        rules = tuple(s.rules)
        if keep is not None:
            rules = tuple(keep(rules))
        if rules:
            rec.add_user_rules(rules)

    _pending[rec.id] = loop.create_task(run())


async def ready(rec) -> Scope:
    """`rec`'s scope, waiting for its build if it is still running (at most
    TIMEOUT_S, since build never takes longer)."""
    if rec is None:
        return Scope()
    task = _pending.pop(rec.id, None)
    if task is not None:
        try:
            await task
        except Exception:
            pass
    if not rec.scope.set_at:
        s, info = await build(rec.goal)
        rec.set_scope(s)
        rec.scope_info = info
    return rec.scope


def _reset_for_tests() -> None:
    for t in _pending.values():
        t.cancel()
    _pending.clear()


# -- matching ------------------------------------------------------------------------------
# Public suffixes with two labels (enough for a desktop assistant's sites;
# a fuller list would come from the Public Suffix List).
_TWO_LABEL = {"co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "org.au", "co.nz", "co.jp", "co.in",
              "co.kr", "com.br", "com.mx", "com.cn", "com.tw", "com.sg", "co.za", "com.tr", "github.io"}


def domain_of(url_or_host: str) -> str:
    """The registrable domain: "https://www.youtube.com/x" → youtube.com,
    "news.bbc.co.uk" → bbc.co.uk. "" for something that isn't a host."""
    s = (url_or_host or "").strip().lower()
    if not s:
        return ""
    host = urlsplit(s if "://" in s else "//" + s).hostname or ""
    host = host.rstrip(".")
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host):
        return ""
    labels = host.split(".")
    n = 3 if ".".join(labels[-2:]) in _TWO_LABEL and len(labels) >= 3 else 2
    return ".".join(labels[-n:])


def recipient_of(on: str) -> str:
    """"email to Priya" → "priya"; "" when `on` names no recipient."""
    m = re.match(r"^\s*(?:e-?mail|message)\s+to\s+(.+?)\s*$", on or "", re.I)
    return m.group(1).lower() if m else ""


def folder_of(on: str) -> str:
    """"files in ~/Downloads" → its normalised absolute path; "" otherwise."""
    m = re.match(r"^\s*files\s+in\s+(.+?)\s*(?:\|.*)?$", on or "", re.I)
    return normalise_path(m.group(1)) if m else ""


def normalise_path(p: str) -> str:
    """~ expanded, .. resolved, symlinks followed."""
    return os.path.realpath(os.path.expanduser((p or "").strip()))


def within(path: str, folder: str) -> bool:
    r"""The path is in the folder. Live, 18 Dec: "save it in my Documents" allowed OneDrive\Documents and Files
    wrote to ~\Documents: a known folder in the home folder and in OneDrive is one folder (folders.twins)."""
    if not path or not folder:
        return False
    p = normalise_path(path)
    try:
        from .folders import twins

        candidates = twins(folder)
    except Exception:
        candidates = [folder]
    for one in candidates:
        f = normalise_path(one)
        try:
            if os.path.commonpath([p, f]) == f:
                return True
        except ValueError:
            continue
    return False


APPROVED = "approved"  # F236 (UIX-Z): one action on one control or app, from the user's yes on the executor's card


def approved_on(kind: str, label: str) -> str:
    """The `on` of an approved rule: the gate's action kind and the control's (or app's) name, case and spacing
    ignored. Empty when there is no name: nothing nameless is ever approved this way."""
    name = " ".join(str(label or "").split()).casefold()
    return f"{kind}|{name}" if name else ""


def approved(scope: Scope, kind: str, label: str) -> bool:
    """F236: the user said yes to exactly this action on exactly this control or app, earlier in this task (the
    executor's Check card). Never wider: another control, another kind of action, or a nameless one is not covered."""
    on = approved_on(kind, label)
    return bool(on) and any(r.action == APPROVED and r.on == on for r in scope.rules)


HOST_ONLY = "host:"  # a scope rule's "on" that means exactly one host, not its whole registrable domain


DRIVEN_WINDOW = "the window the task drives"  # Jarvis: an engine task's click/type rule (session._engine_setup)


def covers(scope: Scope, action: str, target: str, app: str = "") -> bool:
    """Does `scope` allow `action` on `target`? `target` is a URL or host for
    open/pay, a recipient (name or address) for send, a path for move/delete,
    a control's app for click/type/submit. `app` is the task's own app,
    what an "on" of "" stands for."""
    for r in scope.rules:
        if r.action != action or not getattr(r, "allows", True):
            continue
        on = r.on
        if action in ("open", "pay") and on.startswith(HOST_ONLY):
            # PR D2 review: exactly this host (drive.google.com), never the rest of its domain (accounts.google.com)
            t = (urlsplit(target if "://" in target else "//" + target).hostname or "").lower().rstrip(".")
            if t and t.removeprefix("www.") == on[len(HOST_ONLY):].lower().removeprefix("www."):
                return True
            continue
        if action in ("open", "pay"):
            d = domain_of(target)
            if d and d == domain_of(on):
                return True
        elif action == "send":
            want = recipient_of(on)
            if want and want == (target or "").strip().lower():
                return True
        elif action in ("move", "make", "delete", "rename", "trash", "write"):
            if within(target, folder_of(on)):
                return True
        elif action == "copy":
            # A file copy (phase 7) needs a "files in" rule around its paths; the clipboard's copy has no target.
            folder = folder_of(on)
            if (folder and within(target, folder)) or (not folder and not target):
                return True
        elif action == "handoff":
            return True
        elif action == "setting":  # phase 7.2 (f): a recipe the user's words named (code-built rules only)
            if on and on == target:
                return True
        else:  # click, type, submit: in an app
            if on == DRIVEN_WINDOW and action in ("click", "type"):
                return True  # an engine task: whatever window it drives (its driver acts in no other)
            where = fold(on or app)
            if where and where == fold(target):
                return True
    return False


def mail_recipients(url: str) -> list[str]:
    """The recipients of a mailto: URL (to, cc, bcc), lower-cased."""
    if not (url or "").lower().startswith("mailto:"):
        return []
    parts = urlsplit(url)
    out = [x for x in unquote(parts.path).split(",") if x.strip()]
    for k, v in re.findall(r"(?:^|&)(to|cc|bcc)=([^&]*)", parts.query, re.I):
        out += unquote(v).split(",")
    return [x.strip().lower() for x in out if x.strip()]


LONG_QUERY = 100


_PATH_DATA = re.compile(r"[0-9@=%+]")
PATH_SEGMENT_DATA = 24  # a path segment this long reads as data, not a page name


def link_has_data(url: str) -> bool:
    """F117: any query string or fragment, or a path segment that looks like data (a digit, @, =, %, + or a long
    token). "example.com", "example.com/" and "example.com/about" carry none."""
    p = urlsplit(url or "")
    if p.query or p.fragment:
        return True
    return any(_PATH_DATA.search(seg) or len(seg) >= PATH_SEGMENT_DATA for seg in p.path.split("/") if seg)


def link_values(url: str) -> list[str]:
    """F117: the words a link's data carries: its query's values, its fragment's, and its data-like path parts
    (lower case, decoded); never the parameter names ("q", "ref")."""
    p = urlsplit(url or "")
    vals = [v for _, v in parse_qsl(p.query, keep_blank_values=True)] if "=" in p.query else [p.query]
    vals += [v for _, v in parse_qsl(p.fragment, keep_blank_values=True)] if "=" in p.fragment else [p.fragment]
    vals += [seg for seg in p.path.split("/") if seg and (_PATH_DATA.search(seg) or len(seg) >= PATH_SEGMENT_DATA)]
    return [t for v in vals for t in re.findall(r"[a-z0-9]+", unquote_plus(v).lower())]


def link_data_in(url: str, words) -> bool:
    """F117: is every word of this link's data in `words` (the user's own words in this task)?"""
    said = {t for w in words or () for t in re.findall(r"[a-z0-9]+", unquote_plus(str(w)).lower())}
    return all(t in said for t in link_values(url))


def link_data(url: str) -> list[str]:
    """F117: the parts of a link that carry data (its query, path and fragment), for tracing it to a file."""
    p = urlsplit(url or "")
    return [x for x in (p.query, p.path if p.path not in ("", "/") else "", p.fragment) if x]


def carries_data(url: str) -> bool:
    """An open_url whose query string is longer than LONG_QUERY characters:
    it may carry data out, so it always asks."""
    return len(urlsplit(url or "").query) > LONG_QUERY
