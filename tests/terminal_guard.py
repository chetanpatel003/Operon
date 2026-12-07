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
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", lambda p, *a, **kw: calls.append(["startfile", os.fspath(p)]))
    yield calls
