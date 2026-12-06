"""Phase 7 (b): the line protocol the Files profile answers in.

One command per line, parsed (never executed) with Python's `ast`: a single
call to a known name with literal arguments only. Anything else is dropped.

    say("I'll sort your Downloads by kind.")
    list(".")
    search(".", kind="pdf", newer_days=7)
    read_text("notes.txt")
    move("IMG_001.png", "Images")
    rename("Screenshot 1.png", "2026-12-01 screenshot.png")
    copy("report.pdf", "Backup")
    make_folder("Images")
    write_text("todo.txt", "buy milk")
    trash("setup.dmg")
    empty_trash()
    done()

Paths are relative to the task's folder (or absolute); every one is checked
again by platform/files.py right before it's used.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

READS = ("list", "stat", "search", "read_text")
CHANGES = ("move", "rename", "copy", "make_folder", "write_text", "trash", "empty_trash")
# command -> (positional names, required count, keyword names allowed)
SIGNATURES: dict[str, tuple[tuple[str, ...], int, tuple[str, ...]]] = {
    "say": (("text",), 1, ()),
    "done": ((), 0, ()),
    "list": (("folder",), 0, ()),
    "stat": (("path",), 1, ()),
    "search": (("folder",), 0, ("name", "kind", "newer_days", "older_days", "min_size", "max_size", "recursive")),
    "read_text": (("path",), 1, ()),
    "move": (("src", "dst"), 2, ()),
    "rename": (("src", "new_name"), 2, ()),
    "copy": (("src", "dst"), 2, ()),
    "make_folder": (("path",), 1, ()),
    "write_text": (("path", "text"), 2, ()),
    "trash": (("path",), 1, ()),
    "empty_trash": ((), 0, ()),
}
TEXT_MAX = 400
WRITE_MAX = 100_000
_CALL = re.compile(r"^\s*([a-z_]+)\s*\(")
# F64: what models write around a command: a list marker ("- ", "* ", "1. "),
# backticks around it, a trailing ";". Taken off before parsing; the command
# itself is still parsed, never run, and literal arguments only.
_MARKER = re.compile(r"^(?:[-*•]\s+|\d{1,2}[.)]\s+)")
# F64: keyword names models use for a command's own arguments.
_ALIASES = {
    "path": ("folder", "path", "src"), "folder": ("folder", "path"), "dir": ("folder", "path"),
    "directory": ("folder", "path"), "file": ("path", "src"), "filename": ("path", "src"),
    "source": ("src",), "from_path": ("src",), "src_path": ("src",),
    "destination": ("dst",), "dest": ("dst",), "to": ("dst",), "target": ("dst",), "dst_path": ("dst",),
    "new": ("new_name",), "newname": ("new_name",), "to_name": ("new_name",),
    "content": ("text",), "contents": ("text",), "message": ("text",),
}


def _clean(line: str) -> str:
    s = line.strip()
    for _ in range(2):
        s = _MARKER.sub("", s).strip()
        if len(s) > 1 and s[0] == "`" and s[-1] == "`":
            s = s.strip("`").strip()
        s = s.rstrip(";").strip()
    return s


def _arg_name(kw: str, names: tuple, keywords: tuple) -> str | None:
    if kw in names or kw in keywords:
        return kw
    return next((n for n in _ALIASES.get(kw, ()) if n in names), None)


@dataclass
class Command:
    cmd: str
    args: dict = field(default_factory=dict)


def _literal(node):
    v = ast.literal_eval(node)
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    raise ValueError("only plain values")


def parse_line(line: str) -> Command | None:
    s = _clean(line)
    m = _CALL.match(s)
    if not m or m.group(1) not in SIGNATURES:
        return None
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return None
    call = tree.body
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id != m.group(1):
        return None
    names, required, keywords = SIGNATURES[call.func.id]
    if len(call.args) > len(names):
        return None
    try:
        args = {n: _literal(a) for n, a in zip(names, call.args)}
        for kw in call.keywords:
            name = _arg_name(kw.arg, names, keywords) if kw.arg is not None else None
            if name is None or name in args:
                return None
            args[name] = _literal(kw.value)
    except (ValueError, SyntaxError):
        return None
    if sum(1 for n in names[:required] if n in args) < required:
        return None
    for k in ("src", "dst", "path", "folder", "new_name", "name", "kind"):
        if k in args and not isinstance(args[k], str):
            return None
    if "text" in args:
        if not isinstance(args["text"], str):
            return None
        args["text"] = args["text"][: WRITE_MAX if call.func.id == "write_text" else TEXT_MAX]
    return Command(call.func.id, args)


def parse(text: str) -> tuple[list[Command], list[str]]:
    """Every command in a reply, and the lines dropped."""
    cmds, dropped = [], []
    for line in (text or "").splitlines():
        if not line.strip() or line.strip().startswith("```") or line.strip() in ("`", "``"):
            continue
        c = parse_line(line)
        if c is None:
            dropped.append(line[:200])
        else:
            cmds.append(c)
    return cmds, dropped
