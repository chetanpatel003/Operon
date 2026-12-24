"""The guard behind "one reader for every permission": macOS's permission reads happen in backend/companion/macos.py
only, so an unreadable or never-asked permission means the same thing everywhere."""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
READER = "backend/companion/macos.py"
CALLS = {"AXIsProcessTrusted", "AXIsProcessTrustedWithOptions", "CGPreflightScreenCaptureAccess", "AVCaptureDevice",
         "authorizationStatusForMediaType_"}
FRAMEWORK = "AVFoundation"  # Oculiz uses it for the microphone's permission and nothing else


def _reads(tree: ast.AST):
    for n in ast.walk(tree):
        names: list = []
        if isinstance(n, ast.Import):
            names = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            names = [n.module, *(a.name for a in n.names)]
        elif isinstance(n, ast.Attribute):
            names = [n.attr]
        elif isinstance(n, ast.Constant):  # getattr(x, "AXIsProcessTrusted"), import_module("AVFoundation")
            names = [n.value]
        for name in names:
            if isinstance(name, str) and (name in CALLS or name.split(".")[0] == FRAMEWORK and " " not in name):
                yield n.lineno, name


def other_readers(base: Path = REPO, roots=("backend", "run_server.py")) -> list[str]:
    """Every permission read outside macos.py, as "path:line: name", sorted."""
    out = set()
    for r in roots:
        p = base / r
        for f in [p] if p.is_file() else p.rglob("*.py"):
            rel = f.relative_to(base).as_posix()
            if rel != READER:
                out |= {f"{rel}:{line}: {name}" for line, name in _reads(ast.parse(f.read_text(encoding="utf-8")))}
    return sorted(out)
