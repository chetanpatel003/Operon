"""Phase 7: the filesystem, for the Files profile (the only module that
lists, reads or changes the user's files).

Portable Python (os, shutil): the same code on macOS and Windows.

Every operation checks its paths again right before it runs
(folders.check: approved folder, real location, never-touch list), so a
symlink swapped in after planning is refused when it matters. Reads and
writes open with O_NOFOLLOW where the OS has it. Nothing ever overwrites:
a name that's taken gets " (2)", " (3)"... Trash is Oculiz's own:
<data dir>/Trash/<task id>/<original path>, so a trashed file can go back
exactly where it was. write_text keeps the old version there first.

Each change returns a journal record (what was done, and the file's size
and modification time after) that undo uses (step e).
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import stat as stat_mod
import sys
import time
from pathlib import Path

from .. import folders
from . import links

LIST_MAX = 500          # entries per list or search call (a summary by kind covers the rest)
READ_MAX = 4000         # characters of one file's text sent to the model
BACKUP_MAX = 20_000_000  # write_text keeps the old version when it's no bigger than this
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

KINDS: dict[str, frozenset[str]] = {
    "image": frozenset("jpg jpeg png gif heic heif webp tif tiff bmp svg raw cr2 nef arw dng".split()),
    "pdf": frozenset({"pdf"}),
    "document": frozenset("doc docx txt rtf md pages odt xls xlsx csv numbers key ppt pptx odp ods epub".split()),
    "installer": frozenset("dmg pkg mpkg exe msi msix appx deb rpm".split()),
    "archive": frozenset("zip tar gz tgz bz2 xz 7z rar".split()),
    "video": frozenset("mp4 mov m4v avi mkv webm".split()),
    "audio": frozenset("mp3 m4a wav aac flac ogg aiff".split()),
}
PLURAL = {"image": "images", "screenshot": "screenshots", "pdf": "PDFs", "document": "documents",
          "installer": "installers", "archive": "archives", "video": "videos", "audio": "audio files",
          "folder": "folders", "app": "apps", "other": "other files"}


class FilesError(Exception):
    """An operation Files didn't do: `code` is refused (not allowed),
    denied (the OS said no), missing, invalid; `message` is for the user."""

    def __init__(self, code: str, message: str, folder: str = "") -> None:
        super().__init__(message)
        self.code, self.message, self.folder = code, message, folder


def kind_of(name: str, is_dir: bool = False) -> str:
    low = name.lower()
    if is_dir:
        return "app" if low.endswith(".app") else "folder"
    ext = low.rsplit(".", 1)[-1] if "." in low else ""
    if ext in KINDS["image"] and (low.startswith("screenshot") or low.startswith("screen shot")):
        return "screenshot"
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return "other"


def age_days(path: str) -> float | None:
    """Days since the path last changed (F68: "older than 30 days"), read only; None when unreadable."""
    import time

    try:
        return (time.time() - os.lstat(path).st_mtime) / 86400
    except OSError:
        return None


def summary_line(counts: dict[str, int]) -> str:
    """ "1,240 images, 310 PDFs" (largest first)."""
    parts = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{n:,} {PLURAL.get(k, k) if n != 1 else k}" for k, n in parts)


def sig(path: str | os.PathLike) -> list[int] | None:
    """[size, mtime_ns] of the path itself (never through a symlink); None if gone."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


# -- checks ------------------------------------------------------------------------------------
def _guard(path: str | os.PathLike, task_id: str, anywhere: bool = False) -> Path:
    """The path, checked right now; FilesError when Files may not touch it.
    `anywhere` (phase 8 reads): any folder but the never-touch list."""
    if anywhere:
        if folders.never(path):
            raise FilesError("refused", "That's somewhere Oculiz never touches.")
        return Path(folders._lexical(path))
    v = folders.check(path, task_id)
    if v.ok:
        return Path(folders._lexical(path))
    if v.reason == "never":
        raise FilesError("refused", "That's somewhere Oculiz never touches.")
    if v.reason == "outside":
        raise FilesError("refused", "That leads outside the folder you allowed, so I left it.")
    raise FilesError("refused", f"I'm not allowed in {folders.label(v.folder)}.", v.folder)


