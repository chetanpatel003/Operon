"""P8: media keys, a screenshot, the clipboard, ejecting a drive and printing.
Programs only through proc.py; synthetic input stays in the Rust shell (media
control asks the Music app on macOS and sends an app-command message on
Windows)."""

from __future__ import annotations

import datetime
import os
import re
import time

from ... import testclock
from . import files as F
from . import proc
from .files import FilesError

COPY_TEXT_MAX = 4000
EJECT_WAIT_S = 10.0
PRINTABLE = ("pdf", "image", "screenshot", "document")
_MAC_MEDIA = {"play_pause": "playpause", "next": "next track"}
_WIN_APPCOMMAND = {"play_pause": 14, "next": 11, "previous": 12}  # APPCOMMAND_MEDIA_PLAY_PAUSE, _NEXTTRACK, _PREVIOUSTRACK
# Part F (fix/media-previous): the previous track goes to the first running player, Spotify then Music
_MAC_PREVIOUS = ('if application "Spotify" is running then\ntell application "Spotify" to previous track\nreturn "ok"\n'
                 'end if\nif application "Music" is running then\ntell application "Music" to previous track\n'
                 'return "ok"\nend if\nreturn "closed"')


# -- media control -----------------------------------------------------------------------------------------------------
def _media(action: str, os_name: str) -> bool:
    """True when something was told; False when there's nothing to tell (Music isn't open)."""
    if os_name == "win":
        import ctypes

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        ctypes.windll.user32.SendMessageTimeoutW(hwnd, 0x0319, hwnd, _WIN_APPCOMMAND[action] << 16, 0x0002, 2000, None)
        return True
    from . import recipes

    try:
        out = recipes._osa(_MAC_PREVIOUS if action == "previous" else
                           'if application "Music" is running then\ntell application "Music" to '
                           f'{_MAC_MEDIA[action]}\nreturn "ok"\nend if\nreturn "closed"')
    except recipes.RecipeError as e:
        raise FilesError("failed", e.message) from e
    return out == "ok"


def media(action: str, os_name: str = "mac") -> dict:
    return {"op": "none", "told": _media(action, os_name)}

# PR D1: after "play X on spotify" opens a track in the Spotify app. Mac only (Windows has no state to read, so no key
# is sent there). Read: is that track loaded, and is it playing? Play (the media key's job) only when it is OUR track
# and paused: a key on any other loaded track would resume the wrong song.
_SPOTIFY_STATE = ('if application "Spotify" is running then\ntell application "Spotify"\n'
                  'return (player state as string) & " " & (id of current track as string)\nend tell\nend if\n'
                  'return "closed"')


def spotify_state(os_name: str = "mac") -> tuple[str, str] | None:
    """(playing | paused | stopped, the loaded track's spotify: id), or None (not running, Windows, no answer)."""
    if os_name == "win":
        return None
    from . import recipes

    try:
        out = recipes._osa(_SPOTIFY_STATE, timeout=5.0)
    except recipes.RecipeError:
        return None
    parts = (out or "").split()
    if len(parts) != 2 or parts[0] not in ("playing", "paused", "stopped"):
        return None
    return parts[0], parts[1]


def spotify_pause(os_name: str = "mac") -> bool:
    """"Undo that" after the play key: pause Spotify. Mac only."""
    if os_name == "win":
        return False
    from . import recipes

    try:
        return recipes._osa('tell application "Spotify" to pause\nreturn "ok"', timeout=5.0) == "ok"
    except recipes.RecipeError:
        return False


def spotify_play(os_name: str = "mac") -> bool:
    """The play key for Spotify (play, not a toggle). Mac only."""
    if os_name == "win":
        return False
    from . import recipes

    try:
        return recipes._osa('tell application "Spotify" to play\nreturn "ok"', timeout=5.0) == "ok"
    except recipes.RecipeError:
        return False


# -- screenshot --------------------------------------------------------------------------------------------------------
def _front_window_id() -> int:
    from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
                        kCGWindowListOptionOnScreenOnly)

    for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements,
                                        kCGNullWindowID) or []:
        if w.get("kCGWindowLayer") == 0 and "oculiz" not in str(w.get("kCGWindowOwnerName", "")).lower():
            return int(w.get("kCGWindowNumber"))
    return 0


