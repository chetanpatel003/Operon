"""What a Files script may look like. Checked twice: when the model's reply is
parsed (a script that breaks a rule is refused before any card) and again in
the child process right before it runs. Pure: reads the code, runs nothing.

This is the first fence, not the only one. The script runs in a child process
whose audit hook (script_child.py) refuses programs, the network and files
outside the user's approved folders, and it runs only after the user pressed
Confirm on a card showing all of it."""

from __future__ import annotations

import ast

MAX_CHARS = 4000      # the card shows the whole script, so a script is never longer than the card
ALLOWED_MODULES = frozenset("""base64 bisect calendar collections copy csv dataclasses datetime decimal difflib enum
fnmatch fractions functools glob hashlib heapq html io itertools json math operator os pathlib random re statistics
string textwrap time typing unicodedata zipfile xml lxml xlsxwriter pptx PIL pypdf oculiz_docs""".split())
BANNED_NAMES = frozenset("""eval exec compile __import__ breakpoint input globals locals vars getattr setattr delattr
help exit quit memoryview __builtins__ __loader__ __spec__""".split())
# Attributes that reach the interpreter, other modules or another program (os.system, pathlib.sys.modules …).
BANNED_ATTRS = frozenset("""sys modules builtins importlib ctypes subprocess nt posix system popen startfile fork
forkpty execl execle execlp execlpe execv execve execvp execvpe spawnl spawnle spawnlp spawnlpe spawnv spawnve spawnvp
spawnvpe posix_spawn posix_spawnp kill killpg f_globals f_locals f_back gi_frame cr_frame ag_frame tb_frame mro
loader spec environ putenv unsetenv""".split())


def check(code: str) -> str:
    """"" when the script may run; otherwise one line saying why not (for the model to rewrite it)."""
    if not (code or "").strip():
        return "the script is empty"
    if len(code) > MAX_CHARS:
        return f"the script is longer than {MAX_CHARS} characters: write a shorter one"
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError) as e:
        return f"the script doesn't parse: {getattr(e, 'msg', e)} (line {getattr(e, 'lineno', '?')})"
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or "."]
            for n in names:
                if n.split(".")[0] not in ALLOWED_MODULES or getattr(node, "level", 0):
                    return f"import {n} isn't allowed (no programs, no network): use {_SHORT}"
            if isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name == "*" or a.name.startswith("_") or a.name in BANNED_ATTRS:
                        return f"from {node.module} import {a.name} isn't allowed"
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            return f"{node.id} isn't allowed in a script"
        elif isinstance(node, ast.Attribute) and (node.attr.startswith("_") or node.attr in BANNED_ATTRS):
            return f".{node.attr} isn't allowed in a script"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value \
                and any(x in node.value for x in ("__class__", "__globals__", "__subclasses__", "__builtins__")):
            return "that string isn't allowed in a script"
    return ""


_SHORT = "csv, json, re, datetime, pathlib, os, collections, statistics, zipfile, xlsxwriter, pptx, PIL, pypdf or oculiz_docs"


def paths_named(code: str) -> list[str]:
    """The paths written in the script as text (for the folder card and the card's "Works with" line)."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value.strip()
            if len(v) < 400 and "\n" not in v and (v.startswith(("~/", "~\\", "/")) and len(v) > 2
                                                   or (len(v) > 3 and v[1] == ":" and v[2] in "/\\" and v[0].isalpha())):
                out.append(v)
    return list(dict.fromkeys(out))[:20]


def imports(code: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            out += [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return list(dict.fromkeys(out))