def _os(e: OSError, path) -> FilesError:
    if folders.is_os_denial(e):
        folder = path if os.path.isdir(path) else os.path.dirname(os.fspath(path))
        return FilesError("denied", folders.denied_line(folder), folder)
    if isinstance(e, FileNotFoundError):
        return FilesError("missing", "That file isn't there any more.")
    return FilesError("failed", f"That didn't work ({e.__class__.__name__}).")


def free_name(target: Path) -> Path:
    """target, or "name (2).ext", "name (3).ext"... when it's taken (never overwrite)."""
    if not os.path.lexists(target):
        return target
    stem, suffix = (target.stem, target.suffix) if not target.is_dir() else (target.name, "")
    n = 2
    while True:
        cand = target.with_name(f"{stem} ({n}){suffix}")
        if not os.path.lexists(cand):
            return cand
        n += 1


def _entry(p: os.DirEntry | Path) -> dict:
    st = p.stat(follow_symlinks=False) if isinstance(p, os.DirEntry) else os.lstat(p)
    is_dir = stat_mod.S_ISDIR(st.st_mode)
    return {"name": p.name, "kind": kind_of(p.name, is_dir), "size": 0 if is_dir else st.st_size,
            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "mtime": st.st_mtime, "link": stat_mod.S_ISLNK(st.st_mode)}


def _is_link(entry) -> bool:
    """A symlink or a Windows junction (a "name surrogate"); a OneDrive file's reparse point isn't one."""
    try:
        if entry.is_symlink():
            return True
        return bool(getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) & 0x20000000)
    except OSError:
        return True


# -- read only ---------------------------------------------------------------------------------
def list_dir(folder: str, task_id: str, sort: str = "", reverse: bool = False, limit: int | None = None,
             hidden: bool = True, anywhere: bool = False) -> dict:
    """Up to LIST_MAX entries (folders first, then by name), and counts by kind
    of all. Phase 7.2: `sort` by "size" or "modified" (biggest / newest first;
    `reverse` flips it), `limit` keeps the first N, `hidden` False leaves out
    names starting with a dot (ls without -a)."""
    f = _guard(folder, task_id, anywhere=anywhere)
    try:
        items = list(os.scandir(f))
    except OSError as e:
        raise _os(e, f) from e
    rows, counts = [], {}
    base = folders.normalise(f)
    for it in items:
        if folders.never(it.path, real=None if _is_link(it) else base / it.name):
            continue
        try:
            row = _entry(it)
        except OSError:
            continue
        if not hidden and row["name"].startswith("."):
            continue
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
        rows.append(row)
    if sort in ("size", "modified"):
        key = "size" if sort == "size" else "mtime"
        rows.sort(key=lambda r: (r[key], r["name"].lower()), reverse=not reverse)
    else:
        rows.sort(key=lambda r: (r["kind"] != "folder", r["name"].lower()), reverse=reverse)
    cap = min(LIST_MAX, limit) if limit else LIST_MAX
    return {"folder": str(f), "entries": rows[:cap], "total": len(rows), "counts": counts,
            "truncated": len(rows) > cap}


def stat(path: str, task_id: str, anywhere: bool = False) -> dict:
    p = _guard(path, task_id, anywhere=anywhere)
    try:
        return _entry(p)
    except OSError as e:
        raise _os(e, p) from e


def match_name(name: str, pattern: str) -> bool:
    """A glob (fnmatch: * ? [..]), case-insensitively as macOS and Windows
    file names are; * never matches a leading dot unless the pattern has one."""
    if name.startswith(".") and not pattern.startswith((".", "[.]")):
        return False
    return fnmatch.fnmatchcase(name.lower(), pattern.lower())


def glob(folder: str, pattern: str, task_id: str, anywhere: bool = False) -> list[str]:
    """The paths in `folder` (one level) whose names match `pattern`, sorted;
    the never-touch list left out. Phase 7.2: how a script's * becomes names,
    against the real folder, never a shell."""
    f = _guard(folder, task_id, anywhere=anywhere)
    try:
        names = sorted(e.name for e in os.scandir(f))
    except OSError as e:
        raise _os(e, f) from e
    return [str(f / n) for n in names if match_name(n, pattern) and not folders.never(str(f / n))]


def is_folder(path: str, task_id: str, anywhere: bool = False) -> bool:
    """Whether path is a folder (not a link to one); False if it isn't there."""
    p = _guard(path, task_id, anywhere=anywhere)
    return os.path.isdir(p) and not os.path.islink(p)


