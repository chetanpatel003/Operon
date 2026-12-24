"""Excel and Word on Windows, through COM (pywin32). Open documents are found in
Windows' Running Object Table by their full path, so every running instance is
seen and nothing is opened by looking. All calls run on one thread of their own.
Decisions are office.py's; this only does what it is told."""

from __future__ import annotations

import concurrent.futures
import ctypes
import os
import time
import winreg
from ctypes import wintypes

import pythoncom
import pywintypes

from ...same_name import fold
from . import proc
from .files import FilesError
from .office import APP_NAMES, kind_of, same

CALL_S = 150.0
BUSY_S = 8.0
OPEN_S = 60.0
EXES = {"excel": "excel.exe", "word": "winword.exe", "powerpoint": "powerpnt.exe"}
FRAMES = {"XLMAIN": "excel", "OpusApp": "word", "PPTFrameClass": "powerpoint"}
# Excel is editing a cell or showing a dialog: it refuses calls until the user is done.
_BUSY = {-2147418111, -2147417846, -2146777998}
PIVOT_FUNCS = {"sum": -4157, "count": -4112, "average": -4106, "max": -4136, "min": -4139}  # xlSum, xlCount, ...
CHART_TYPES = {"scatter": -4169, "column": 51, "bar": 57, "line": 65, "pie": 5}
_HEADINGS = {"# ": -2, "## ": -3, "### ": -4, "- ": -49}  # Word's built-in styles, in any language

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _pivot_in(wb, spec: dict) -> None:
    """One PivotTable from spec, on a new sheet that takes the formula sheet's name and place."""
    old = wb.Worksheets(spec["sheet"])
    src = spec["source"].replace("'", "''")
    cache = wb.PivotCaches().Create(1, f"'{src}'!R1C1:R{spec['last_row']}C{spec['ncols']}", 6)
    ws = wb.Worksheets.Add(old)
    try:
        pt = cache.CreatePivotTable(ws.Range("A3"), f"OculizPivot{ws.Index}")
        pt.PivotFields(spec["rows"]).Orientation = 1          # xlRowField
        if spec.get("cols"):
            pt.PivotFields(spec["cols"]).Orientation = 2      # xlColumnField
        label = {"sum": "Sum", "count": "Count", "average": "Average", "max": "Max", "min": "Min"}[spec["func"]]
        pt.AddDataField(pt.PivotFields(spec["values"]), f"{label} of {spec['values']}", PIVOT_FUNCS[spec["func"]])
    except pywintypes.com_error:
        ws.Delete()  # the formula sheet stays as it was
        raise
    old.Delete()  # only once the PivotTable stands
    ws.Name = spec["sheet"]


def _init() -> None:
    pythoncom.CoInitialize()


