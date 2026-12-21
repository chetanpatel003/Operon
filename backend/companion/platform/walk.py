"""F102: walking folders with limits, for size scans, searches and the disk report.

Every walk checks a stop event and a deadline at each folder and, when one is hit, returns what it had so far with a
reason ("stop" or "time"): it never runs on after Stop or past its time. It never follows links, never goes into
another volume, skips the never-touch list, and counts (without stopping) folders it isn't allowed to read. A
Windows junction is a link too, though os.path.islink() says it isn't; one that refuses listing counts as a folder
that couldn't be read. A cloud-only file (OneDrive's "online only") takes nothing here and is never opened. Paths
over 260 characters are handed to Windows in their long form.

Sizes are what the files really take on disk: allocated blocks on macOS and Linux (st_blocks), size on disk on
Windows (compressed or sparse size, rounded up to the cluster). A file with several hard links is counted once.
A bundle (an .app, a Photos library, a Keynote file…) is one item: its bytes count, its insides aren't items.

Size scans also leave out what isn't the user's own files and takes minutes to walk: ~/Library on macOS,
AppData on Windows, the Trash and the Recycle Bin (`size_skip`)."""

from __future__ import annotations

import fnmatch
import os
import stat as stat_mod
import threading
import time
from dataclasses import dataclass, field

from .. import folders
from . import links

BUNDLES = (".app", ".photoslibrary", ".photolibrary", ".musiclibrary", ".tvlibrary", ".imovielibrary", ".fcpbundle",
           ".logicx", ".band", ".bundle", ".framework", ".plugin", ".kext", ".rtfd", ".xcarchive", ".lrlibrary",
           ".aplibrary", ".pkg", ".mpkg", ".key", ".numbers", ".pages", ".sparsebundle", ".dvdmedia", ".appex",
           ".prefpane", ".saver", ".qlgenerator", ".mdimporter", ".xcodeproj", ".xcworkspace", ".playground",
           ".docarchive", ".scptd", ".download")
PROGRESS_EVERY_S = 0.4
VERBATIM = chr(92) * 2 + "?" + chr(92)  # Windows' long-path prefix
LONG_AT = 248                           # from here a plain path can fail (the limit is 260, less room for a name)
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # FILE_ATTRIBUTE_OFFLINE, _RECALL_ON_OPEN, _RECALL_ON_DATA_ACCESS


def _long(path: str) -> str:
    """The form Windows takes for a long path. Only for the OS call: rules and names keep the plain path."""
    if os.name != "nt" or len(path) < LONG_AT or path.startswith(VERBATIM):
        return path
    full = os.path.abspath(path)
    return VERBATIM + "UNC" + full[1:] if full.startswith(chr(92) * 2) else VERBATIM + full


def cloud_only(st) -> bool:
    """A file whose content is in the cloud, not on this disk (Windows)."""
    return bool(getattr(st, "st_file_attributes", 0) & CLOUD_ONLY)


def refused(path: str) -> bool:
    """Whether the OS won't list this folder (a profile's old "Application Data" junctions refuse everyone)."""
    try:
        with os.scandir(_long(path)):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def is_bundle(name: str) -> bool:
    return name.lower().endswith(BUNDLES)


@dataclass
class Limits:
    """A walk's limits: Stop (a threading.Event) and a deadline (time.monotonic()). Either may be None."""
    stop: threading.Event | None = None
    deadline: float | None = None

    def hit(self) -> str:
        if self.stop is not None and self.stop.is_set():
            return "stop"
        if self.deadline is not None and time.monotonic() >= self.deadline:
            return "time"
        return ""


NO_LIMITS = Limits()


@dataclass
class Walked:
    """What a walk saw besides its results."""
    unreadable: int = 0          # folders the OS wouldn't let us read
    partial: str = ""            # "", "stop" or "time"
    skipped: set = field(default_factory=set)   # labels of what scope left out ("Library", "AppData")


def _never_file(name: str) -> bool:
    low = name.lower()
    return low in folders.NEVER_NAMES or any(fnmatch.fnmatch(low, g) for g in folders.NEVER_FILES)


def size_skip(home: str, os_name: str = ""):
    """The folders a size scan leaves out (and the label it says for each). Never the root of the scan itself."""
    win = (os_name == "win") if os_name else os.name == "nt"
    h = os.path.normcase(os.path.normpath(home)) if home else ""
    own = {"library": "Library"} if not win else {"appdata": "AppData"}
    trash = {".trash", "$recycle.bin", "system volume information", ".trashes", ".spotlight-v100", ".fseventsd",
             ".documentrevisions-v100"}

    def skip(path: str, name: str) -> str:
        low = name.lower()
        parent = os.path.normcase(os.path.dirname(os.path.normpath(path)))
        if h and parent == h and low in own:
            return own[low]
        if low in trash:
            return "Trash"
        if not win and (path in ("/System", "/Volumes", "/private", "/dev", "/cores") or path == "/Library"):
            return "system"
        if win and low in ("windows", "program files", "program files (x86)", "programdata") and \
                len(os.path.normpath(path).split(os.sep)) == 2:
            return "system"
        return ""

    return skip


