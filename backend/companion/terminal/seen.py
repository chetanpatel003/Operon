"""F97: a change runs on its own only when its target is one the user named, or
one Oculiz showed in this task (a listing, a search, a picker, "it" from the
last request, the file selected). F101: "this task" is task membership (the resolver's), with no time window:
a list from an earlier request of the same task counts; one from another task never does. Anything else gets the code-worded card. A
name from the prompt's worked examples (XX_...) always gets the card.

"Named" is read from the user's own words: the file's name or a telling word
of it, its kind or extension ("the zips"), or its folder together with words
about everything in it ("tidy my downloads"). A folder given as where things
should go ("move it to Documents") names nothing."""

from __future__ import annotations

import os
import re

from .. import intent
from ..platform.files import kind_of

PLACEHOLDER = re.compile(r"(?:^|[\\/*\"' ])xx_", re.I)
_PLACES = r"documents|pictures|downloads|desktop|music|videos|movies"
_DESTINATION = re.compile(rf"\b(?:to|into|in|inside|from|on|mein|me)\s+(?:my\s+|the\s+)?(?:{_PLACES})\b"
                          rf"(?:\s+folder)?|\b(?:{_PLACES})\s+(?:folder|mein|me|pe|par)\b", re.I)
_WHOLE = re.compile(r"\b(?:tidy|clean|organi[sz]e|sort|arrange|declutter|everything|all|every|each|clear\s+out|saaf|"
                    r"theek|sab|files)\b|\bby\s+(?:date|type|kind|month|year)\b", re.I)
_KIND_WORDS = {"image": ("image", "photo", "picture", "pic", "screenshot"), "screenshot": ("screenshot", "image"),
               "pdf": ("pdf",), "document": ("document", "doc"), "installer": ("installer", "setup", "dmg", "exe"),
               "archive": ("zip", "archive"), "video": ("video", "movie", "clip"), "audio": ("song", "audio", "track")}
_GENERIC = {"file", "files", "copy", "folder", "with", "from", "this", "that", "them", "final"}
_EDITS = ("text_replace", "text_append", "doc_append", "sheet_chart", "sheet_edit")  # these change a file that exists; other makes write new ones


def _flat(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _words(s: str) -> set[str]:
    out = set(re.findall(r"[a-z0-9]+", s.lower()))
    return out | {w[:-1] for w in out if len(w) > 3 and w.endswith("s")}


def named(path: str, said: str, folder: str) -> bool:
    name = os.path.basename(path.rstrip("/\\"))
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    low = (said or "").lower()
    about = _DESTINATION.sub(" ", low)  # a place to put things is not the thing
    if name.lower() in low or (len(_flat(stem)) >= 3 and _flat(stem) in _flat(about)):
        return True
    words = _words(about)
    telling = [t for t in re.findall(r"[a-z0-9]+", stem.lower()) if len(t) >= 4 and t not in _GENERIC]
    if any(t in words or t.rstrip("s") in words for t in telling):
        return True
    if (ext and ext.lower() in words) or (ext.lower() in ("txt", "md") and "text" in words):
        return True
    if any(w in words for w in _KIND_WORDS.get(kind_of(name, os.path.isdir(path)), ())):
        return True
    if not _WHOLE.search(low):
        return False
    inside = bool(folder) and os.path.normcase(os.path.realpath(path)).startswith(
        os.path.normcase(os.path.realpath(folder)) + os.sep)
    parents = {_flat(p) for p in os.path.dirname(path).replace("\\", "/").split("/")[-3:]}
    return inside or bool(parents & _words(low))


def _key(p: str) -> str:
    return os.path.normcase(os.path.realpath(p))


def shown_in(out: dict, folder: str) -> list[str]:
    """The paths a read put in front of the user and the model."""
    rows = [r.get("path") or os.path.join(folder, r["name"]) for r in out.get("entries", []) if r.get("name")]
    rows += [p for g in out.get("groups", []) for p in g.get("paths", [])]
    return rows + ([out["path"]] if isinstance(out.get("path"), str) else [])


def example_name(args: dict) -> bool:
    values = [v for x in args.values() for v in (x if isinstance(x, (list, tuple)) else [x])]
    return any(isinstance(v, str) and PLACEHOLDER.search(v) for v in values)


def mark(turn, st, changes) -> None:
    """Set `unseen` on every change whose target the user neither named nor was shown."""
    said = turn.user_text or ""
    folder = getattr(turn, "files_folder", "") or ""
    task = getattr(turn, "task", None)
    shown = {_key(p) for p in [*getattr(st, "shown", ()), *st.found,
                              *(task.shown() if task is not None else ()),  # F101: shown earlier in this task
                              *(getattr(turn, "files_earlier", None) or []),
                              *(getattr(turn, "files_offered", None) or []),
                              *(getattr(turn, "files_selection", None) or []), *st.rc.made,
                              *([turn.files_open_doc] if getattr(turn, "files_open_doc", "") else [])]}  # on screen
    settings = set(intent.settings_named(said))
    try:
        from .. import refs, session

        store = session.STATE.tasks
    except Exception:
        refs, store = None, None
    for o, acts in changes:
        for s, a in zip(o.steps, acts):
            if example_name(s.args):
                a.unseen = True
            elif a.kind == "setting":
                a.unseen = s.args.get("name") not in settings
            else:
                target = s.args.get("src") or (s.args.get("path") if s.op == "trash" or s.op in _EDITS else "")
                a.unseen = bool(target) and os.path.lexists(target) and _key(target) not in shown \
                    and not named(target, said, folder)
                if a.unseen and refs is not None and store is not None:
                    a.older = refs.older_owner(target, store, task)  # F106: the card names the older task