class WinOffice:
    live_chart = True
    live_text = True

    def __init__(self) -> None:
        self._thread = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="office", initializer=_init)

    # -- plumbing ----------------------------------------------------------------------------------------------------
    def _call(self, fn, app: str = "Excel"):
        def attempt():
            end = time.monotonic() + BUSY_S
            while True:
                try:
                    return fn()
                except pywintypes.com_error as e:
                    codes = {e.hresult, (e.excepinfo or (0,) * 6)[5]}
                    if codes & _BUSY:
                        if time.monotonic() < end:
                            time.sleep(0.4)
                            continue
                        raise FilesError("failed", f"{app} is busy. Press Enter if you're typing in a cell, or close "
                                                   f"its pop-up, then ask me again.") from e
                    said = (e.excepinfo or ("", "", ""))[2]
                    raise FilesError("failed", f"{app} couldn't do that. {said or ''}".strip()[:240]) from e

        try:
            return self._thread.submit(attempt).result(timeout=CALL_S)
        except concurrent.futures.TimeoutError as e:
            raise FilesError("failed", f"{app} didn't answer. Check it for a pop-up, then ask me again.") from e

    def _running(self) -> list[tuple[str, object]]:
        """(full path, object) of every open document. On the office thread only."""
        out = []
        ctx = pythoncom.CreateBindCtx(0)
        rot = pythoncom.GetRunningObjectTable()
        for moniker in rot.EnumRunning():
            try:
                name = moniker.GetDisplayName(ctx, None)
                if not kind_of(name) or os.path.basename(name).startswith("~$"):
                    continue
                unknown = rot.GetObject(moniker)
                out.append((name, unknown.QueryInterface(pythoncom.IID_IDispatch)))
            except pythoncom.com_error:
                continue
        return out

    def _doc(self, path: str):
        for name, disp in self._running():
            if same(name, path):
                return proc.com_running(disp)
        raise FilesError("missing", f"{os.path.basename(path)} isn't open any more.")

    def _ws(self, path: str, sheet: str):
        return self._doc(path).Worksheets(sheet)

    # -- what is there ---------------------------------------------------------------------------------------------
    def _exe(self, kind: str) -> str:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + EXES[kind]
                with winreg.OpenKey(root, key) as k:
                    p = winreg.QueryValue(k, None).strip('"')
                if os.path.isfile(p):
                    return p
            except (OSError, KeyError):
                continue
        return ""

    def installed(self, kind: str) -> bool:
        return bool(self._exe(kind))

    def documents(self) -> list[str]:
        return self._call(lambda: [name for name, _ in self._running()])

    def front(self) -> str:
        """The document of the first ordinary window from the top, when that window is Office's."""
        seen = {"frame": "", "title": ""}

        def look(hwnd, _):
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            if user32.GetWindowLongW(hwnd, -20) & (0x00000080 | 0x00000008):  # tool and always-on-top windows
                return True
            title = ctypes.create_unicode_buffer(400)
            user32.GetWindowTextW(hwnd, title, 400)
            cls = ctypes.create_unicode_buffer(200)
            user32.GetClassNameW(hwnd, cls, 200)
            if not title.value or title.value.startswith("Oculiz") or cls.value in ("Progman", "Shell_TrayWnd"):
                return True
            seen["frame"], seen["title"] = FRAMES.get(cls.value, ""), title.value
            return False

        user32.EnumWindows(_ENUM(look), 0)
        if not seen["frame"]:
            return ""
        shown = fold(seen["title"].rsplit(" - ", 1)[0])
        for doc in self.documents():
            base = fold(os.path.basename(doc))
            if kind_of(doc) == seen["frame"] and (shown.startswith(base) or shown == os.path.splitext(base)[0]):
                return doc
        return ""

    # -- opening, saving, closing, showing -----------------------------------------------------------------------------
    def open(self, path: str) -> None:
        kind = kind_of(path)
        exe = self._exe(kind)
        if not exe:
            raise FilesError("failed", f"I can't find {APP_NAMES.get(kind, 'the app for that')} on this computer.")
        if any(same(d, path) for d in self.documents()):
            return
        proc.spawn([exe, os.path.normpath(path)])  # Office itself, with the user's own file
        end = time.monotonic() + OPEN_S
        while time.monotonic() < end:
            if any(same(d, path) for d in self.documents()):
                return
            time.sleep(0.3)
        raise FilesError("failed", f"I asked {APP_NAMES[kind]} to open {os.path.basename(path)}, but it hasn't "
                                   f"appeared. Check {APP_NAMES[kind]} for a pop-up.")

    def saved(self, path: str) -> bool:
        return self._call(lambda: bool(self._doc(path).Saved))

    def save(self, path: str) -> None:
        self._call(lambda: self._doc(path).Save())

    def save_as(self, path: str, new: str) -> None:
        def go():
            doc = self._doc(path)
            app = doc.Application
            before = app.DisplayAlerts
            ext = os.path.splitext(new)[1].lower()
            try:
                if kind_of(path) == "word":
                    app.DisplayAlerts = 0
                    doc.SaveAs2(os.path.normpath(new), 16)  # wdFormatXMLDocument
                else:
                    app.DisplayAlerts = False
                    doc.SaveAs(os.path.normpath(new), 52 if ext == ".xlsm" else 51)  # `new` is a free name
            finally:
                app.DisplayAlerts = before

        self._call(go)

    def close(self, path: str) -> None:
        def go():  # office.py saves first
            doc = self._doc(path)
            if kind_of(path) == "powerpoint":  # its Close takes no "don't save": it would ask
                doc.Saved = True
                doc.Close()
            else:
                doc.Close(False)

        self._call(go)

    def activate(self, path: str, sheet: str) -> bool:
        def go():
            doc = self._doc(path)
            if kind_of(path) == "excel":
                window = doc.Windows(1)
                window.Visible = True
                doc.Application.Visible = True
                window.Activate()
                if sheet:
                    doc.Worksheets(sheet).Activate()
                return int(window.Hwnd)
            if kind_of(path) == "powerpoint":
                # live, 18 Dec: a Presentation has no ActiveWindow (that's Word's), and late binding can't read
                # Application.HWND: its window is found by its frame class and title
                if not doc.Windows.Count:
                    doc.NewWindow()
                doc.Windows(1).Activate()
                return _frame_of("powerpoint", path)
            window = doc.ActiveWindow
            doc.Application.Visible = True
            doc.Activate()
            return int(window.Hwnd)

        try:
            hwnd = self._call(go)
        except Exception:  # FilesError, or a COM call an app doesn't have: the file is made either way
            return False
        return _bring_forward(hwnd)

    # -- sheets ----------------------------------------------------------------------------------------------------
    def sheets(self, path: str) -> tuple[list[str], str]:
        def go():
            doc = self._doc(path)
            return [str(doc.Worksheets(i).Name) for i in range(1, doc.Worksheets.Count + 1)], str(doc.ActiveSheet.Name)

        return self._call(go)

    def size(self, path: str, sheet: str) -> tuple[int, int, int, int]:
        def go():
            used = self._ws(path, sheet).UsedRange
            return int(used.Row), int(used.Column), int(used.Rows.Count), int(used.Columns.Count)

        return self._call(go)

    def read(self, path: str, sheet: str, row: int, col: int, rows: int, cols: int) -> list[list]:
        def go():
            ws = self._ws(path, sheet)
            v = ws.Range(ws.Cells(row, col), ws.Cells(row + rows - 1, col + cols - 1)).Value
            return [list(r) for r in v] if isinstance(v, tuple) else [[v]]

        return self._call(go)

    def add_chart(self, path: str, sheet: str, spec: dict) -> str:
        def go():
            doc = self._doc(path)
            ws, data = doc.Worksheets(sheet), doc.Worksheets(spec["data_sheet"])
            left = ws.Cells(1, spec["left_col"]).Left
            top = ws.Cells(spec["top_row"], 1).Top
            box = ws.ChartObjects().Add(left, top, 520, 310)
            chart = box.Chart
            while chart.SeriesCollection().Count:  # Excel guesses series from the selection
                chart.SeriesCollection(1).Delete()
            chart.ChartType = CHART_TYPES[spec["kind"]]
            series = chart.SeriesCollection().NewSeries()
            series.Name = spec["y_name"]
            series.Values = data.Range(data.Cells(spec["first"], spec["y"]), data.Cells(spec["last"], spec["y"]))
            if spec["x"] is not None:
                series.XValues = data.Range(data.Cells(spec["first"], spec["x"]), data.Cells(spec["last"], spec["x"]))
            chart.HasTitle = True
            chart.ChartTitle.Text = spec["title"][:100]
            if spec["kind"] != "pie":
                chart.HasLegend = False
                for axis, text in ((1, spec["x_name"]), (2, spec["y_name"])):
                    a = chart.Axes(axis)
                    a.HasTitle = True
                    a.AxisTitle.Text = text[:60]
            try:
                doc.Application.Goto(ws.Cells(spec["top_row"], 1), True)  # the data and its chart in view
            except pywintypes.com_error:
                pass
            return str(box.Name)

        return self._call(go)

    def make_pivots(self, path: str, specs: list[dict]) -> list[bool]:
        """Turn the formula pivot sheet Oculiz just wrote (deliverables) into a real PivotTable, in a hidden Excel of
        Oculiz's own that opens only this new file and quits: the user's own Excel windows are never touched."""
        def go():
            xl = proc.com_private_app("Excel.Application")  # a hidden Excel of Oculiz's own (F119: through proc)
            try:
                xl.Visible, xl.DisplayAlerts, xl.ScreenUpdating = False, False, False
                try:
                    xl.AutomationSecurity = 3  # msoAutomationSecurityForceDisable: no macro in the file runs
                except pywintypes.com_error:
                    pass
                wb = xl.Workbooks.Open(path, 0, False)
                done = []
                try:
                    for spec in specs:
                        try:
                            _pivot_in(wb, spec)
                            done.append(True)
                        except pywintypes.com_error:
                            done.append(False)  # that one keeps its formula sheet
                    wb.Worksheets(1).Activate()
                    wb.Save()
                finally:
                    wb.Close(False)
                return done
            finally:
                xl.Quit()

        return self._call(go)

    def remove_chart(self, path: str, sheet: str, name: str) -> None:
        self._call(lambda: self._ws(path, sheet).ChartObjects(name).Delete())

    def add_sheet(self, path: str, wanted: str, rows: list[list]) -> str:
        def go():
            doc = self._doc(path)
            have = {str(doc.Worksheets(i).Name).lower() for i in range(1, doc.Worksheets.Count + 1)}
            name, n = wanted, 2
            while name.lower() in have:
                name, n = f"{wanted} {n}", n + 1
            front = doc.ActiveSheet
            ws = doc.Worksheets.Add()
            ws.Name = name
            ws.Range(ws.Cells(1, 1), ws.Cells(len(rows), len(rows[0]))).Value = [tuple(r) for r in rows]
            front.Activate()
            return name

        return self._call(go)

    def remove_sheet(self, path: str, sheet: str) -> None:
        def go():
            doc = self._doc(path)
            app = doc.Application
            before = app.DisplayAlerts
            app.DisplayAlerts = False
            try:
                doc.Worksheets(sheet).Delete()
            finally:
                app.DisplayAlerts = before

        self._call(go)

    def cells(self, path: str, sheet: str, span: str) -> dict:
        def go():
            rng = self._ws(path, sheet).Range(span)
            f = rng.Formula
            bold, fmt = rng.Font.Bold, rng.NumberFormat
            return {"formula": [list(r) for r in f] if isinstance(f, tuple) else [[f]],
                    "bold": None if bold is None else bool(bold), "format": None if fmt is None else str(fmt)}

        return self._call(go)

    def put_back(self, path: str, sheet: str, span: str, before: dict) -> None:
        def go():
            rng = self._ws(path, sheet).Range(span)
            rows = before["formula"]
            rng.Formula = [tuple(r) for r in rows] if len(rows) > 1 or len(rows[0]) > 1 else rows[0][0]
            if before.get("bold") is not None:
                rng.Font.Bold = before["bold"]
            if before.get("format") is not None:
                rng.NumberFormat = before["format"]

        self._call(go)

    def write(self, path: str, sheet: str, span: str, value) -> None:
        def go():
            rng = self._ws(path, sheet).Range(span)
            if isinstance(value, list):
                if len(value) == 1 and len(value[0]) == 1:
                    rng.Formula = value[0][0]
                else:
                    rng.Formula = [tuple(r) for r in value]
            else:
                rng.Formula = value  # one formula over a range: Excel moves its references down each row

        self._call(go)

    def bold(self, path: str, sheet: str, span: str, on: bool) -> None:
        def go():
            self._ws(path, sheet).Range(span).Font.Bold = on

        self._call(go)

    def number_format(self, path: str, sheet: str, span: str, fmt: str) -> None:
        def go():
            self._ws(path, sheet).Range(span).NumberFormat = fmt

        self._call(go)

    def sort(self, path: str, sheet: str, span: str, col: int, desc: bool) -> None:
        def go():
            ws = self._ws(path, sheet)
            rng = ws.Range(span)
            m = pythoncom.Missing
            rng.Sort(ws.Cells(rng.Row, col), 2 if desc else 1, m, m, m, m, m, 1)  # 1: the first row is headings

        self._call(go)

    # -- Word ------------------------------------------------------------------------------------------------------
    def append(self, path: str, texts: list[str]) -> dict:
        lines = [line for t in texts for line in str(t).replace("\r\n", "\n").split("\n")]

        def go():
            doc = self._doc(path)
            start = doc.Content.End - 1
            empty = not str(doc.Content.Text).strip()
            for i, line in enumerate(lines):
                style = next((s for p, s in _HEADINGS.items() if line.startswith(p)), None)
                text = line.split(" ", 1)[1] if style is not None else line
                if i or not empty:
                    doc.Content.InsertParagraphAfter()
                last = doc.Paragraphs(doc.Paragraphs.Count).Range
                last.InsertBefore(text)
                try:
                    doc.Paragraphs(doc.Paragraphs.Count).Range.Style = style if style is not None else -1
                except pywintypes.com_error:
                    pass
            end = doc.Content.End - 1
            return {"start": int(start), "end": int(end), "text": str(doc.Range(start, end).Text)}

        return self._call(go, "Word")

    def remove_text(self, path: str, added: dict) -> bool:
        def go():
            doc = self._doc(path)
            if added["end"] > doc.Content.End - 1 or str(doc.Range(added["start"], added["end"]).Text) != added["text"]:
                return False  # it has been edited since
            doc.Range(added["start"], added["end"]).Delete()
            return True

        return self._call(go, "Word")