def count_files(path: str, task_id: str, cap: int = 10_000) -> int:
    """How many files a change to path affects: 1 for a file, the files
    inside for a folder (counted up to cap)."""
    p = _guard(path, task_id)
    if not os.path.isdir(p) or os.path.islink(p):
        return 1
    n = 0
    for _dirpath, _dirnames, filenames in links.walk(p):
        n += len(filenames)
        if n >= cap:
            return cap
    return max(n, 1)


SORT_MAX = 50_000  # a sorted search (10 biggest files) sorts at most this many matches


def app_lock_file(name: str) -> bool:
    """Office's owner file: while a document is open, Word, Excel and PowerPoint keep a hidden "~$name" next to it
    (Windows and Mac). It is the app's, never the user's document, so a search never offers it (live, 19 Dec: "open
    the EV deck test presentation" asked which of the deck and its ~$ file)."""
    return name.startswith("~$")


def search(folder: str, task_id: str, *, name: str = "", kind: str = "", newer_days: float | None = None,
           older_days: float | None = None, min_size: int | None = None, max_size: int | None = None,
           recursive: bool = True, type: str = "f", max_depth: int | None = None, sort: str = "",
           reverse: bool = False, limit: int | None = None, anywhere: bool = False, time_of: str = "modified",
           loose: bool = False, limits=None, prune=None, spotlight: bool = False) -> dict:
    """Files under folder that match every filter given: a name glob
    ("*invoice*"), a kind, modified within/before N days, a size range.
    Phase 7.2: `type` "d" matches folders instead of files ("" both),
    `max_depth` limits how deep (1: this folder only), `sort`/`limit` as
    list_dir. Phase 8: `time_of` "accessed" applies the day filters to when each file was last opened.
    Step 10 (`loose`, the terminal's finds): when the name glob matches nothing here, the name is tried once more
    loosely (backend/companion/names.py: case, plurals, extension optional, stems), so "*reports.pdf" finds
    Report.pdf; with an extension in the pattern, loose matches that have it are kept when there are any. The
    result then says "loose": True. Every other filter applies as given."""
    args = dict(name=name, kind=kind, newer_days=newer_days, older_days=older_days, min_size=min_size,
                max_size=max_size, recursive=recursive, type=type, max_depth=max_depth, sort=sort, reverse=reverse,
                limit=limit, anywhere=anywhere, time_of=time_of, limits=limits, prune=prune, spotlight=spotlight)
    out = _search(folder, task_id, **args)
    if not loose or not name or out["total"] or out.get("partial"):
        return out
    from .. import names as names_mod

    terms, ext = names_mod.pattern_terms(name)
    if not terms:
        return out
    loose_out = _search(folder, task_id, **{**args, "name": "", "spotlight": False}, match=lambda n: names_mod.loose_match(n, terms))
    if ext:
        same = [r for r in loose_out["entries"] if r["name"].lower().endswith("." + ext)]
        if same:
            loose_out = {**loose_out, "entries": same, "total": len(same),
                         "counts": {k: sum(1 for r in same if r["kind"] == k) for k in {r["kind"] for r in same}},
                         "truncated": False}
    if loose_out["total"]:
        loose_out["loose"] = True
        return loose_out
    return out


