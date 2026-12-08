"""T2, the never-run guard. While it is on, any process start fails the test
unless it is a list of strings (never a string, never shell=True) whose
program is in terminal/programs.py. os.system, os.popen, os.exec*/spawn*
and asyncio's shell always fail. os.startfile is recorded (it opens a file
with its app; Windows only)."""

from __future__ import annotations

import asyncio
import os
import subprocess

import pytest

from backend.companion.terminal import programs


class Ran(AssertionError):
    pass


def _check(args, kwargs, calls):
    if kwargs.get("shell"):
        raise Ran(f"shell=True: {args!r}")
    if isinstance(args, (str, bytes)):
        raise Ran(f"a command string: {args!r}")
    args = list(args)
    if not args or not all(isinstance(a, (str, os.PathLike)) for a in args):
        raise Ran(f"arguments that aren't strings: {args!r}")
    name = os.fspath(args[0]).replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name not in programs.ALLOWED_NAMES:
        raise Ran(f"{name} isn't an allowed program")
    calls.append([os.fspath(a) for a in args])


@pytest.fixture
def never_run(monkeypatch):
    """Yields the list of allowed calls made (argument lists). Nothing really starts."""
    calls: list[list[str]] = []

    class FakePopen:
        def __init__(self, args, *a, **kw):
            _check(args, kw, calls)
            self.args, self.returncode, self.pid = args, 0, 0

        def communicate(self, *a, **kw):
            return (b"", b"")

        def wait(self, *a, **kw):
            return 0

        def poll(self):
            return 0

        def kill(self):
            pass

        terminate = kill

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def boom(*a, **kw):
        raise Ran(f"never allowed: {a!r}")

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    for name in ("system", "popen", "execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp", "execlpe",
                 "spawnv", "spawnve", "spawnvp", "spawnvpe", "spawnl", "spawnle", "posix_spawn", "posix_spawnp"):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, boom)

    async def shell(*a, **kw):
        raise Ran(f"asyncio shell: {a!r}")

    async def exec_(program, *args, **kw):
        _check([program, *args], kw, calls)
        raise Ran("asyncio subprocess isn't used by executors")

    monkeypatch.setattr(asyncio, "create_subprocess_shell", shell)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", exec_)
    monkeypatch.setattr(os, "startfile", lambda p, *a, **kw: calls.append(["startfile", os.fspath(p)]), raising=False)
    yield calls


# -- F113: every program start goes through the platform layer ------------------------------------------------------
# A static check over the app's own code: any call that starts a program (subprocess.*, os.system/popen/exec*/
# spawn*/posix_spawn*/startfile, asyncio's create_subprocess_*, pty.spawn) outside the modules below fails the suite,
# naming the file and line. The program starts in those modules use argument lists, never a shell.
import ast  # noqa: E402
from pathlib import Path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
ROOTS = ("backend", "cloud", "run_server.py")
ALLOWED_STARTERS = frozenset({"backend/companion/platform/proc.py", "backend/companion/terminal/programs.py"})
STARTS = {
    "subprocess": {"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"},
    "os": {"system", "popen", "startfile", "posix_spawn", "posix_spawnp", "fork", "forkpty", "execl", "execle",
           "execlp", "execlpe", "execv", "execve", "execvp", "execvpe", "spawnl", "spawnle", "spawnlp", "spawnlpe",
           "spawnv", "spawnve", "spawnvp", "spawnvpe"},
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
    "pty": {"spawn", "fork"},
}
# F119: COM starts programs too (Dispatch("Word.Application") starts Word), as do the Win32 calls.
COM_STARTS = {"CreateObject", "CoCreateInstance", "CoCreateInstanceEx", "CoGetObject", "DispatchEx",
              "DispatchWithEvents", "EnsureDispatch", "GetActiveObject"}  # these names are COM's alone
COM_STARTS_FROM = {"Dispatch", "GetObject"}                               # common names: only from a COM library
COM_LIBRARIES = ("comtypes", "win32com", "pythoncom")
WIN32_STARTS = {"ShellExecuteA", "ShellExecuteW", "ShellExecuteExA", "ShellExecuteExW", "CreateProcessA",
                "CreateProcessW", "CreateProcessAsUserW", "CreateProcessWithTokenW", "WinExec"}
SHELL_VERBS = {"InvokeVerb", "InvokeVerbEx"}  # Shell.Application's items: "open" starts; only "Eject" is let by


def _dotted(node: ast.AST, names: dict[str, str]) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(names.get(node.id, node.id))
    return ".".join(reversed(parts))


def _com_starts_in(tree: ast.AST) -> list[tuple[int, str]]:
    names: dict[str, str] = {}  # local name -> what it was imported as
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    names[a.asname] = a.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for a in node.names:
                names[a.asname or a.name] = f"{node.module}.{a.name}"
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            full = _dotted(node.func, names)
            last = full.rsplit(".", 1)[-1]
            if last in COM_STARTS or (last in COM_STARTS_FROM and full.split(".")[0] in COM_LIBRARIES):
                out.append((node.lineno, full))
            if isinstance(node.func, ast.Attribute):
                eject = [a.value for a in node.args if isinstance(a, ast.Constant)] == ["Eject"] == [
                    getattr(a, "value", None) for a in node.args]
                if node.func.attr == "ShellExecute" or (node.func.attr in SHELL_VERBS and not eject):
                    out.append((node.lineno, f".{node.func.attr}"))
        if isinstance(node, ast.Attribute) and node.attr in WIN32_STARTS:
            out.append((node.lineno, _dotted(node, names)))
    return out


def _starts_in(tree: ast.AST) -> list[tuple[int, str]]:
    mods: dict[str, str] = {}   # local name -> module ("sp" -> "subprocess")
    funcs: dict[str, str] = {}  # local name -> "module.function" ("P" -> "subprocess.Popen")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if a.name in STARTS:
                    mods[a.asname or a.name] = a.name
                elif top in STARTS and a.asname is None:
                    mods[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module in STARTS and not node.level:
            for a in node.names:
                if a.name in STARTS[node.module]:
                    funcs[a.asname or a.name] = f"{node.module}.{a.name}"
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        what = ""
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in mods:
            m = mods[f.value.id]
            if f.attr in STARTS[m]:
                what = f"{m}.{f.attr}"
        elif isinstance(f, ast.Name) and f.id in funcs:
            what = funcs[f.id]
        elif isinstance(f, ast.Name) and f.id == "getattr" and len(node.args) >= 2:
            base, name = node.args[0], node.args[1]
            if isinstance(base, ast.Name) and base.id in mods and isinstance(name, ast.Constant) \
                    and name.value in STARTS[mods[base.id]]:
                what = f"getattr({mods[base.id]}, {name.value!r})"
        if what:
            out.append((node.lineno, what))
    return out


def direct_starts(roots=ROOTS, base: Path = REPO, allowed=ALLOWED_STARTERS) -> list[str]:
    """Every program start outside the platform layer, as "path:line: call", sorted."""
    files: list[Path] = []
    for r in roots:
        p = base / r
        files += [p] if p.is_file() else sorted(p.rglob("*.py")) if p.is_dir() else []
    out = []
    for f in files:
        rel = f.relative_to(base).as_posix()
        if rel in allowed:
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"), filename=rel)
        except SyntaxError as e:
            out.append(f"{rel}:{e.lineno}: can't be read ({e.msg})")
            continue
        out += [f"{rel}:{line}: {what}" for line, what in _starts_in(tree) + _com_starts_in(tree)]
    return sorted(out)
