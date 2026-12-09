"""F54: File Explorer's front folder on Windows (Files: "this folder",
"these", "here"), read only through Shell.Application (comtypes, COM
automation): each open Explorer window's HWND and folder path. Nothing is
opened, clicked or changed.

`pick` chooses, from those windows and the desktop's z-order, the
foreground Explorer window's folder, else the topmost Explorer window's.
Virtual folders (This PC, Quick access, Recycle Bin: "::{GUID}" paths) and
anything that isn't a file-system path give None, and so does a window
whose tabs (Windows 11) show different folders: Oculiz can't tell which tab
is open, so Files asks "Which folder?". Tested on a hand-written fixture
(tests/fixtures/win-explorer-windows.json); the Windows tester checks it
on a real PC (docs/windows-demo-tasks.md).
"""

from __future__ import annotations

import ntpath


def _is_folder_path(p: str) -> bool:
    if not p or p.startswith("::") or "://" in p:
        return False
    return bool(ntpath.splitdrive(p)[0]) and ntpath.isabs(p)  # C:\x or \\server\share\x


def pick(windows: list[dict], z_order: list[int], foreground: int) -> str | None:
    """windows: [{hwnd, path}] (one per Explorer window or tab); z_order:
    top-level HWNDs, topmost first; foreground: the foreground HWND."""
    by_hwnd: dict[int, set[str]] = {}
    for w in windows:
        try:
            h = int(w.get("hwnd") or 0)
        except (TypeError, ValueError):
            continue
        if h:
            by_hwnd.setdefault(h, set()).add(str(w.get("path") or ""))
    order = [foreground] if foreground in by_hwnd else []
    order += [h for h in z_order if h in by_hwnd and h != foreground]
    for h in order:
        paths = by_hwnd[h]
        if len(paths) != 1:
            return None  # tabs on different folders: which one is showing isn't known
        p = next(iter(paths))
        return ntpath.normpath(p) if _is_folder_path(p) else None
    return None


def read_windows() -> list[dict]:
    """Every Explorer window's HWND and folder (Shell.Application.Windows()). Windows only."""
    import comtypes.client

    from .. import uia
    from . import proc

    uia._com_init()
    shell = proc.com_object("Shell.Application", dynamic=True)
    out = []
    wins = shell.Windows()
    for i in range(int(wins.Count)):
        try:
            w = wins.Item(i)
            if w is None or not str(w.FullName or "").lower().endswith("explorer.exe"):
                continue
            sel = []
            try:  # phase 8: the selected items ("open this file"), paths only
                items = w.Document.SelectedItems()
                for j in range(min(int(items.Count), 20)):
                    sel.append(str(items.Item(j).Path or ""))
            except Exception:  # noqa: BLE001: no selection, or a view without one
                sel = []
            out.append({"hwnd": int(w.HWND), "path": str(w.Document.Folder.Self.Path or ""), "selected": sel})
        except Exception:  # noqa: BLE001: a window closing mid-read, or not a folder view
            continue
    return out


def z_order() -> list[int]:
    """Top-level windows, topmost first (EnumWindows' order). Windows only."""
    import ctypes
    from ctypes import wintypes

    hwnds: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _l):
        if ctypes.windll.user32.IsWindowVisible(h):
            hwnds.append(int(h))
        return True

    ctypes.windll.user32.EnumWindows(proc(cb), 0)
    return hwnds


def foreground() -> int:
    import ctypes

    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def front_folder() -> str | None:
    try:
        return pick(read_windows(), z_order(), foreground())
    except Exception:  # noqa: BLE001: no COM, no Explorer: Files asks which folder
        return None


def pick_selection(windows: list[dict], foreground: int) -> list[str]:
    """Phase 8: "open this file": the foreground Explorer window's selected items (file-system paths
    only); [] when Explorer isn't in front, nothing is selected, or its tabs differ."""
    mine = [w for w in windows if int(w.get("hwnd") or 0) == foreground]
    if len({str(w.get("path") or "") for w in mine}) != 1:
        return []
    return [ntpath.normpath(p) for p in mine[0].get("selected") or [] if _is_folder_path(p)][:20]


def front_selection() -> list[str]:
    try:
        return pick_selection(read_windows(), foreground())
    except Exception:  # noqa: BLE001: no COM, no Explorer: Look takes it
        return []


def window_apps() -> list[str]:
    """P6: the programs that own a visible, titled window (names without .exe)."""
    import ctypes
    from ctypes import wintypes

    import psutil

    user32 = ctypes.windll.user32
    pids: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) and not user32.GetWindow(hwnd, 4):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        return True

    user32.EnumWindows(each, 0)
    names = []
    for p in pids:
        try:
            names.append(psutil.Process(p).name().removesuffix(".exe"))
        except psutil.Error:
            pass
    return names