def _frame_of(kind: str, path: str) -> int:
    """The top-level window of an open document: its app's frame class, titled with the file's name."""
    want = {c for c, k in FRAMES.items() if k == kind}
    base = fold(os.path.basename(path))
    stem = os.path.splitext(base)[0]
    found = {"hwnd": 0}

    def look(hwnd, _):
        cls = ctypes.create_unicode_buffer(200)
        user32.GetClassNameW(hwnd, cls, 200)
        if cls.value not in want:
            return True
        title = ctypes.create_unicode_buffer(400)
        user32.GetWindowTextW(hwnd, title, 400)
        shown = fold(title.value.rsplit(" - ", 1)[0])
        if shown.startswith(base) or shown == stem or shown.startswith(stem):
            found["hwnd"] = hwnd
            return False
        return True

    user32.EnumWindows(_ENUM(look), 0)
    return int(found["hwnd"])


def _bring_forward(hwnd: int) -> bool:
    """In front of the other windows. Windows only lets the app being used do that, so borrow its input queue for a
    moment; if that is refused, minimise and restore, which always activates."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # restore
    front = user32.GetForegroundWindow()
    if front != hwnd:
        mine = kernel32.GetCurrentThreadId()
        theirs = user32.GetWindowThreadProcessId(front, None)
        attached = bool(theirs and theirs != mine and user32.AttachThreadInput(mine, theirs, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if attached:
            user32.AttachThreadInput(mine, theirs, False)
    if user32.GetForegroundWindow() != hwnd:
        user32.ShowWindow(hwnd, 6)  # minimise
        user32.ShowWindow(hwnd, 9)  # restore
    time.sleep(0.15)
    return user32.GetForegroundWindow() == hwnd
