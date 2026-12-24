"""P8: media keys, a screenshot, the clipboard, ejecting a drive and printing.
Programs only through proc.py; synthetic input stays in the Rust shell (media
control asks the Music app on macOS and the player's own media session on
Windows)."""

from __future__ import annotations

import datetime
import os
import re
import time
from pathlib import Path

from ...same_name import fold
from ... import testclock
from . import files as F
from . import proc
from .files import FilesError

COPY_TEXT_MAX = 4000
EJECT_WAIT_S = 10.0
PRINTABLE = ("pdf", "image", "screenshot", "document")
_MAC_MEDIA = {"play_pause": "playpause", "next": "next track"}
# Part F (fix/media-previous): the previous track goes to the first running player, Spotify then Music
_MAC_PREVIOUS = ('if application "Spotify" is running then\ntell application "Spotify" to previous track\nreturn "ok"\n'
                 'end if\nif application "Music" is running then\ntell application "Music" to previous track\n'
                 'return "ok"\nend if\nreturn "closed"')


# -- media control -----------------------------------------------------------------------------------------------------
def _media(action: str, os_name: str) -> bool:
    """True when something was told; False when there's nothing to tell (Music isn't open)."""
    if os_name == "win":  # the player's own controls: the window in front is left alone
        if action == "play_pause":
            action = "pause" if win_sessions().get("status") == "Playing" else "play"
        got = win_sessions(action)
        return bool(got.get("found") and got.get("ok"))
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


# -- the players' own controls, in the background (Windows) ----------------------------------------------------------
# Live, 18 Dec: "pause" made Oculiz move the mouse to the other screen and click Spotify's Pause. The user: "Can things
# like this happen in the background?" They can. Windows keeps a media session for every player (Spotify, a YouTube tab
# in Edge or Chrome, the Media Player): the same controls as the volume flyout. Through them: pause, play, next and
# previous for one player, by name or the one playing, and what is playing after. No window moves, nothing is clicked.
# Called directly (win_media.py): a command takes milliseconds.
MEDIA_ACTIONS = ("pause", "play", "next", "previous", "stop", "forward", "back", "seek", "shuffle", "repeat")
MEDIA_APPS = {"spotify": "spotify", "youtube": "msedge|chrome|firefox|brave|opera",
              "browser": "msedge|chrome|firefox|brave|opera", "media player": "zunemusic", "films & tv": "zunevideo",
              "vlc": "vlc"}
SKIP_S = 10.0  # "forward", "rewind" with no number


def _media_app_name(aumid: str) -> str:
    a = (aumid or "").lower()
    for word, name in (("spotify", "Spotify"), ("msedge", "Edge"), ("chrome", "Chrome"), ("firefox", "Firefox"),
                       ("brave", "Brave"), ("opera", "Opera"), ("zunemusic", "Media Player"),
                       ("zunevideo", "Films & TV"), ("vlc", "VLC")):
        if word in a:
            return name
    return (aumid or "the player").split("!")[-1].split("_")[0] or "the player"


USED_S = 600.0
_used: dict = {"id": "", "at": 0.0}  # the player the last command went to


def _pick(players: list, current: str, action: str):
    """Which player a command means: the one playing; to play, the one paused last; to skip, one that can (live, 18
    Dec: "next song" went to a YouTube live stream, which can't, while Spotify sat paused)."""
    # live, 18 Dec: "pause the video", then "forward 30 seconds" went to Spotify: the player just used comes first, then
    # the one Windows shows
    used = _used["id"] if time.monotonic() - _used["at"] < USED_S else ""
    first = sorted(players, key=lambda p: (p.id != used if used else False, p.id != current))
    need = {"forward": "seek", "back": "seek"}.get(action, action)
    if action == "play":
        want = [p for p in first if p.status == "Paused"]
    elif need in ("next", "previous", "shuffle", "repeat", "seek"):
        can = [p for p in first if p.can(need)]
        want = [p for p in can if p.status == "Playing"] or can
    else:
        want = [p for p in first if p.status == "Playing"]
    return (want or first or [None])[0]


