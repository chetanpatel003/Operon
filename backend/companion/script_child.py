"""Runs one approved Files script, alone in its own process.

Started as `<backend> --run-script job.json` (run_server.py). Before the first
line of the script runs, an audit hook is installed that Python cannot remove.
For the rest of the process:

- no other program, no network, no ctypes, no registry;
- files are read only inside the user's approved folders (and Python's own
  libraries), never on the never-touch list;
- files are written only inside approved folders; an existing file is copied
  to Oculiz's trash first, so Undo puts it back;
- nothing is deleted, renamed or moved: Files' own commands do that, with
  their trash.

The journal of what was made and changed goes back to the app."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import types

OUTPUT_MAX = 6000
MAX_WRITES = 50

_BLOCKED = ("subprocess.", "socket.", "ctypes.", "winreg.", "webbrowser.", "urllib.", "http.client.", "ftplib.",
            "smtplib.", "poplib.", "imaplib.", "nntplib.", "telnetlib.", "msvcrt.", "fcntl.", "syslog.", "pty.",
            "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.startfile", "os.kill", "os.putenv",
            "os.unsetenv", "os.chmod", "os.chown", "os.chflags", "os.symlink", "os.link",
            "os.setxattr", "os.removexattr", "os.add_dll_directory", "shutil.rmtree", "shutil.move", "shutil.copytree",
            "shutil.chown", "shutil.unpack_archive", "sys.settrace", "sys.setprofile", "gc.get_objects",
            "gc.get_referrers", "gc.get_referents", "cpython.run_command", "_winapi.", "mmap.__new__")
_GONE = ("os.remove", "os.rmdir", "os.rename")


class Blocked(PermissionError):
    pass


def _real(p) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(p)))


def _under(p: str, roots) -> bool:
    return any(p == r or p.startswith(r.rstrip("\\/") + os.sep) for r in roots)


class Fence:
    def __init__(self, job: dict) -> None:
        from backend.companion import folders

        self.never = folders.never
        self.tmp = _real(job["tmp"])
        self.write = [_real(p) for p in job["write"]]
        self.read = self.write + [_real(p) for p in job.get("read", ())] + [self.tmp]
        libs = {sys.prefix, sys.base_prefix, sys.exec_prefix, getattr(sys, "_MEIPASS", "")}
        self.libs = [_real(p) for p in libs if p]
        self.backups = job["backups"]
        self.journal: list[dict] = []
        self.seen: set[str] = set()
        self.busy = False

    def hook(self, event: str, args) -> None:
        if self.busy:
            return
        if event.startswith(_BLOCKED):
            raise Blocked(f"a script can't do that ({event})")
        self.busy = True
        try:
            if event == "open":
                self._open(*args)
            elif event in ("os.listdir", "os.scandir", "os.chdir"):
                self._look(args[0] if args and args[0] is not None else ".")
            elif event == "os.truncate" and not isinstance(args[0], int):
                self._open(args[0], "w")
            elif event == "os.mkdir":
                self._mkdir(args[0])
            elif event in _GONE:
                if not all(_under(_real(a), [self.tmp]) for a in args[:2 if event == "os.rename" else 1]):
                    raise Blocked("a script can't delete, rename or move files: use Files' own commands for that")
        finally:
            self.busy = False

    def _check_never(self, p) -> None:
        if self.never(os.fsdecode(p)):
            raise Blocked("that's somewhere Oculiz never touches (keys, passwords, browser data)")

    def _look(self, p) -> None:
        if isinstance(p, int):
            return
        real = _real(p)
        if _under(real, self.libs) and "credential" not in os.path.basename(real).lower():
            return  # Python's own libraries (never the app's saved credentials)
        self._check_never(p)
        if not _under(real, self.read):
            raise Blocked(f"not in an approved folder: {os.fsdecode(p)}")

    def _open(self, path, mode=None, flags=0) -> None:
        if isinstance(path, int):
            return
        flags = flags or 0
        writing = any(c in (mode or "") for c in "wax+") or bool(
            flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
        if os.fsdecode(path).lower() in (os.devnull.lower(), "nul", "con"):
            return
        if not writing:
            return self._look(path)
        real = _real(path)
        if _under(real, [self.tmp]):
            return
        self._check_never(path)
        if not _under(real, self.write):
            raise Blocked(f"a script can only write inside an approved folder, not {os.fsdecode(path)}")
        if real in self.seen:
            return
        if len(self.seen) >= MAX_WRITES:
            raise Blocked(f"more than {MAX_WRITES} files in one script")
        self.seen.add(real)
        full = os.path.abspath(os.fsdecode(path))
        if os.path.lexists(full):
            if os.path.islink(full) or not os.path.isfile(full):
                raise Blocked("that isn't a plain file")
            backup = os.path.join(self.backups, f"{len(self.seen):02d}-{os.path.basename(full)}.before")
            os.makedirs(self.backups, exist_ok=True)
            shutil.copy2(full, backup)
            self.journal.append({"op": "write", "path": full, "backup": backup})
        else:
            self.journal.append({"op": "create", "to": full})

    def _mkdir(self, p) -> None:
        real = _real(p)
        if _under(real, [self.tmp, *self.libs]):
            return
        self._check_never(p)
        if not _under(real, self.write):
            raise Blocked(f"a script can only make folders inside an approved folder, not {os.fsdecode(p)}")
        full = os.path.abspath(os.fsdecode(p))
        if not os.path.exists(full):
            self.journal.append({"op": "make_folder", "path": full})


def _helpers() -> types.ModuleType:
    """oculiz_docs: the short way to the common jobs."""
    from backend.companion import officefiles as O

    m = types.ModuleType("oculiz_docs")

    def read_table(path):
        """{"header": [...], "rows": [[...]], "sheet": name} from a .csv or .xlsx."""
        t = O.read_table(os.path.expanduser(str(path)))
        return {"header": t["header"], "rows": t["rows"], "sheet": t["sheet"]}

    def write_xlsx(path, header, rows, chart=None, sheet="Sheet1"):
        """A new workbook. chart: {"y": column, "x": column, "kind": "scatter"|"column"|"line"|"pie"}."""
        table = {"header": [str(h) for h in header], "rows": [list(r) for r in rows], "above": []}
        plan = O.plan_chart(table, chart["y"], chart.get("x", ""), chart.get("kind", "")) if chart else None
        with open(os.path.expanduser(str(path)), "wb") as fh:
            fh.write(O.xlsx_bytes(table, plan, sheet))

    def write_docx(path, lines):
        """A Word document: one paragraph a line ("# Heading", "- bullet")."""
        with open(os.path.expanduser(str(path)), "wb") as fh:
            fh.write(O.docx_bytes(lines))

    def read_text(path):
        """The words in a .docx, .xlsx or .pptx."""
        return O.office_text(os.path.expanduser(str(path)))

    m.read_table, m.write_xlsx, m.write_docx, m.read_text = read_table, write_xlsx, write_docx, read_text
    return m


def _bundled() -> None:
    """Never called. PyInstaller only packs what it can see imported, and a script may import any of
    script_policy.ALLOWED_MODULES (tests/test_files_do_everything.py keeps the two lists the same)."""
    import base64, bisect, calendar, collections, copy, csv, dataclasses, datetime, decimal, difflib, enum  # noqa
    import fnmatch, fractions, functools, glob, hashlib, heapq, html, io, itertools, json, math, operator  # noqa
    import os, pathlib, random, re, statistics, string, textwrap, time, typing, unicodedata, zipfile  # noqa
    import xml.dom.minidom, xml.etree.ElementTree, xml.sax.saxutils  # noqa
    import lxml.etree, PIL.Image, PIL.ImageDraw, PIL.ImageFont, pptx, pypdf, xlsxwriter  # noqa


def _preload(names: list[str]) -> None:
    """Import what the script asks for before the fence goes up: libraries load their own native parts here."""
    import importlib

    for name in names:
        if name == "oculiz_docs":
            name = "backend.companion.officefiles"
        try:
            importlib.import_module(name)
        except ImportError:
            pass
        extra = {"xlsxwriter": (), "pptx": ("pptx.chart.data", "pptx.util", "pptx.enum.chart", "pptx.dml.color"),
                 "PIL": ("PIL.Image", "PIL.ImageDraw", "PIL.ImageFont", "PIL.PngImagePlugin", "PIL.JpegImagePlugin"),
                 "backend.companion.officefiles": ("lxml.etree", "xlsxwriter")}.get(name, ())
        for e in extra:
            try:
                importlib.import_module(e)
            except ImportError:
                pass
    import linecache  # noqa: F401  (tracebacks)
    import traceback  # noqa: F401
    import encodings.cp1252  # noqa: F401
    import encodings.utf_8_sig  # noqa: F401
    import encodings.utf_16  # noqa: F401
    import encodings.cp437  # noqa: F401
    import _strptime  # noqa: F401


def _failure(e: BaseException) -> str:
    import traceback

    lines = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "<script>"]
    where = f" on line {lines[-1]}" if lines else ""
    return f"{type(e).__name__}{where}: {e}"[:600]


def run(job_path: str) -> int:
    with open(job_path, encoding="utf-8") as fh:
        job = json.load(fh)
    from backend.companion import script_policy

    code = job["code"]
    result = {"ok": False, "error": "", "output": "", "journal": []}

    def finish() -> int:
        with open(job["result"], "w", encoding="utf-8") as fh:
            json.dump(result, fh)
        return 0 if result["ok"] else 1

    problem = script_policy.check(code)
    if problem:
        result["error"] = problem
        return finish()
    names = script_policy.imports(code)
    _preload(names + ["backend.companion.officefiles"])
    helpers = _helpers()
    sys.modules["oculiz_docs"] = helpers
    tempfile.tempdir = job["tmp"]
    os.chdir(job["cwd"])
    out = io.StringIO()
    import builtins

    real_import = builtins.__import__

    def only_allowed(name, g=None, l=None, fromlist=(), level=0):
        if level or name.split(".")[0] not in script_policy.ALLOWED_MODULES:
            raise Blocked(f"import {name} isn't allowed")
        return real_import(name, g, l, fromlist, level)

    safe = {k: v for k, v in vars(builtins).items() if k not in script_policy.BANNED_NAMES}
    safe["__import__"] = only_allowed
    safe["__build_class__"] = builtins.__build_class__
    compiled = compile(code, "<script>", "exec")
    result_path = job["result"]
    report = open(result_path, "w", encoding="utf-8")  # opened before the fence: the script can't reach it
    fence = Fence(job)
    sys.dont_write_bytecode = True
    old = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = out
    sys.addaudithook(fence.hook)
    try:
        exec(compiled, {"__builtins__": safe, "__name__": "__main__"})  # noqa: S102 - approved, fenced
        result["ok"] = True
    except BaseException as e:  # noqa: BLE001 - whatever the script did, it is reported, never raised
        result["error"] = _failure(e)
    finally:
        sys.stdout, sys.stderr = old
        result["output"] = out.getvalue()[:OUTPUT_MAX]
        result["journal"] = fence.journal
        json.dump(result, report)
        report.close()
    return 0 if result["ok"] else 1
