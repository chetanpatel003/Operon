"""Phase 7.2 (h): "Always allow". A grant lets the trust gate pass, without
a card, the same kind of change the user already allowed:

    {kind: "files" | "setting:<name>", folder: <normalised folder> | "",
     granted_at: <unix time>, granted_by: "user button", approved_folder: bool}

A files grant also approves its folder for good (no folder card next
time); `approved_folder` says it did, so removing the grant removes that
approval too, while a folder the user approved before the grant stays.

A files grant covers move, rename, copy, make_folder and trash inside its
folder (destinations included), at most GRANT_FILES_MAX files affected by
one request. A setting grant covers that one recipe. The gate still asks
for anything irreversible, traced to a screen, page or file, outside the
folder, another kind of action, or more files than that (gate.py: the
"granted" row comes after "traced" and "in_scope").

Grants come only from a card's "Always allow" button (POST
/api/companion/input_result with that card's id), never from voice, typed
text or model output; the spoken folder "always" approves a folder for
Files to work in and never makes a grant. They persist in settings
(`companion_grants`) and are listed, with Remove, in Settings →
Permissions (GET /api/companion/grants, POST /api/companion/grants/remove).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

SETTING = "companion_grants"
FILES = "files"
GRANTED_BY = "user button"
GRANT_FILES_MAX = 50
FILE_KINDS = ("move", "rename", "copy_file", "make_folder", "trash")


@dataclass(frozen=True)
class Grant:
    kind: str
    folder: str
    granted_at: float
    granted_by: str = GRANTED_BY
    approved_folder: bool = False  # the grant approved its folder (it wasn't before)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "folder": self.folder, "granted_at": self.granted_at, "granted_by": self.granted_by,
                "approved_folder": self.approved_folder}


def _valid(d) -> Grant | None:
    if not isinstance(d, dict) or d.get("granted_by") != GRANTED_BY:
        return None
    kind, folder = str(d.get("kind") or ""), str(d.get("folder") or "")
    if kind == FILES and folder:
        return Grant(kind, folder, float(d.get("granted_at") or 0), approved_folder=d.get("approved_folder") is True)
    if kind.startswith("setting:") and len(kind) > 8 and not folder:
        return Grant(kind, "", float(d.get("granted_at") or 0))
    return None


def all_grants() -> list[Grant]:
    from .. import settings

    return [g for g in (_valid(x) for x in settings.load().get(SETTING) or []) if g is not None]


def _save(gs: list[Grant]) -> None:
    from .. import settings

    settings.save_raw({SETTING: [g.to_dict() for g in gs]})


def add_files(folder: str) -> Grant:
    """A files grant for `folder` (normalised; refused for folders Files can't approve).
    It approves the folder for good too, noting whether it was approved already."""
    from . import folders

    f = folders.normalise(folder)
    if folders.unapprovable(f) or folders.never(f):
        raise ValueError("that folder can't be allowed")
    had = str(f) in folders.saved()
    g = _add(Grant(FILES, str(f), time.time(), approved_folder=not had))
    folders.allow(f, always=True)
    return g


def add_setting(name: str) -> Grant:
    from .platform import recipes

    if name not in recipes.RECIPES:
        raise ValueError("no such setting")
    return _add(Grant(f"setting:{name}", "", time.time()))


def _add(g: Grant) -> Grant:
    cur = all_grants()
    if any(x.kind == g.kind and x.folder == g.folder for x in cur):
        return next(x for x in cur if x.kind == g.kind and x.folder == g.folder)
    _save([*cur, g])
    return g


def remove(kind: str, folder: str = "") -> bool:
    cur = all_grants()
    gone = [g for g in cur if g.kind == kind and g.folder == (folder or "")]
    if not gone:
        return False
    _save([g for g in cur if g not in gone])
    if any(g.approved_folder for g in gone):
        from . import folders

        folders.disallow(gone[0].folder)  # the approval this grant added goes with it
    return True


def _within(path: str, folder: str) -> bool:
    from . import folders

    try:
        p = folders.normalise(path)
    except Exception:  # noqa: BLE001
        return False
    f = os.path.normcase(str(folder))
    s = os.path.normcase(str(p))
    return s == f or s.startswith(f.rstrip(os.sep) + os.sep)


def covers_across(kind: str, args: dict, grants) -> bool:
    """Phase 9: for an unattended move between two folders, each end inside some files grant. Only
    files_auto uses it; at a card, one grant's folder must still hold both ends (covers)."""
    paths = [str(args.get(k)) for k in ("src", "dst") if args.get(k)]
    return kind == "move" and len(paths) == 2 and all(
        any(g.kind == FILES and _within(p, g.folder) for g in grants) for p in paths)


def covers(kind: str, args: dict, grants) -> bool:
    """Does one of `grants` cover this one action? (The files-affected cap is
    checked per request by files_loop; the gate's earlier rows by gate.decide.)"""
    if kind == "setting":
        return any(g.kind == f"setting:{args.get('name')}" for g in grants)
    if kind not in FILE_KINDS:
        return False
    paths = [str(args.get(k)) for k in ("src", "dst", "path") if args.get(k)]
    if kind == "rename" and args.get("src"):
        paths.append(os.path.join(os.path.dirname(str(args["src"])), str(args.get("new_name") or "")))
    if not paths:
        return False
    return any(g.kind == FILES and all(_within(p, g.folder) for p in paths) for g in grants)
