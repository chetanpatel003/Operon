"""Phase 9: the fake computer behind platform/proc.py. No test or eval starts a real program: each call is
recorded and answered from `out` (by program name, or "name first-arg"), exit code 0 unless `codes` says."""

from __future__ import annotations

import os
import subprocess

from backend.companion.platform import proc


class Handle:
    """A started program that is still running."""

    def __init__(self) -> None:
        self.ended = False

    def poll(self):
        return 0 if self.ended else None

    def terminate(self):
        self.ended = True


class Computer:
    def __init__(self) -> None:
        self.ran: list[list[str]] = []
        self.out: dict[str, str] = {}
        self.codes: dict[str, int] = {}
        self.handles: list[Handle] = []
        self.on_stream = None  # (argv, cancel, on_line) -> CompletedProcess, for a program that takes time

    def _keys(self, argv):
        name = os.path.basename(argv[0].replace("\\", "/")).lower().removesuffix(".exe")
        return ([f"{name} {argv[1]}"] if len(argv) > 1 else []) + [name]

    def answer(self, argv) -> subprocess.CompletedProcess:
        out = next((self.out[k] for k in self._keys(argv) if k in self.out), "")
        code = next((self.codes[k] for k in self._keys(argv) if k in self.codes), 0)
        return subprocess.CompletedProcess(argv, code, out, "")

    def run(self, argv, timeout=10):
        self.ran.append([str(a) for a in argv])
        self._write(self.ran[-1])
        return self.answer(self.ran[-1])

    def _write(self, argv) -> None:
        """What a real program would leave behind: a screenshot, a battery report."""
        if argv[0].endswith("screencapture"):
            with open(argv[-1], "wb") as f:
                f.write(b"png")
        if "/batteryreport" in argv:
            import p9_canned

            with open(argv[argv.index("/output") + 1], "w", encoding="utf-8") as f:
                f.write(p9_canned.BATTERY_XML)

    def stream(self, argv, *, timeout, cancel=None, on_line=None):
        self.ran.append([str(a) for a in argv])
        if self.on_stream is not None:
            return self.on_stream(self.ran[-1], cancel, on_line)
        r = self.answer(self.ran[-1])
        for line in r.stdout.splitlines():
            if on_line:
                on_line(line)
        return r

    def start(self, argv):
        self.ran.append([str(a) for a in argv])
        self.handles.append(Handle())
        return self.handles[-1]

    def install(self, mp) -> "Computer":
        real_popen, real_run, real_stream, real_start = subprocess.Popen, proc.run, proc.stream, proc.start

        def run(argv, timeout=10):
            if subprocess.Popen is not real_popen:  # the never-run guard checks and starts nothing
                return real_run(argv, timeout)
            return self.run(argv, timeout)

        def stream(argv, *, timeout, cancel=None, on_line=None):
            if subprocess.Popen is not real_popen:
                return real_stream(argv, timeout=timeout, cancel=cancel, on_line=on_line)
            return self.stream(argv, timeout=timeout, cancel=cancel, on_line=on_line)

        def start(argv):
            if subprocess.Popen is not real_popen:
                return real_start(argv)
            return self.start(argv)

        mp.setattr(proc, "start", start)
        mp.setattr(proc, "run", run)
        mp.setattr(proc, "stream", stream)
        return self
