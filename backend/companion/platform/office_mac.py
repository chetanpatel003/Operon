"""Excel and Word on the Mac, through AppleScript. Each script is fixed text; the
paths and values go in as arguments (never pasted into the script). Charts and
Word text are added to the file itself by office.py (save, close, change, open),
because Office for Mac's drawing commands aren't dependable.

Not yet run on a Mac."""

from __future__ import annotations

import os
import subprocess
import time

from . import proc
from .files import FilesError
from .office import APP_NAMES, kind_of, same

OSASCRIPT = "/usr/bin/osascript"
CALL_S = 150.0
OPEN_S = 60.0
APPS = {"excel": "Microsoft Excel", "word": "Microsoft Word", "powerpoint": "Microsoft PowerPoint"}
NOUN = {"excel": "workbook", "word": "document", "powerpoint": "presentation"}
ROW, COL = "\x1e", "\x1f"  # between rows and between cells in what a script returns


def _run(script: str, *args, timeout: float = CALL_S) -> str:
    try:
        r = proc.call([OSASCRIPT, "-e", script, *[str(a) for a in args]], capture_output=True, text=True,
                      timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise FilesError("failed", "Office didn't answer. Check it for a pop-up, then ask me again.") from e
    if r.returncode != 0:
        if "-1743" in r.stderr or "not allowed" in r.stderr.lower():
            raise FilesError("denied", "macOS hasn't let Oculiz control that app yet. Allow it in System Settings → "
                                       "Privacy & Security → Automation, then ask me again.")
        raise FilesError("failed", "Office couldn't do that. If you're typing in a cell, press Enter and ask again.")
    return r.stdout.rstrip("\n")


def _tell(app: str, body: str) -> str:
    return f'on run argv\n  tell application "{app}"\n{body}\n  end tell\nend run'


# Find the open workbook (or document) whose full name is argv's first item.
def _on_doc(kind: str, body: str) -> str:
    noun = NOUN[kind]
    return _tell(APPS[kind], f"""    set wanted to item 1 of argv
    repeat with d in {noun}s
      if (full name of d) is wanted then
{body}
      end if
    end repeat
    error "not open\"""")


def _on_sheet(body: str) -> str:
    return _on_doc("excel", "        set ws to worksheet (item 2 of argv) of d\n" + body)


_TEXT = """
on joined(theList, sep)
  set old to AppleScript's text item delimiters
  set AppleScript's text item delimiters to sep
  set s to theList as text
  set AppleScript's text item delimiters to old
  return s
end joined
"""


class MacOffice:
    live_chart = False
    live_text = False

    def installed(self, kind: str) -> bool:
        app = APPS.get(kind, "")
        return bool(app) and any(os.path.isdir(os.path.join(root, app + ".app"))
                                 for root in ("/Applications", os.path.expanduser("~/Applications")))

    def documents(self) -> list[str]:
        out: list[str] = []
        for kind, app in APPS.items():
            if not self.installed(kind):
                continue
            script = f"""on run argv
  if application "{app}" is not running then return ""
  tell application "{app}"
    set found to ""
    repeat with d in {NOUN[kind]}s
      set found to found & (full name of d) & linefeed
    end repeat
    return found
  end tell
end run"""
            try:
                out += [p for p in _run(script, timeout=10).split("\n") if p.startswith("/")]
            except FilesError:
                continue
        return out

    def front(self) -> str:
        # Which app first, then ask only that one: a script naming an app that isn't installed doesn't compile
        # (macOS may even ask "Where is Microsoft Word?").
        script = """on run argv
  tell application "System Events"
    set frontName to name of first application process whose frontmost is true
    if frontName is "Oculiz" then
      repeat with n in (name of every application process whose visible is true)
        if (n as text) is in {"Microsoft Excel", "Microsoft Word"} then
          set frontName to n as text
          exit repeat
        end if
      end repeat
    end if
    return frontName
  end tell
end run"""
        try:
            app = _run(script, timeout=10)
            kind = {"Microsoft Excel": "excel", "Microsoft Word": "word"}.get(app, "")
            if not kind:
                return ""
            what = "active workbook" if kind == "excel" else "active document"
            p = _run(_tell(app, f"    return full name of {what}"), timeout=10)
        except FilesError:
            return ""
        return p if p.startswith("/") else ""

    def _name(self, path: str) -> str:
        found = next((d for d in self.documents() if same(d, path)), "")
        if not found:
            raise FilesError("missing", f"{os.path.basename(path)} isn't open any more.")
        return found

    # -- opening, saving, closing, showing -----------------------------------------------------------------------------
    def open(self, path: str) -> None:
        kind = kind_of(path)
        if not self.installed(kind):
            raise FilesError("failed", f"I can't find {APP_NAMES.get(kind, 'the app for that')} on this Mac.")
        proc.call(["/usr/bin/open", "-a", APPS[kind], "--", path], capture_output=True, timeout=30, check=False)
        end = time.monotonic() + OPEN_S
        while time.monotonic() < end:
            if any(same(d, path) for d in self.documents()):
                return
            time.sleep(0.5)
        raise FilesError("failed", f"I asked {APP_NAMES[kind]} to open {os.path.basename(path)}, but it hasn't "
                                   f"appeared. Check it for a pop-up.")

    def saved(self, path: str) -> bool:
        return _run(_on_doc(kind_of(path), "        return (saved of d) as text"), self._name(path)) == "true"

    def save(self, path: str) -> None:
        _run(_on_doc(kind_of(path), "        save d\n        return \"\""), self._name(path))

    def save_as(self, path: str, new: str) -> None:
        if kind_of(path) == "word":
            _run(_on_doc("word", "        save as d file name (item 2 of argv)\n        return \"\""),
                 self._name(path), new)
            return
        _run(_on_doc("excel", "        save workbook as d filename (item 2 of argv) file format "
                              "Excel XML file format\n        return \"\""), self._name(path), new)

    def close(self, path: str) -> None:
        _run(_on_doc(kind_of(path), "        close d saving no\n        return \"\""), self._name(path))

    def activate(self, path: str, sheet: str) -> bool:
        kind = kind_of(path)
        pick = "        if (item 2 of argv) is not \"\" then activate object worksheet (item 2 of argv) of d\n" \
            if kind == "excel" else ""
        try:
            _run(_on_doc(kind, f"        activate\n        activate object (window 1 of d)\n{pick}"
                               "        return \"\"") if kind == "excel" else
                 _on_doc(kind, "        activate\n        activate object d\n        return \"\""),
                 self._name(path), sheet)
        except FilesError:
            try:
                _run(_tell(APPS[kind], "    activate"), timeout=10)
            except FilesError:
                return False
        return True

    # -- sheets ----------------------------------------------------------------------------------------------------
    def sheets(self, path: str) -> tuple[list[str], str]:
        out = _run(_on_doc("excel", """        set found to (name of active sheet) as text
        repeat with s in worksheets of d
          set found to found & linefeed & (name of s)
        end repeat
        return found"""), self._name(path)).split("\n")
        return out[1:], out[0]

    def size(self, path: str, sheet: str) -> tuple[int, int, int, int]:
        out = _run(_on_sheet("""        set u to used range of ws
        return ((first row index of u) as text) & " " & ((first column index of u) as text) & " " & ¬
          ((count of rows of u) as text) & " " & ((count of columns of u) as text)"""), self._name(path), sheet)
        r, c, nr, nc = (int(x) for x in out.split())
        return r, c, nr, nc

    def read(self, path: str, sheet: str, row: int, col: int, rows: int, cols: int) -> list[list]:
        from .office import _col_letter

        span = f"{_col_letter(col)}{row}:{_col_letter(col + cols - 1)}{row + rows - 1}"
        script = _on_sheet("""        set v to value of range (item 3 of argv) of ws
        if class of v is not list then return v as text
        set found to {}
        repeat with r in v
          set end of found to my joined(contents of r, (ASCII character 31))
        end repeat
        return my joined(found, (ASCII character 30))""") + _TEXT
        out = _run(script, self._name(path), sheet, span)
        return [line.split(COL) for line in out.split(ROW)]

    def _range(self, path: str, sheet: str, span: str, body: str, *more) -> str:
        return _run(_on_sheet("        set r to range (item 3 of argv) of ws\n" + body), self._name(path), sheet,
                    span, *more)

    def cells(self, path: str, sheet: str, span: str) -> dict:
        script = _on_sheet("""        set r to range (item 3 of argv) of ws
        set v to formula of r
        if class of v is not list then return v as text
        set found to {}
        repeat with row_ in v
          set end of found to my joined(contents of row_, (ASCII character 31))
        end repeat
        return my joined(found, (ASCII character 30))""") + _TEXT
        out = _run(script, self._name(path), sheet, span)
        return {"formula": [line.split(COL) for line in out.split(ROW)], "bold": None, "format": None}

    def write(self, path: str, sheet: str, span: str, value) -> None:
        if isinstance(value, list):
            from .office import _col_letter, _parse_cell

            row, col = _parse_cell(span.split(":")[0])
            for i, line in enumerate(value):
                for j, v in enumerate(line):
                    self._range(path, sheet, f"{_col_letter(col + j)}{row + i}",
                                "        set formula of r to (item 4 of argv)\n        return \"\"", v)
            return
        self._range(path, sheet, span, "        set formula of r to (item 4 of argv)\n        return \"\"", value)

    def put_back(self, path: str, sheet: str, span: str, before: dict) -> None:
        self.write(path, sheet, span.split(":")[0], before["formula"])

    def bold(self, path: str, sheet: str, span: str, on: bool) -> None:
        self._range(path, sheet, span, "        set bold of font object of r to ((item 4 of argv) is \"1\")\n"
                                       "        return \"\"", "1" if on else "0")

    def number_format(self, path: str, sheet: str, span: str, fmt: str) -> None:
        self._range(path, sheet, span, "        set number format of r to (item 4 of argv)\n        return \"\"", fmt)

    def sort(self, path: str, sheet: str, span: str, col: int, desc: bool) -> None:
        from .office import _col_letter, _parse_cell

        row = _parse_cell(span.split(":")[0])[0]
        order = "sort descending" if desc else "sort ascending"
        self._range(path, sheet, span, f"        sort r key1 (range (item 4 of argv) of ws) order1 {order} "
                                       "header header yes\n        return \"\"", f"{_col_letter(col)}{row}")

    def add_sheet(self, path: str, wanted: str, rows: list[list]) -> str:
        raise FilesError("not_yet", "I can't add a sheet in Excel on the Mac yet.")

    def remove_sheet(self, path: str, sheet: str) -> None:
        raise FilesError("not_yet", "I can't remove a sheet in Excel on the Mac yet.")

    def remove_chart(self, path: str, sheet: str, name: str) -> None:
        raise FilesError("not_yet", "I can't remove that chart in Excel on the Mac yet.")