def _search(folder: str, task_id: str, *, name: str = "", kind: str = "", newer_days: float | None = None,
            older_days: float | None = None, min_size: int | None = None, max_size: int | None = None,
            recursive: bool = True, type: str = "f", max_depth: int | None = None, sort: str = "",
            reverse: bool = False, limit: int | None = None, anywhere: bool = False, time_of: str = "modified",
            match=None, limits=None, prune=None, spotlight: bool = False) -> dict:
    from . import walk

    f = _guard(folder, task_id, anywhere=anywhere)
    now = time.time()
    rows, counts, total = [], {}, 0
    walked = walk.Walked()
    try:
        if max_depth is not None and max_depth <= 1:
            recursive = False
        def take(p: str, n: str) -> bool:
            """One candidate: counted and kept when it matches every filter. The name is checked before the stat:
            a walk of a home folder calls this for every file on the disk (live, 21 Dec: it ran out of time)."""
            nonlocal total
            if folders.never(p) or app_lock_file(n):
                return False
            if name and not fnmatch.fnmatch(n.lower(), name.lower()):
                return False
            if match is not None and not match(n):
                return False
            try:
                row = _entry(Path(p))
            except OSError:
                return False
            if kind and row["kind"] != kind and not (kind == "image" and row["kind"] == "screenshot"):
                return False
            when = os.lstat(p).st_atime if time_of == "accessed" else row["mtime"]
            age = (now - when) / 86400
            if newer_days is not None and age > newer_days:
                return False
            if older_days is not None and age < older_days:
                return False
            if min_size is not None and row["size"] < min_size:
                return False
            if max_size is not None and row["size"] > max_size:
                return False
            row["name"] = os.path.relpath(p, f)
            total += 1
            counts[row["kind"]] = counts.get(row["kind"], 0) + 1
            if len(rows) < (SORT_MAX if sort else LIST_MAX):
                rows.append(row)
            return True

        via = ""
        if spotlight and recursive and name and max_depth is None:
            via = _from_spotlight(f, name, type, prune, walked, take)
        if via:
            walker = []  # the index answered: nothing to walk
        elif recursive:
            # F102: the limits are checked at each folder; links never followed; bundles are one item.
            walker = walk.dirs(str(f), limits or walk.NO_LIMITS, prune=prune, walked=walked)
        else:
            here = list(os.scandir(f))
            walker = [(str(f), [], [e.name for e in here if not e.is_dir(follow_symlinks=False)],
                       [e.name for e in here if e.is_dir(follow_symlinks=False)])]
        for step in walker:
            dirpath, dirnames, filenames = step[0], step[1], step[2]
            flat_dirs = step[3] if len(step) > 3 else []
            dirnames[:] = [d for d in dirnames if not folders.never(os.path.join(dirpath, d))]
            depth = 0 if os.path.normpath(dirpath) == os.path.normpath(str(f)) else \
                os.path.relpath(dirpath, f).count(os.sep) + 1
            if max_depth is not None and depth + 1 >= max_depth:
                dirnames_kept = list(dirnames)
                dirnames[:] = []  # don't go deeper
            else:
                dirnames_kept = list(dirnames)
            names = {"f": filenames, "d": dirnames_kept + flat_dirs, "": filenames + dirnames_kept + flat_dirs}.get(
                type, filenames)
            for n in names:
                take(os.path.join(dirpath, n), n)
    except OSError as e:
        raise _os(e, f) from e
    if sort in ("size", "modified"):
        key = "size" if sort == "size" else "mtime"
        rows.sort(key=lambda r: (r[key], r["name"].lower()), reverse=not reverse)
    else:
        rows.sort(key=lambda r: r["name"].lower())  # the same order every time, whatever the disk's
    rows = rows[:min(LIST_MAX, limit) if limit else LIST_MAX]
    out = {"folder": str(f), "entries": rows, "total": total, "counts": counts, "truncated": total > len(rows),
           "unreadable": walked.unreadable, "partial": walked.partial, "skipped": sorted(walked.skipped)}
    if via:
        out["via"] = via
    return out


def _mdfind(folder: str, literal: str) -> list[str] | None:
    """Paths Spotlight has for a name inside folder (macOS), or None when it can't say: another system, Spotlight off,
    a failure. Never under pytest (a test that wants it replaces this function)."""
    if sys.platform != "darwin" or "PYTEST_CURRENT_TEST" in os.environ:
        return None
    from . import proc

    try:
        r = proc.run(["/usr/bin/mdfind", "-onlyin", folder, "-name", literal], timeout=15)
    except FilesError:
        return None
    if r.returncode != 0:
        return None
    return [ln for ln in r.stdout.splitlines() if ln.startswith("/")]


def _from_spotlight(f: Path, name: str, type: str, prune, walked, take) -> str:
    """A plain-name search answered from Spotlight's index, which finds it in under a second where a walk of the
    home folder takes minutes (live, 21 Dec: "where is traxen_be"). Results go through the same filters as a walk
    (take), leave out what a walk leaves out (prune: Library, dependency folders), and never include the inside of a
    bundle. Returns "spotlight" when it found something, else "" and the caller walks."""
    from . import walk

    literal = name.strip("*")
    both_ends = name.startswith("*") and name.endswith("*")
    if not literal or re.search(r"[*?\[]", literal) or literal.startswith(".") or not (both_ends or name == literal):
        return ""  # "*lit*" or a bare name only: "*.py" and "a*b" mean something Spotlight's -name doesn't
    paths = _mdfind(str(f), literal)
    if not paths:
        return ""
    root = os.path.normpath(str(f))
    kept = 0
    for p in sorted(set(paths)):
        rel = os.path.relpath(p, root)
        if rel.startswith("..") or os.path.isabs(rel):
            continue
        parts = rel.split(os.sep)
        here, skip = root, False
        for part in parts[:-1]:
            here = os.path.join(here, part)
            label = prune(here, part) if prune is not None else ""
            if label:
                walked.skipped.add(label)
                skip = True
                break
            if walk.is_bundle(part):
                skip = True
                break
        if skip:
            continue
        try:
            is_dir = os.path.isdir(p) and not os.path.islink(p)
        except OSError:
            continue
        if (type == "f" and is_dir) or (type == "d" and not is_dir):
            continue
        if take(p, parts[-1]):
            kept += 1
    return "spotlight" if kept else ""


