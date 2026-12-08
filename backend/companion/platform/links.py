"""Folder links, Windows junctions included.

A junction is a link to another folder that any user can make, but os.path.islink() says no to it, os.walk() goes
into it and shutil.copytree() copies what it points to. So every walk, copy and move of a folder goes through here:
a junction found inside a folder is seen and never gone into, as a symlinked folder already is. Off Windows there
are no junctions and these behave like the standard ones.
"""

from __future__ import annotations

import os
import shutil
import stat

_JUNCTION = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)  # not OneDrive's reparse tags: those are real files
_VERBATIM = chr(92) * 2 + "?" + chr(92)  # the long-path prefix readlink puts before a target


def is_junction(path) -> bool:
    if _JUNCTION is None:
        return False
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == _JUNCTION
    except OSError:
        return False


def is_link(path) -> bool:
    return os.path.islink(path) or is_junction(path)


def walk(top):
    """os.walk(top) that follows no link found inside it. A junction is listed among the folders, then not entered
    (the caller may prune dirnames itself, as with os.walk)."""
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        yield dirpath, dirnames, filenames
        dirnames[:] = [d for d in dirnames if not is_junction(os.path.join(dirpath, d))]


def _relink(junction: str, at: str) -> None:
    """A junction at `at` pointing where `junction` does. A mounted volume (no drive-letter target) is left out."""
    import _winapi

    target = os.readlink(junction).removeprefix(_VERBATIM)
    if os.path.splitdrive(target)[0].endswith(":"):
        _winapi.CreateJunction(target, at)


def copytree(src, dst) -> None:
    """shutil.copytree(symlinks=True) that copies a junction as a junction, never what it points to."""
    found: list[str] = []

    def junctions(folder, names):
        out = [n for n in names if is_junction(os.path.join(folder, n))]
        found.extend(os.path.join(folder, n) for n in out)
        return out

    shutil.copytree(src, dst, symlinks=True, ignore=junctions)
    for j in found:
        try:
            _relink(j, os.path.join(str(dst), os.path.relpath(j, str(src))))
        except OSError:
            pass  # a link that can't be made again is left out of the copy; what it pointed to is never copied


def move(src, dst) -> None:
    """shutil.move() that, to another drive, takes junctions along as junctions."""
    if os.name != "nt":
        shutil.move(str(src), str(dst))
        return
    try:
        os.rename(src, dst)
        return
    except OSError:
        pass  # another drive (anything else fails again below, with its own error)
    if is_junction(src):
        _relink(str(src), str(dst))
        os.rmdir(src)
    elif os.path.isdir(src) and not os.path.islink(src):
        copytree(src, dst)
        shutil.rmtree(src)  # removes a junction itself, never what it points to
    else:
        shutil.move(str(src), str(dst))