def _win_capture(path: str, window: bool) -> None:
    from PIL import ImageGrab

    box = None
    if window:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(rect))
        box = (rect.left, rect.top, rect.right, rect.bottom)
    ImageGrab.grab(bbox=box, all_screens=True).save(path, "PNG")


def screenshot_name() -> str:
    now = datetime.datetime.fromtimestamp(testclock.now())
    return f"Screenshot {now:%Y-%m-%d at %H.%M.%S}.png"


def screenshot(dest: str, target: str, task_id: str, os_name: str = "mac") -> dict:
    out = F.free_name(F._guard(dest, task_id) / screenshot_name())
    F._guard(out, task_id)
    window = target == "window"
    if os_name == "win":
        try:
            _win_capture(str(out), window)
        except OSError as e:
            raise FilesError("failed", "I couldn't take the screenshot.") from e
    else:
        from ..terminal import programs

        argv = [programs.path("screencapture"), "-x"]
        if window:
            wid = _front_window_id()
            if not wid:
                raise FilesError("missing", "I don't see a window to capture.")
            argv += ["-o", f"-l{wid}"]
        proc.run([*argv, str(out)], timeout=20)
    if not os.path.exists(out):
        raise FilesError("failed", "I couldn't take the screenshot. Oculiz may need Screen Recording permission.")
    return {"op": "made_file", "to": str(out), "after": F.sig(out), "name": out.name}


# -- the clipboard -----------------------------------------------------------------------------------------------------
def _set_clipboard(text: str, os_name: str) -> bool:
    if os_name == "win":
        from .win import WindowsPlatform

        return bool(WindowsPlatform().set_clipboard(text))
    from .. import macos

    return macos.set_clipboard(text)


def copy_path(path: str, task_id: str, os_name: str = "mac") -> dict:
    p = F._guard(path, task_id, anywhere=True)
    if not os.path.lexists(p):
        raise FilesError("missing", f"I can't find {os.path.basename(path)}.")
    if not _set_clipboard(str(p), os_name):
        raise FilesError("failed", "I couldn't use the clipboard.")
    return {"op": "none", "name": p.name}


def copy_text(path: str, task_id: str, os_name: str = "mac") -> dict:
    """A short text file's words onto the clipboard. They go nowhere else."""
    p = F._guard(path, task_id, anywhere=True)
    text = F.read_text(path, task_id, cap=COPY_TEXT_MAX + 1, anywhere=True)
    if len(text) > COPY_TEXT_MAX:
        raise FilesError("refused", "That file is too long to copy this way: open it instead.")
    if not _set_clipboard(text, os_name):
        raise FilesError("failed", "I couldn't use the clipboard.")
    return {"op": "none", "name": p.name}


# -- eject -------------------------------------------------------------------------------------------------------------
def drives(os_name: str = "mac") -> dict[str, str]:
    """External drives by name -> where each is mounted."""
    if os_name == "win":
        return _win_drives()
    from .health import external_drives

    return {n: f"/Volumes/{n}" for n in external_drives()}


def _win_drives() -> dict[str, str]:
    import ctypes

    import psutil

    out = {}
    for part in psutil.disk_partitions():
        if "removable" not in part.opts:
            continue
        label = ctypes.create_unicode_buffer(261)
        ctypes.windll.kernel32.GetVolumeInformationW(part.mountpoint, label, 261, None, None, None, None, 0)
        out[label.value or part.mountpoint] = part.mountpoint
    return out


def find_drive(name: str, os_name: str = "mac") -> tuple[str, str]:
    """The one external drive the words mean, or a plain error. An internal disk is never listed."""
    have = drives(os_name)
    want = re.sub(r"\b(?:my|the|drive|disk|usb|stick|volume)\b", " ", (name or "").lower()).strip()
    exact = [n for n in have if n.lower() == (name or "").lower()]
    hits = exact or [n for n in have if want and want in n.lower()] or ([] if want else list(have))
    if len(hits) == 1:
        return hits[0], have[hits[0]]
    if not have:
        raise FilesError("missing", "I don't see an external drive to eject.")
    raise FilesError("missing", f"Which drive? I see {', '.join(have)}.")