def size(path: str, task_id: str, anywhere: bool = False, *, limits=None, skip=None, progress=None,
         on_disk: bool = True) -> dict:
    """A file's or a folder's size on disk (du -s; F102: allocated size, hard links once, a bundle one item),
    never following links, skipping the never-touch list. `limits` (walk.Limits) end it early with what it had
    ("partial": "stop" or "time"); `skip(path, name)` leaves folders out (walk.size_skip: ~/Library, AppData, the
    Trash); folders it can't read are counted ("unreadable")."""
    from . import walk

    p = _guard(path, task_id, anywhere=anywhere)
    try:
        os.lstat(p)
    except OSError as e:
        raise _os(e, p) from e
    out = walk.size(str(p), limits or walk.NO_LIMITS, skip=skip, progress=progress, on_disk=on_disk)
    return {"path": str(p), "bytes": out["bytes"], "files": out["items"], "unreadable": out["unreadable"],
            "partial": out["partial"], "skipped": out["skipped"]}


def read_text(path: str, task_id: str, cap: int = READ_MAX, anywhere: bool = False) -> str:
    """The file's text, at most `cap` characters; never through a symlink."""
    p = _guard(path, task_id, anywhere=anywhere)
    try:
        fd = os.open(p, os.O_RDONLY | _NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(cap * 4)
    except OSError as e:
        raise _os(e, p) from e
    return raw.decode("utf-8", errors="replace")[:cap]


# -- changes (each returns a journal record) -----------------------------------------------------
def _dest(src: Path, folder: str, task_id: str) -> Path:
    """Where src goes in the destination folder (move and copy always take a folder)."""
    d = Path(folders._lexical(folder)) / src.name
    _guard(d.parent, task_id)
    return d


def move(src: str, dst: str, task_id: str) -> dict:
    """Move src into the folder dst (made if missing); a taken name gets " (2)"."""
    s = _guard(src, task_id)
    if not os.path.lexists(s):
        raise FilesError("missing", "That file isn't there any more.")
    d = _dest(s, dst, task_id)
    try:
        made = _make_parents(d, task_id)
        d = free_name(d)
        _guard(s, task_id)  # once more, right before
        _guard(d.parent, task_id)
        links.move(s, d) if not _same_device(s, d.parent) else os.rename(s, d)
    except OSError as e:
        raise _os(e, s) from e
    return {"op": "move", "from": str(s), "to": str(d), "made": made, "after": sig(d)}


def _make_parents(d: Path, task_id: str) -> list[str]:
    """Make d's missing parent folders, each checked first; the ones made (for undo)."""
    parent, missing = d.parent, []
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    made = []
    for m in reversed(missing):
        _guard(m, task_id)
        os.mkdir(m)
        made.append(str(m))
    return made


def _same_device(a: Path, b: Path) -> bool:
    try:
        return os.lstat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def rename(src: str, new_name: str, task_id: str) -> dict:
    if not new_name or "/" in new_name or "\\" in new_name or new_name in (".", ".."):
        raise FilesError("invalid", "That isn't a file name.")
    s = _guard(src, task_id)
    d = free_name(s.with_name(new_name))
    _guard(d, task_id)
    try:
        _guard(s, task_id)
        os.rename(s, d)
    except OSError as e:
        raise _os(e, s) from e
    return {"op": "rename", "from": str(s), "to": str(d), "after": sig(d)}


def copy(src: str, dst: str, task_id: str) -> dict:
    s = _guard(src, task_id)
    d = _dest(s, dst, task_id)
    try:
        made = _make_parents(d, task_id)
        d = free_name(d)
        _guard(s, task_id)
        if os.path.isdir(s) and not os.path.islink(s):
            links.copytree(s, d)
        else:
            shutil.copy2(s, d, follow_symlinks=False)
    except OSError as e:
        raise _os(e, s) from e
    return {"op": "copy", "to": str(d), "made": made, "after": sig(d)}


def make_folder(path: str, task_id: str) -> dict:
    p = Path(folders._lexical(path))
    _guard(p.parent, task_id)
    if os.path.isdir(p):
        return {"op": "make_folder", "path": str(p), "existed": True}
    p = free_name(p)
    try:
        os.mkdir(p)
    except OSError as e:
        raise _os(e, p) from e
    return {"op": "make_folder", "path": str(p), "existed": False}


def trash_root(task_id: str = "") -> Path:
    from ...paths import data_dir

    root = data_dir() / "Trash"
    return root / task_id if task_id else root


def _in_trash(p: Path, task_id: str) -> Path:
    rel = Path(*p.parts[1:]) if p.is_absolute() else p  # the original path, under the task's trash
    return trash_root(task_id or "no-task") / rel


def trash(path: str, task_id: str) -> dict:
    s = _guard(path, task_id)
    if not os.path.lexists(s):
        raise FilesError("missing", "That file isn't there any more.")
    d = free_name(_in_trash(s, task_id))
    try:
        d.parent.mkdir(parents=True, exist_ok=True)
        from ..terminal import trash as trash_mod

        trash_mod.stamp(trash_root(task_id or "no-task"))  # F81: when this task's trash began (the 30-day card)
        _guard(s, task_id)
        links.move(s, d)
    except OSError as e:
        raise _os(e, s) from e
    return {"op": "trash", "from": str(s), "to": str(d), "after": sig(d)}


def touch(path: str, task_id: str) -> dict:
    """A new empty file (touch on an existing file changes nothing: no record)."""
    p = _guard(path, task_id)
    if os.path.lexists(p):
        return {"op": "none", "path": str(p), "existed": True}
    try:
        made = _make_parents(p, task_id)
        _guard(p, task_id)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644)
        os.close(fd)
    except OSError as e:
        raise _os(e, p) from e
    return {"op": "create", "to": str(p), "made": made, "after": sig(p)}