def _control(players: list, current: str, action: str, pattern: str, value, pause_others: bool,
             instead: dict | None = None) -> dict:
    """One command on one player, on the media thread. `players`: win_media.Player, or a test's stand-ins."""
    from . import win_media

    p = _pick([p for p in players if not pattern or re.search(pattern, p.id, re.I)], current, action)
    if p is None:
        return {"found": False}
    if action:
        _used.update(id=p.id, at=time.monotonic())
    before, (title0, _), (at0, long) = p.status, p.what(), p.place()
    ok, want_at = True, None
    if action in ("forward", "back", "seek"):
        step = float(value if value is not None else SKIP_S)
        want_at = max(0.0, step if action == "seek" else at0 + (step if action == "forward" else -step))
        if long:
            want_at = min(want_at, max(0.0, long - 1))
        ok = p.can("seek") and p.seek(want_at)
    elif action == "shuffle":
        ok = p.can("shuffle") and p.shuffle(value != "off")
    elif action == "repeat":
        ok = p.can("repeat") and p.repeat(value or "on")
    elif action and not (action == "pause" and before != "Playing") and not (action == "play" and before == "Playing"):
        ok = bool((instead or {}).get(action, lambda p: False)(p)) or p.do(action)

    def settled() -> bool:
        if action == "play":
            return p.status == "Playing"
        if action in ("pause", "stop"):
            return p.status != "Playing"
        if action in ("next", "previous"):
            # the place goes back to 0 a moment before a new title shows: "previous" waits for one before settling for
            # "the start of the same song"
            return p.what()[0] not in ("", title0) or (
                action == "previous" and time.monotonic() - t0 > 0.8 and p.place()[0] < min(at0, 3))
        if want_at is not None:
            return abs(p.place()[0] - want_at) < 3
        return True

    t0 = time.monotonic()
    end = t0 + win_media.SETTLE_S
    done = settled()
    while action and ok and not done and time.monotonic() < end:
        time.sleep(0.05)  # the player really changing, not just taking the command
        done = settled()
    others = 0
    if pause_others:
        for o in players:
            if o.id != p.id and o.status == "Playing":
                others += bool(o.do("pause"))
    title, artist = p.what()
    at, long = p.place()
    return {"found": True, "app": _media_app_name(p.id), "before": before, "status": p.status, "ok": bool(ok),
            "settled": done, "title": title, "artist": artist, "title_before": title0, "at": at, "long": long,
            "others_paused": others}


def _spotify_next(p) -> bool:
    """Spotify, with nothing lined up after a song played on its own: its radio (spotify.radio_next)."""
    from . import spotify

    if "spotify" not in p.id.lower() or not spotify.available():
        return False
    try:
        return spotify.radio_next()
    except spotify.SpotifyError:
        return False


def win_sessions(action: str = "", app: str = "", pause_others: bool = False, value=None) -> dict:
    """One player's controls, in the background: a MEDIA_ACTIONS word, or "" (just read what is playing). app: a
    MEDIA_APPS word, or "" (the one playing; for play, the one paused last). value: seconds for forward, back and seek;
    on or off for shuffle; on, track or off for repeat. Returns found, app (its name), before, status (Playing | Paused
    | ...), ok, title, artist, at and long (seconds). Never raises: {"found": False, "error": ...}."""
    from . import win_media

    if action and action not in MEDIA_ACTIONS:
        return {"found": False, "error": "unknown action"}
    app = (app or "").lower()
    pattern = MEDIA_APPS.get(app, re.escape(app))
    try:
        got = win_media.on_thread(lambda ps, cur: _control(ps, cur, action, pattern, value, pause_others,
                                                           {"next": _spotify_next}))
    except win_media.WinRTError as e:
        got = {"found": False, "error": str(e)}
    if not got.get("found") and app in ("", "vlc") and action:
        return _win_vlc(action) or got  # VLC keeps no media session
    return got


# VLC 3 has no media session, but its window takes Windows' media commands whether or not it is in front.
_VLC = {"play": 46, "pause": 47, "stop": 13, "next": 11, "previous": 12}


def _win_vlc(action: str) -> dict | None:
    from . import arrange

    win = next((w for w in arrange.windows() if fold(w["app"]) == "vlc"), None)
    if win is None or action not in _VLC:
        return None
    import ctypes
    from ctypes import wintypes

    h = wintypes.HWND(win["hwnd"])
    sent = ctypes.windll.user32.SendMessageTimeoutW(h, 0x0319, h, wintypes.LPARAM(_VLC[action] << 16), 0x0002, 2000, None)
    return {"found": True, "app": "VLC", "before": "", "ok": bool(sent), "unread": True, "artist": "", "title": "",
            "status": "Playing" if action in ("play", "next", "previous") else "Paused", "title_before": "", "at": 0,
            "long": 0}