def _holders(mount: str, os_name: str) -> list[str]:
    """The apps with a file open on the drive."""
    if os_name == "win":
        import psutil

        names = set()
        for p in psutil.process_iter(["name"]):
            try:
                if any(f.path.lower().startswith(mount.lower()) for f in p.open_files()):
                    names.add(str(p.info["name"]).removesuffix(".exe"))
            except (psutil.Error, OSError):
                continue
        return sorted(names)
    from ..terminal import programs

    out = proc.run([programs.path("lsof"), "-Fc", "+f", "--", mount], timeout=20).stdout
    return sorted({ln[1:] for ln in out.splitlines() if ln.startswith("c") and len(ln) > 1})


def _win_eject(mount: str) -> None:
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    shell = proc.com_object("Shell.Application", dynamic=True)
    shell.NameSpace(17).ParseName(mount).InvokeVerb("Eject")


def eject(name: str, os_name: str = "mac") -> dict:
    found, mount = find_drive(name, os_name)
    busy = _holders(mount, os_name)
    if busy:
        raise FilesError("refused", f"{', '.join(busy[:3])} still has files open on {found}. Close them first.")
    if os_name == "win":
        _win_eject(mount)  # Explorer says nothing either way: only the drive going away counts
        until = time.monotonic() + EJECT_WAIT_S
        while os.path.exists(mount):
            if time.monotonic() > until:
                raise FilesError("failed", f"{found} is still connected: Windows didn't eject it.")
            time.sleep(0.1)
    else:
        from ..terminal import programs

        if proc.run([programs.path("diskutil"), "eject", mount], timeout=60).returncode != 0:
            raise FilesError("failed", f"macOS wouldn't eject {found}: something is still using it.")
    return {"op": "none", "name": found}


# -- print -------------------------------------------------------------------------------------------------------------
def _win_printer() -> str:
    import ctypes

    size = ctypes.c_ulong(260)
    buf = ctypes.create_unicode_buffer(260)
    return buf.value if ctypes.windll.winspool.drv.GetDefaultPrinterW(buf, ctypes.byref(size)) else ""


def printer(os_name: str = "mac") -> str:
    if os_name == "win":
        return _win_printer()
    from ..terminal import programs

    out = proc.run([programs.path("lpstat"), "-d"], timeout=10).stdout
    m = re.search(r"default destination:\s*(\S+)", out)
    return m.group(1) if m else ""


def print_facts(path: str, task_id: str, os_name: str = "mac") -> dict:
    """What the card needs: the printer and, for a PDF, its pages. Refuses what shouldn't be printed."""
    p = F._guard(path, task_id, anywhere=True)
    if not os.path.isfile(p):
        raise FilesError("missing", f"I can't find {os.path.basename(path)}.")
    kind = F.kind_of(p.name)
    if kind not in PRINTABLE and p.suffix.lower() not in (".txt", ".md", ".csv"):
        raise FilesError("refused", "I print documents and pictures only.")
    name = printer(os_name)
    if not name:
        raise FilesError("missing", "I don't see a printer set up on this computer.")
    pages = None
    if p.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader

            pages = len(PdfReader(str(p)).pages)
        except Exception:  # noqa: BLE001: an odd PDF still prints; the card just says nothing about pages
            pages = None
    return {"printer": name, "pages": pages}


def print_file(path: str, task_id: str, os_name: str = "mac") -> dict:
    p = F._guard(path, task_id, anywhere=True)
    got = print_facts(path, task_id, os_name)  # checked again right before
    if os_name == "win":
        proc.startfile(p, "print")  # a document or picture, checked above
    else:
        from ..terminal import programs

        if proc.run([programs.path("lp"), "--", str(p)], timeout=30).returncode != 0:
            raise FilesError("failed", "The printer didn't take it.")
    return {"op": "none", "name": p.name, "printer": got["printer"]}