ZIP_MAX_FILES = 10_000
UNZIP_MAX_BYTES = 4_000_000_000


def zip_paths(srcs: list[str], out: str, task_id: str) -> dict:
    """A new zip of the files and folders given (never overwrites: a taken name gets " (2)").
    Reads come from anywhere Files may read; the zip goes where Files may change."""
    import zipfile

    o = free_name(_guard(out, task_id))
    items: list[tuple[Path, str]] = []
    for src in srcs:
        s = _guard(src, task_id, anywhere=True)
        if not os.path.lexists(s):
            raise FilesError("missing", "That file isn't there any more.")
        if os.path.isdir(s) and not os.path.islink(s):
            for dirpath, dirnames, filenames in links.walk(s):
                dirnames[:] = [d for d in dirnames if not folders.never(os.path.join(dirpath, d))]
                for n in filenames:
                    q = Path(dirpath) / n
                    if folders.never(q) or os.path.islink(q):
                        continue
                    items.append((q, str(Path(s.name) / q.relative_to(s))))
        elif not os.path.islink(s):
            items.append((s, s.name))
        if len(items) > ZIP_MAX_FILES:
            raise FilesError("failed", f"That's more than {ZIP_MAX_FILES:,} files to zip.")
    try:
        made = _make_parents(o, task_id)
        _guard(o, task_id)
        with zipfile.ZipFile(o, "x", zipfile.ZIP_DEFLATED) as z:
            for q, arc in items:
                z.write(q, arc)
    except OSError as e:
        raise _os(e, o) from e
    return {"op": "create", "to": str(o), "made": made, "after": sig(o), "count": len(items)}


