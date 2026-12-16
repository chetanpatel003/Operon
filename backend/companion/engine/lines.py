"""Cut a streamed planner reply into whole command lines, each handed on the moment its newline arrives.

A line counts only once it is ended: "click @2" never runs while "click @22" is still being written. The last line
of a reply, with no newline, is handed on only when the stream ends (flush). Blank lines and a code fence are
dropped here; the translator refuses anything else that isn't a command.
"""

from __future__ import annotations

MAX_LINE = 600  # a longer "line" is junk: dropped, never run


class LineReader:
    def __init__(self) -> None:
        self._buf = ""
        self.dropped = 0

    def feed(self, chunk: str) -> list[str]:
        if not chunk:
            return []
        self._buf += chunk.replace("\r\n", "\n").replace("\r", "\n")
        out: list[str] = []
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._take(line, out)
        if len(self._buf) > MAX_LINE:
            self._buf = ""
            self.dropped += 1
        return out

    def flush(self) -> list[str]:
        out: list[str] = []
        line, self._buf = self._buf, ""
        self._take(line, out)
        return out

    def _take(self, line: str, out: list[str]) -> None:
        s = line.strip()
        if not s or s.startswith("```"):
            return
        if len(s) > MAX_LINE:
            self.dropped += 1
            return
        out.append(s)