# macOS: the players' own AppleScript, the one that is playing first. Never starts an app that isn't running.
_MAC_PLAYERS = {"spotify": "Spotify", "music": "Music", "vlc": "VLC", "quicktime": "QuickTime Player"}
_MAC_DO = {
    "Spotify": {"play": "play", "pause": "pause", "stop": "pause", "next": "next track", "previous": "previous track",
                "seek": "set player position to {v}", "shuffle_on": "set shuffling to true",
                "shuffle_off": "set shuffling to false", "repeat_on": "set repeating to true",
                "repeat_off": "set repeating to false"},
    "Music": {"play": "play", "pause": "pause", "stop": "stop", "next": "next track", "previous": "previous track",
              "seek": "set player position to {v}", "shuffle_on": "set shuffle enabled to true",
              "shuffle_off": "set shuffle enabled to false", "repeat_on": "set song repeat to all",
              "repeat_track": "set song repeat to one", "repeat_off": "set song repeat to off"},
    "VLC": {"play": "play", "pause": "play", "stop": "stop", "next": "next", "previous": "previous",
            "seek": "set current time to {v}"},
    "QuickTime Player": {"play": "play document 1", "pause": "pause document 1", "stop": "stop document 1",
                         "seek": "set current time of document 1 to {v}"},
}
_MAC_READ = {
    "Spotify": '(player state as string) & tab & (name of current track) & tab & (artist of current track) & tab & '
               '(player position) & tab & ((duration of current track) / 1000)',
    "Music": '(player state as string) & tab & (name of current track) & tab & (artist of current track) & tab & '
             '(player position) & tab & (duration of current track)',
    "VLC": '(playing as string) & tab & (name of current item) & tab & "" & tab & (current time) & tab & '
           '(duration of current item)',
    "QuickTime Player": '((playing of document 1) as string) & tab & (name of document 1) & tab & "" & tab & '
                        '(current time of document 1) & tab & (duration of document 1)',
}


def _mac_read(app: str) -> dict | None:
    from . import recipes

    try:
        out = recipes._osa(f'if application "{app}" is running then\ntell application "{app}" to return {_MAC_READ[app]}'
                           '\nend if\nreturn ""', timeout=5.0)
    except recipes.RecipeError:
        return None
    p = out.split("\t")
    if len(p) != 5:
        return None
    num = [float(re.sub(r"[^\d.]", "", x.replace(",", ".")) or 0) for x in p[3:]]
    return {"found": True, "app": app, "status": "Playing" if p[0] in ("playing", "true") else "Paused", "title": p[1],
            "artist": p[2], "at": num[0], "long": num[1]}


def mac_sessions(action: str = "", app: str = "", pause_others: bool = False, value=None) -> dict:
    """win_sessions on a Mac, through each player's own AppleScript."""
    from . import recipes

    names = [_MAC_PLAYERS[app]] if app in _MAC_PLAYERS else [] if app else list(_MAC_PLAYERS.values())
    up = [g for g in (_mac_read(n) for n in names) if g]
    if not up:
        return {"found": False}
    got = next((g for g in up if g["status"] == "Playing"), up[0])
    name, word, v = got["app"], action, None
    if not action:
        return got
    if action in ("forward", "back", "seek"):
        step = float(value if value is not None else SKIP_S)
        word, v = "seek", max(0.0, step if action == "seek" else got["at"] + (step if action == "forward" else -step))
    elif action in ("shuffle", "repeat"):
        word = f"{action}_{value or 'on'}"
    before, t0, do = got["status"], got["title"], _MAC_DO[name]
    ok = word in do
    if ok and not (action == "pause" and before != "Playing") and not (action == "play" and before == "Playing"):
        try:
            recipes._osa(f'tell application "{name}" to {do[word].format(v=v)}', timeout=5.0)
            time.sleep(0.3)
        except recipes.RecipeError:
            ok = False
    after = _mac_read(name) or got
    return {**after, "before": before, "ok": ok, "title_before": t0, "settled": ok}


def sees_video() -> bool:
    """Can this computer say whether a video in a browser is playing? Windows' media sessions cover every browser; macOS
    has no public way, so there nobody claims a video didn't start. Never asked of the real computer under test."""
    import sys

    from .front import real_os_under_test

    return sys.platform == "win32" and not real_os_under_test()