def unzip(path: str, dest: str | None, task_id: str) -> dict:
    """Unzip into a new folder named after the archive, inside dest (or the archive's folder). Entries that would
    land outside it (.., absolute paths, links) are refused; nothing is overwritten."""
    import zipfile

    z = _guard(path, task_id, anywhere=True)
    if dest and (not os.path.lexists(folders._lexical(dest)) or (os.path.isdir(folders._lexical(dest))
                                                                and not os.listdir(folders._lexical(dest)))):
        target = _guard(Path(folders._lexical(dest)), task_id)  # unzip -d NEW: right there, as unzip does
    else:
        parent = Path(folders._lexical(dest)) if dest else z.parent
        target = free_name(_guard(parent / z.stem, task_id))
    try:
        with zipfile.ZipFile(z) as zf:
            infos = zf.infolist()
            if sum(i.file_size for i in infos) > UNZIP_MAX_BYTES:
                raise FilesError("failed", "That archive unpacks to more than 4 GB, so I left it.")
            for i in infos:
                name = i.filename.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts or (i.external_attr >> 16) & 0o170000 == 0o120000:
                    raise FilesError("refused", "That archive has a file that would land outside its folder, so I "
                                                "left it.")
            made = _make_parents(target / "x", task_id)
            _guard(target, task_id)
            count = 0
            for i in infos:
                out = target / i.filename
                if folders.never(out):
                    continue
                if i.is_dir():
                    out.mkdir(parents=True, exist_ok=True)
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(i) as src, open(out, "xb") as dst:
                    shutil.copyfileobj(src, dst)
                count += 1
    except zipfile.BadZipFile as e:
        raise FilesError("failed", "That isn't a zip file I can open.") from e
    except OSError as e:
        raise _os(e, target) from e
    made = [m for m in made if m != str(target)]
    return {"op": "create", "to": str(target), "made": made, "after": sig(target), "count": count}


def needs_backup_skip(path: str) -> bool:
    """A write_text that would overwrite a file too big to keep a copy of
    (irreversible: it always asks)."""
    try:
        st = os.lstat(folders._lexical(path))
    except OSError:
        return False
    return stat_mod.S_ISREG(st.st_mode) and st.st_size > BACKUP_MAX


def write_text(path: str, text: str, task_id: str) -> dict:
    """Write text to path; the old version (if any) is kept first, for undo."""
    p = _guard(path, task_id)
    backup = None
    try:
        if os.path.lexists(p):
            if os.path.islink(p) or not os.path.isfile(p):
                raise FilesError("refused", "That isn't a plain file, so I left it.")
            if os.path.getsize(p) <= BACKUP_MAX:
                b = free_name(_in_trash(p, task_id).with_name(p.name + ".before"))
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, b, follow_symlinks=False)
                backup = str(b)
        _guard(p, task_id)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NOFOLLOW, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    except OSError as e:
        raise _os(e, p) from e
    return {"op": "write", "path": str(p), "backup": backup, "after": sig(p)}


def write_bytes(path: str, data: bytes, task_id: str) -> dict:
    """write_text for a document or workbook: the old version (if any) is kept first, for undo."""
    p = _guard(path, task_id)
    backup = None
    try:
        if os.path.lexists(p):
            if os.path.islink(p) or not os.path.isfile(p):
                raise FilesError("refused", "That isn't a plain file, so I left it.")
            if os.path.getsize(p) > BACKUP_MAX:
                raise FilesError("refused", f"{p.name} is too big for me to change safely.")
            b = free_name(_in_trash(p, task_id).with_name(p.name + ".before"))
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, b, follow_symlinks=False)
            backup = str(b)
        _guard(p, task_id)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NOFOLLOW | getattr(os, "O_BINARY", 0), 0o644)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except OSError as e:
        if os.name == "nt" and isinstance(e, PermissionError):  # Excel and Word lock the files they have open
            raise FilesError("failed", f"{p.name} is open in another program. Close it and ask me again.") from e
        raise _os(e, p) from e
    return {"op": "write", "path": str(p), "backup": backup, "after": sig(p)}


def empty_trash(task_id: str = "") -> dict:
    """Delete what Files put in its trash (one task's, or all): irreversible."""
    root = trash_root(task_id)
    count = sum(len([f for f in fs if f != ".oculiz-trashed"]) for _, _, fs in links.walk(root)) if root.exists() else 0
    shutil.rmtree(root, ignore_errors=True)
    return {"op": "empty_trash", "count": count}


# -- undo (step e) -------------------------------------------------------------------------------
def _from_trash(p: str, task_id: str) -> Path | None:
    """A path inside this task's trash, and not a link; None otherwise."""
    root = os.path.realpath(trash_root(task_id or "no-task"))
    q = Path(p)
    if os.path.islink(q) or not os.path.lexists(q):
        return None
    real = os.path.realpath(q)
    try:
        return q if os.path.commonpath([real, root]) == root else None
    except ValueError:
        return None


