"""Temp folders for eval and test runs that are always cleaned up (F88).

Each process makes one run folder per prefix directly in the system temp folder
(`tempfile.gettempdir()`): `<prefix>run-<random>`. It holds a `.lock` file, locked for as long as
the process lives. Everything the run needs (per-prompt folders, its data folder, its temp home)
goes inside it. At the end of the run, and again at exit, a pending task-file save is written
(`task_file.flush()`) and then the run folder is deleted.

A crashed run can't delete its folder, so the next run with the same prefix does it: before it makes
its own folder, it deletes every `<prefix>*` folder whose lock it can take, because the process that
held it is gone. A folder whose lock is still held belongs to a run that is still going, and is left.

Every deletion checks the folder first:
- its name starts with the prefix;
- it is a real folder, not a link, and is directly inside the temp folder;
- its resolved path starts with the resolved temp folder and a separator.

`python tests/run_tmp.py --remove-old` does the one-off clean-up of the folders left before this
existed. They have no lock, so it also skips anything changed in the last hour, which might belong
to a run that started before this change. It prints the count per prefix, then deletes.
"""
from __future__ import annotations

import atexit
import os
import shutil
import stat
import sys
import tempfile
import time

PREFIXES = (
    "oculiz-files-eval-",  # tests/files_terminal_harness.py, tests/files_eval.py
    "oculiz-eval-",  # tests/guide_eval.py
    "oculiz-test-data-",  # tests/conftest.py
    "oculiz-test-home-",  # tests/home_guard.py
)
LOCK = ".lock"
OLD_AFTER_S = 3600  # --remove-old: a folder with no lock, untouched this long, is left over

_runs: dict[str, "RunFolder"] = {}


def temp_root() -> str:
    return os.path.realpath(tempfile.gettempdir())


def _lock(fd: int) -> bool:
    """Take an exclusive lock on fd without waiting. False if another process holds it."""
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def is_link(path: str) -> bool:
    """A symlink, or on Windows a folder junction (os.path.islink says no to those)."""
    if os.path.islink(path):
        return True
    try:
        tag = getattr(os.lstat(path), "st_reparse_tag", 0)
    except OSError:
        return False
    return bool(tag) and tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)


def safe_target(path: str, prefix: str, root: str | None = None) -> bool:
    """May `path` be deleted as one of `prefix`'s folders? Name, kind and place are all checked."""
    root = root or temp_root()
    name = os.path.basename(path)
    if prefix not in PREFIXES or not name.startswith(prefix) or name in (".", ".."):
        return False
    if is_link(path) or not os.path.isdir(path):
        return False
    real = os.path.realpath(path)
    return os.path.dirname(real) == root and real.startswith(root + os.sep)


def _candidates(prefix: str, root: str) -> list[str]:
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return [os.path.join(root, n) for n in names if n.startswith(prefix)]


def _abandoned(path: str) -> bool:
    """A run folder whose owner is gone: it has a lock file and the lock can be taken."""
    lock = os.path.join(path, LOCK)
    if not os.path.isfile(lock) or os.path.islink(lock):
        return False
    try:
        fd = os.open(lock, os.O_RDWR)
    except OSError:
        return False
    try:
        return _lock(fd)
    finally:
        os.close(fd)  # closing lets go of the lock again


