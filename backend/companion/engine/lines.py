"""Cut a streamed planner reply into whole command lines, each handed on the moment its newline arrives.

A line counts only once it is ended: "click @2" never runs while "click @22" is still being written. The last line
of a reply, with no newline, is handed on only when the stream ends (flush). Blank lines and a code fence are
dropped here; the translator refuses anything else that isn't a command.
"""

from __future__ import annotations

MAX_LINE = 600  # a longer "line" is junk: dropped, never run
MAX_OFFICE_LINE = 4000  # an `office` line may hold a table's cells or a paragraph


def _too_long(s: str) -> bool:
    return len(s) > (MAX_OFFICE_LINE if s.lstrip()[:7].lower() == "office " else MAX_LINE)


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
        if _too_long(self._buf):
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
        if _too_long(s):
            self.dropped += 1
            return
        out.append(s)