def _put_back(src: Path, dest: str, task_id: str, made: list[str] | None = None) -> bool:
    """Move src back to dest (its original path), checked right before. False if dest is taken."""
    d = _guard(dest, task_id)
    if os.path.lexists(d):
        return False
    parent = d.parent
    missing = []
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for m in reversed(missing):
        _guard(m, task_id)
        os.mkdir(m)
    _guard(d.parent, task_id)
    links.move(src, d)
    return True


def _rm_empty(paths, task_id: str) -> None:
    for m in reversed(list(paths or [])):
        try:
            _guard(m, task_id)
            os.rmdir(m)  # only when empty
        except (OSError, FilesError):
            pass


def undo(journal: list[dict], task_id: str) -> dict:
    """Take back a Files task's changes, newest first. A file changed since
    (its size or modification time differ from the journal) is skipped, and
    so is one whose original place is taken. Returns the counts only."""
    restored = skipped = 0
    flat: list[dict] = []
    for j in journal or []:  # phase 8: one step that made several records (clearing caches) undoes each
        flat += list(j.get("items") or []) if j.get("op") == "batch" else [j]
    for j in reversed(flat):
        op = j.get("op")
        try:
            if op in ("move", "rename"):
                src = _guard(j["to"], task_id)
                if sig(src) != j.get("after") or not _put_back(src, j["from"], task_id):
                    skipped += 1
                    continue
                _rm_empty(j.get("made"), task_id)
            elif op == "trash":
                src = _from_trash(j["to"], task_id)
                if src is None or sig(src) != j.get("after") or not _put_back(src, j["from"], task_id):
                    skipped += 1
                    continue
            elif op == "made_file":  # phase 9: a screenshot; undo moves it to Oculiz's trash
                p = _guard(j["to"], task_id)
                if sig(p) != j.get("after"):
                    skipped += 1
                    continue
                trash(str(p), task_id)
            elif op in ("copy", "create"):  # create (phase 8): a new file or folder Oculiz made (touch, zip, unzip…)
                p = _guard(j["to"], task_id)
                if sig(p) != j.get("after"):
                    skipped += 1
                    continue
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.unlink(p)
                _rm_empty(j.get("made"), task_id)
            elif op == "make_folder":
                if j.get("existed"):
                    continue
                p = _guard(j["path"], task_id)
                try:
                    os.rmdir(p)
                except OSError:
                    continue  # something's still in it (a file skipped above, or one added since): left
            elif op == "write":
                p = _guard(j["path"], task_id)
                if os.path.islink(p) or sig(p) != j.get("after"):
                    skipped += 1
                    continue
                b = j.get("backup")
                if b:
                    bk = _from_trash(b, task_id)
                    if bk is None:
                        skipped += 1
                        continue
                    with open(bk, "rb") as fh:
                        old = fh.read()
                    _guard(p, task_id)
                    fd = os.open(p, os.O_WRONLY | os.O_TRUNC | _NOFOLLOW)
                    with os.fdopen(fd, "wb") as out:
                        out.write(old)
                    os.unlink(bk)
                else:
                    os.unlink(p)  # it was a new file
            elif op == "reopen_tab":  # PR G: a tab or window Oculiz closed: the browser reopens it (cmd+shift+t)
                from . import browser_tabs

                if not browser_tabs.reopen(str(j.get("bundle") or ""), int(j.get("pid") or 0)):
                    skipped += 1
                    continue
            elif op == "live":  # a change made in Excel or Word: taken back there
                from . import office

                _guard(j["path"], task_id)
                if not office.undo(j):
                    skipped += 1
                    continue
            elif op in ("app_trash", "run_key", "startup_file", "default_app", "cache_trash"):
                # Phase 8, P3/P4: put back what lives outside the user's folders (its own module checks where)
                from . import apps, system

                fn = {"app_trash": apps.restore_app, "run_key": apps.restore_startup,
                      "startup_file": apps.restore_startup, "default_app": apps.restore_default,
                      "cache_trash": system.restore_cache}[op]
                if not fn(j):
                    skipped += 1
                    continue
            else:
                continue
            restored += 1
        except (OSError, FilesError, KeyError):
            skipped += 1
    return {"restored": restored, "skipped": skipped}
