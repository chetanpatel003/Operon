"""Bug 151, the guard: a picture of the screen is taken in one place in backend/companion (capture.py), reached only
by the platforms' own sources, and those only inside `with self.unseen()`. A new way round it would bring Oculiz's own
drawings back into its pictures. Read from the code, as in test_f113_program_starts."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "backend" / "companion"
SCREEN_CALLS = {"CGDisplayCreateImage", "CGWindowListCreateImage", "CGWindowListCreateImageFromArray", "BitBlt",
                "PrintWindow", "SCScreenshotManager"}
GRABS = {  # file: why it may read the screen itself
    "capture.py": "the one place a picture is taken",
    "displays.py": "reads only the size of the screen",
    "platform/media.py": "the user's own screenshot, a file they asked for",
    "terminal/programs.py": "the list of allowed programs, with the user's own screenshot's",
    "terminal/tiers.py": "reads a screencapture command into the user's own screenshot",
}
SOURCES = {"platform/mac.py", "platform/win.py"}


def _name(f) -> str:
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _of(f) -> str:
    return _name(f.value) if isinstance(f, ast.Attribute) else ""


def found(src: str, file: str) -> list[str]:
    """What breaks the rule in one file."""
    out, tree = [], ast.parse(src)

    def walk(node, cls="", unseen=False):
        if isinstance(node, ast.ClassDef):
            cls = node.name
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            unseen = False  # what is written inside a `with` but runs later isn't under it
        if isinstance(node, (ast.With, ast.AsyncWith)):
            unseen = unseen or any(isinstance(i.context_expr, ast.Call) and _name(i.context_expr.func) == "unseen"
                                   and _of(i.context_expr.func) == "self" for i in node.items)
        at = f"{file}:{getattr(node, 'lineno', 0)}"
        if file not in GRABS:
            names = [_name(node)] if isinstance(node, (ast.Name, ast.Attribute)) else \
                [a.name.rsplit(".", 1)[-1] for a in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else \
                [node.value] if isinstance(node, ast.Constant) and isinstance(node.value, str) else []
            if any(n in SCREEN_CALLS | {"ImageGrab", "mss", "screencapture"} for n in names):
                out.append(f"{at} reads the screen itself")
            if any(n in ("capture", "capture_area") for n in names) and not isinstance(node, ast.Constant):
                mod = isinstance(node, ast.Attribute) and _of(node) in ("capture", "capture_mod")
                imp = isinstance(node, ast.ImportFrom) and (node.module or "").rsplit(".", 1)[-1] == "capture"
                if (mod or imp) and not (file in SOURCES and cls.endswith("Source")):
                    out.append(f"{at} takes a picture without the platform")
        if isinstance(node, ast.Attribute) and node.attr in ("grab", "grab_area") and file not in GRABS and not unseen:
            out.append(f"{at} grabs outside `with self.unseen()`")
        for c in ast.iter_child_nodes(node):
            walk(c, cls, unseen)

    walk(tree)
    return out


def test_every_picture_is_taken_without_our_own_drawings():
    bad = [x for f in sorted(ROOT.rglob("*.py")) for x in found(f.read_text("utf-8"), f.relative_to(ROOT).as_posix())]
    assert not bad, "\n".join(bad)


def test_both_platforms_are_really_looked_at():
    for f in SOURCES:
        src = (ROOT / f).read_text("utf-8")
        assert src.count("self.src.grab") == 2 and found(src.replace("with self.unseen()", "with other()"), f)


def test_the_exceptions_are_still_there():
    for f in GRABS:
        src = (ROOT / f).read_text("utf-8")
        assert "ImageGrab" in src or "screencapture" in src, f


def test_ways_round_it_are_caught():
    for src in ("from PIL import ImageGrab", "import PIL.ImageGrab", "import mss",
                "Quartz.CGWindowListCreateImage(r, 1, 0, 0)",
                "proc.run(['screencapture', '-x', p])", "from . import capture\ncapture.capture(m)",
                "from .capture import capture_area", "from .. import capture\nx = capture.capture_area",
                "class A:\n def f(self):\n  return self.src.grab(1)",
                "class A:\n def f(self):\n  with self.unseen():\n   return lambda: self.src.grab(1)"):
        assert found(src, "engine/new.py"), src
    assert not found("class A:\n def f(self):\n  with self.unseen() as c:\n   return self.src.grab(1)", "engine/new.py")
    assert not found("shot = P.capture(mon)\nnow = P.capture_area(r)", "engine/new.py")