def sessions(action: str = "", app: str = "", pause_others: bool = False, value=None) -> dict:
    """The player controls on this computer."""
    import sys

    if sys.platform == "win32":
        return win_sessions(action, app, pause_others, value)
    if sys.platform == "darwin":
        return mac_sessions(action, app, pause_others, value)
    return {"found": False}


def clock(seconds: float) -> str:
    s = int(max(0, seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def media_line(action: str, got: dict) -> tuple[bool, str]:
    """(done, what to say) after win_sessions: what really happened, read back from the player."""
    if not got.get("found"):
        return False, "Nothing is playing music or video right now."
    what = got.get("title") or "it"
    if got.get("unread"):  # VLC takes the command but never says what it did
        said = {"next": "play the next one", "previous": "play the previous one"}.get(action, action)
        return bool(got.get("ok")), f"I told VLC to {said}." if got.get("ok") else "VLC didn't answer."
    if got.get("artist"):
        what += f" by {got['artist']}"
    app, status, before = got.get("app") or "the player", got.get("status"), got.get("before")
    if action == "pause":
        if before != "Playing":
            return True, f"Nothing was playing: {what} is already paused in {app}."
        return (True, f"Paused {what}.") if status != "Playing" else (
            False, f"{app} didn't pause: if it's playing on another device (your phone), pause it there.")
    if action == "play":
        if status == "Playing":
            return True, (f"{what} is already playing in {app}." if before == "Playing" else f"Playing {what}.")
        return False, f"{app} didn't start playing."
    if action in ("next", "previous"):
        if got.get("title") and got.get("title") != got.get("title_before"):
            return True, f"Now playing {what}."
        if action == "previous" and got.get("settled"):
            return True, f"Back to the start of {what}."
        return False, f"{app} didn't skip: it's still on {what}."
    if action in ("forward", "back", "seek"):
        if not got.get("ok") or not got.get("settled", True):
            return False, f"{app} doesn't let me move around in {what}."
        return True, f"{what} is at {clock(got.get('at') or 0)}."
    if action == "stop":
        return (True, f"Stopped {what}.") if status != "Playing" else (False, f"{app} didn't stop.")
    if action in ("shuffle", "repeat"):
        return (True, f"Changed {action} in {app}.") if got.get("ok") else (
            False, f"{app} doesn't let me change {action} right now.")
    if got.get("long") and status == "Playing":
        return True, f"{app} is playing {what} ({clock(got['at'])} of {clock(got['long'])})."
    return True, (f"{app} is playing {what}." if status == "Playing" else f"Nothing is playing. {app} has {what} paused.")


# -- screenshot --------------------------------------------------------------------------------------------------------
def _front_window_id() -> int:
    from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
                        kCGWindowListOptionOnScreenOnly)

    for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements,
                                        kCGNullWindowID) or []:
        if w.get("kCGWindowLayer") == 0 and "oculiz" not in fold(w.get("kCGWindowOwnerName")):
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


def screenshot_path(folder: str) -> str:
    """The new file a screenshot taken now goes to in `folder`: a fresh name, never an existing file's."""
    return str(F.free_name(Path(folder) / screenshot_name()))


def screenshot(dest: str, target: str, task_id: str, os_name: str = "mac") -> dict:
    """dest: the new .png the plan named (screenshot_path), or a folder (a fresh name in it)."""
    if str(dest).lower().endswith(".png"):
        out = F.free_name(Path(dest))  # still never over a file made since the plan
        F._guard(out, task_id)
    else:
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
    # the picture goes on the clipboard too, so "send it to Chetan" is a paste into the chat, not a file picker
    clip = copy_image(str(out), os_name)
    return {"op": "made_file", "to": str(out), "after": F.sig(out), "name": out.name, "where": out.parent.name,
            "form": "" if clip else "noclip"}


def copy_image(path: str, os_name: str = "mac") -> bool:
    """A picture file onto the clipboard as a picture (Ctrl+V / Cmd+V pastes it). False when it couldn't be."""
    try:
        if os_name == "win":
            from .. import winclip

            return winclip.set_clipboard_image(path)
        from .. import macos

        return macos.set_clipboard_image(path)
    except Exception:
        return False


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