def _remove(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def sweep(prefix: str, root: str | None = None) -> list[str]:
    """Delete `prefix`'s run folders left by crashed runs. Returns the paths it deleted."""
    root = root or temp_root()
    gone = []
    for p in _candidates(prefix, root):
        if safe_target(p, prefix, root) and _abandoned(p):
            _remove(p)
            gone.append(p)
    return gone


def remove_old(prefix: str, root: str | None = None, dry_run: bool = False, now: float | None = None) -> list[str]:
    """The one-off clean-up: `prefix`'s folders from before run folders existed (no lock, untouched for an
    hour), plus crashed run folders. A run folder whose lock is held is never deleted."""
    root = root or temp_root()
    now = time.time() if now is None else now
    out = []
    for p in _candidates(prefix, root):
        if not safe_target(p, prefix, root):
            continue
        if os.path.exists(os.path.join(p, LOCK)):
            if not _abandoned(p):
                continue
        else:
            try:
                if now - os.stat(p, follow_symlinks=False).st_mtime < OLD_AFTER_S:
                    continue
            except OSError:
                continue
        out.append(p)
    if not dry_run:
        for p in out:
            _remove(p)
    return out


def _flush_task_file() -> None:
    """A pending (debounced) task-file save would write companion-task.json into a deleted folder and
    make it again: the cause of F88. Every pending save (any test's store, not only the current one)
    is written now, before deleting, and its timer cancelled."""
    mod = sys.modules.get("backend.companion.task_file")
    if mod is None:
        return
    import threading

    for t in threading.enumerate():
        saver = getattr(getattr(t, "function", None), "__self__", None)
        if isinstance(t, threading.Timer) and isinstance(saver, mod.Saver):
            try:
                saver.flush()  # cancels the timer, writes where it was going
            except Exception:  # noqa: BLE001 - never fail a clean-up over it
                pass
    # Not task_file.flush(): it writes even with nothing pending, into whatever data folder is set,
    # which may be another run folder that was already deleted.


class RunFolder:
    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        root = temp_root()
        sweep(prefix, root)
        # The temp folder's own form (on macOS /var/..., a link to /private/var/...), as tempfile gives it:
        # what runs saw before, so no test outcome moves (F86, phase 9, compares the home unresolved).
        # The deletion checks resolve it.
        self.path = tempfile.mkdtemp(prefix=prefix + "run-", dir=tempfile.gettempdir())
        self._fd = os.open(os.path.join(self.path, LOCK), os.O_RDWR | os.O_CREAT, 0o600)
        if sys.platform == "win32":
            os.write(self._fd, b"\0")  # msvcrt locks a byte range: there must be a byte
            os.lseek(self._fd, 0, os.SEEK_SET)
        _lock(self._fd)
        self.closed = False
        atexit.register(self.close)

    def mkdtemp(self, prefix: str = "") -> str:
        return tempfile.mkdtemp(prefix=prefix or self.prefix, dir=self.path)

    def close(self) -> None:
        """Write any pending task save, then delete the run folder (idempotent)."""
        if self.closed:
            return
        self.closed = True
        _flush_task_file()
        mod = sys.modules.get("backend.companion.task_file")
        if mod is not None and not _runs_open(self):
            mod._saver = None  # the process is ending: task_file's own atexit flush would make the folder again
        try:
            os.close(self._fd)
        except OSError:
            pass
        if safe_target(self.path, self.prefix):
            _remove(self.path)
        if _runs.get(self.prefix) is self:
            del _runs[self.prefix]


def _runs_open(but: "RunFolder") -> bool:
    """Is a run folder other than `but` still open? (atexit: is this the last one?)"""
    return any(r is not but and not r.closed for r in _runs.values())


def run_folder(prefix: str) -> RunFolder:
    """This process's run folder for `prefix`, made (after a crash clean-up) the first time it's asked for."""
    if prefix not in PREFIXES:
        raise ValueError(f"not an eval or test prefix: {prefix}")
    rf = _runs.get(prefix)
    if rf is None or rf.closed:
        rf = _runs[prefix] = RunFolder(prefix)
    return rf


def mkdtemp(prefix: str, name: str = "") -> str:
    """A folder inside this process's run folder for `prefix`."""
    return run_folder(prefix).mkdtemp(name or prefix)


def _forget_task_saver(path: str) -> None:
    """F115: the process's exit writes the task saver's state (task_file.flush, atexit) to the data folder of that
    moment. Once the run folder that holds the data folder is gone, the saver has nothing left to write: without
    this, a standalone eval's last task landed in the repo's data/ when the run's patches were undone."""
    mod = sys.modules.get("backend.companion.task_file")
    if mod is None or getattr(mod, "_saver", None) is None:
        return
    try:
        target = os.path.realpath(str(mod.path()))
    except Exception:  # noqa: BLE001 - never fail a clean-up over it
        return
    root = os.path.realpath(path)
    if target == root or target.startswith(root + os.sep):
        mod._saver = None


def remove(path: str) -> None:
    """Delete a folder made by mkdtemp, after writing any pending task save into it (F88); then nothing is
    left to write there at exit (F115)."""
    _flush_task_file()
    _forget_task_saver(path)
    shutil.rmtree(path, ignore_errors=True)


def finish(prefix: str) -> None:
    rf = _runs.get(prefix)
    if rf is not None:
        rf.close()


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Delete eval and test temp folders left by earlier runs (F88).")
    ap.add_argument("--remove-old", action="store_true", help="delete them (otherwise: only count)")
    a = ap.parse_args(argv)
    root = temp_root()
    print(f"temp folder: {root}")
    for prefix in PREFIXES:
        found = remove_old(prefix, root, dry_run=True)
        print(f"{prefix}*: {len(found)} to delete")
        if a.remove_old and found:
            for p in found:
                if not (safe_target(p, prefix, root) and os.path.realpath(p).startswith(root + os.sep)):
                    print(f"  skipped (failed the path check): {p}")
                    continue
                _remove(p)
            left = sum(os.path.exists(p) for p in found)
            print(f"{prefix}*: deleted {len(found) - left}, {left} could not be deleted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