# Folders full of other people's code: a search for a name in the home folder doesn't walk into them (live, 21 Dec:
# "where is traxen_be" ran out its time inside node_modules and .venv trees). A search that names one still goes in.
DEPENDENCY_DIRS = ("node_modules", ".git", ".venv", "venv", "__pycache__", ".tox", ".gradle", ".m2", "pods", ".next",
                   ".nuxt", "site-packages", ".cache", ".npm", ".cargo", ".rustup")


def search_skip(home: str, os_name: str = "", pattern: str = ""):
    """What a name search leaves out: the size scan's list (Library, AppData, the Trash, system folders) and the
    dependency folders above, unless the name pattern mentions one. Never the root of the search itself."""
    base = size_skip(home, os_name)
    asked = (pattern or "").lower().strip("*")

    def skip(path: str, name: str) -> str:
        label = base(path, name)
        if label:
            return label
        low = name.lower()
        if low in DEPENDENCY_DIRS and not (asked and (low in asked or asked in low)):
            return "Dependencies"
        return ""

    return skip


def _alloc_posix(st) -> int:
    blocks = getattr(st, "st_blocks", None)
    return int(blocks) * 512 if blocks is not None else int(st.st_size)


_CLUSTER: dict[str, int] = {}


def cluster_round(n: int, cluster: int) -> int:
    """Size on disk for `n` bytes on a volume with `cluster`-byte clusters (Windows' "Size on disk")."""
    if n <= 0 or cluster <= 0:
        return max(0, n)
    return -(-n // cluster) * cluster


def _alloc_win(path: str, st) -> int:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # without it get_last_error() is always 0
    drive = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    if drive not in _CLUSTER:
        spc, bps, free, total = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        ok = k32.GetDiskFreeSpaceW(ctypes.c_wchar_p(drive), ctypes.byref(spc), ctypes.byref(bps), ctypes.byref(free),
                                   ctypes.byref(total))
        _CLUSTER[drive] = int(spc.value) * int(bps.value) if ok else 4096
    high = wintypes.DWORD(0)
    k32.GetCompressedFileSizeW.restype = wintypes.DWORD
    ctypes.set_last_error(0)
    low = k32.GetCompressedFileSizeW(ctypes.c_wchar_p(_long(path)), ctypes.byref(high))
    n = (int(high.value) << 32) + int(low)
    if low == 0xFFFFFFFF and ctypes.get_last_error():
        n = int(st.st_size)
    return cluster_round(n, _CLUSTER[drive])


def allocated(path: str, st) -> int:
    """Bytes the file takes on disk."""
    if cloud_only(st):
        return 0
    if os.name == "nt":  # pragma: no cover - Windows only
        try:
            return _alloc_win(path, st)
        except Exception:
            return cluster_round(int(st.st_size), 4096)
    return _alloc_posix(st)


def _lstat(entry, path: str) -> os.stat_result:
    if os.name == "nt":  # pragma: no cover - DirEntry.stat() has no inode or link count on Windows
        return os.lstat(_long(path))
    return entry.stat(follow_symlinks=False)


def size(root: str, limits: Limits = NO_LIMITS, skip=None, progress=None, on_disk: bool = True) -> dict:
    """A file's or folder's size on disk: {"bytes", "items", "unreadable", "partial", "skipped"}.

    `skip(path, name)` → a label to leave a folder out (size_skip); `progress(bytes_so_far, items)` is called from
    this thread at most every PROGRESS_EVERY_S. `on_disk` False: bytes as the files' own sizes (st_size), for a line
    that has to agree with a card written from those (the caches card)."""
    measure = allocated if on_disk else (lambda _p, s: int(s.st_size))
    w = Walked()
    try:
        st = os.lstat(_long(root))
    except PermissionError:
        return {"bytes": 0, "items": 0, "unreadable": 1, "partial": "", "skipped": []}
    if not stat_mod.S_ISDIR(st.st_mode):
        return {"bytes": measure(root, st), "items": 1, "unreadable": 0, "partial": "", "skipped": []}
    dev = st.st_dev
    seen: set[tuple[int, int]] = set()
    total, items = 0, 0
    top_bundle = is_bundle(os.path.basename(os.path.normpath(root)))
    if top_bundle:
        items = 1
    stack: list[tuple[str, bool]] = [(root, top_bundle)]
    last = time.monotonic()
    while stack:
        why = limits.hit()
        if why:
            w.partial = why
            break
        d, inside = stack.pop()
        try:
            with os.scandir(_long(d)) as it:
                entries = list(it)
        except PermissionError:
            w.unreadable += 1
            continue
        except OSError:
            continue
        for e in entries:
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            child = os.path.join(d, e.name)
            if is_dir:
                label = skip(child, e.name) if skip is not None else ""
                if label:
                    w.skipped.add(label)
                    continue
                if folders.never(child):
                    continue
                if links.is_junction(_long(child)):
                    w.unreadable += refused(child)
                    continue
                try:
                    if e.stat(follow_symlinks=False).st_dev != dev and os.name != "nt":
                        continue  # another volume mounted inside
                except OSError:
                    continue
                b = inside or is_bundle(e.name)
                if b and not inside:
                    items += 1
                stack.append((child, b))
                continue
            if _never_file(e.name):
                continue
            try:
                # The listing's own attributes: asking this needs no handle on a cloud-only file.
                if on_disk and os.name == "nt" and cloud_only(e.stat(follow_symlinks=False)):
                    items += not inside
                    continue
                fst = _lstat(e, child)
            except OSError:
                continue
            if fst.st_nlink > 1 and not stat_mod.S_ISDIR(fst.st_mode):
                key = (fst.st_dev, fst.st_ino)
                if key in seen:
                    continue
                seen.add(key)
            total += measure(child, fst)
            if not inside:
                items += 1
        if progress is not None and time.monotonic() - last >= PROGRESS_EVERY_S:
            last = time.monotonic()
            progress(total, items)
    return {"bytes": total, "items": items, "unreadable": w.unreadable, "partial": w.partial,
            "skipped": sorted(w.skipped)}


def dirs(root: str, limits: Limits = NO_LIMITS, *, prune=None, max_depth: int | None = None, walked: Walked):
    """os.walk's shape — (dirpath, dirnames, filenames) — with limits: before each folder the limits are checked and,
    when hit, the walk ends with walked.partial set. Links are never followed; a bundle is never gone into (it is in
    dirnames, as one item); `prune(path, name)` → a label leaves a folder out (walked.skipped). Unreadable folders
    are counted in walked.unreadable. max_depth: 1 lists root only."""
    stack: list[tuple[str, int]] = [(root, 0)]
    while stack:
        why = limits.hit()
        if why:
            walked.partial = why
            return
        d, depth = stack.pop()
        try:
            with os.scandir(_long(d)) as it:
                entries = list(it)
        except PermissionError:
            walked.unreadable += 1
            continue
        except OSError:
            if d == root:
                raise
            continue
        dirnames, filenames = [], []
        for e in entries:
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            (dirnames if is_dir else filenames).append(e.name)
        kept = []
        for n in dirnames:
            p = os.path.join(d, n)
            label = prune(p, n) if prune is not None else ""
            if label:
                walked.skipped.add(label)
                continue
            kept.append(n)
        yield d, kept, filenames
        if max_depth is not None and depth + 1 >= max_depth:
            continue
        for n in reversed(kept):
            if is_bundle(n):
                continue
            p = os.path.join(d, n)
            if folders.never(p):
                continue
            if links.is_junction(_long(p)):
                walked.unreadable += refused(p)
                continue
            stack.append((p, depth + 1))


DISK_TOP = 10


def disk_report(home: str, os_name: str = "", limits: Limits = NO_LIMITS, on_line=None) -> dict:
    """P5: free space, then each folder directly in home sized on disk (the size scan's scope: ~/Library or AppData
    left out), biggest first, the top DISK_TOP. `on_line(name, bytes, cut)` is called as each folder is counted. The
    limits end it early with what it had. No cache: every ask counts again."""
    from . import system

    free = system.disk(home)
    skip = size_skip(home, os_name)
    rows, skipped, unreadable, partial = [], set(), 0, ""
    with os.scandir(home) as it:
        kids = sorted((e for e in it if e.is_dir(follow_symlinks=False)), key=lambda e: e.name.lower())
    todo = []
    for e in kids:
        label = skip(e.path, e.name)
        if label:
            skipped.add(label)
        elif folders.never(e.path):
            continue
        elif links.is_junction(e.path):
            unreadable += refused(e.path)
        else:
            todo.append(e)
    for e in todo:
        partial = limits.hit()
        if partial:
            break
        out = size(e.path, limits, skip=skip)
        unreadable += out["unreadable"]
        skipped.update(out["skipped"])
        rows.append({"name": e.name, "bytes": out["bytes"], "partial": bool(out["partial"])})
        if on_line is not None:
            on_line(e.name, out["bytes"], bool(out["partial"]))
        if out["partial"]:
            partial = out["partial"]
            break
    rows.sort(key=lambda r: (-r["bytes"], r["name"].lower()))
    return {"free": free["free"], "total": free["total"], "folders": rows[:DISK_TOP], "counted": len(rows),
            "of": len(todo), "unreadable": unreadable, "partial": partial,
            "skipped": sorted(x for x in skipped if x in ("Library", "AppData"))}
