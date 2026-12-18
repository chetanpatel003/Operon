"""Spotify in the background, through the command-line tool Spotify ships with its own desktop app (spotify_cli): find and
play a song, an album, an artist or one of the user's playlists, queue a song, set Spotify's own volume. It talks to the
Spotify app already on this computer, with the account signed in there: no window, no key, no click, no credits.

Spotify not running: it is started minimised, so nothing comes to the front (about 4 seconds, once)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import proc

START_S = 25.0
CALL_S = 12.0
LIKED = re.compile(r"^(?:my\s+)?(?:liked|favou?rite|saved)\s+(?:songs?|music|tracks?)$", re.I)
_URI = re.compile(r"^spotify:(?:track|album|artist|playlist|show|episode):[A-Za-z0-9]{1,40}$|^spotify:station:track:[A-Za-z0-9]{1,40}$|"
                  r"^spotify:user:[^\s:]{1,80}:collection$")
_FILLER = {"by", "the", "a", "an", "song", "songs", "track", "music", "official", "of", "and", "feat", "ft", "my",
           "playlist", "album", "some", "from"}


class SpotifyError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _tool(name: str) -> str:
    """Spotify's own program beside its app (never one from PATH), or ""."""
    if sys.platform == "win32":
        exe = f"{name}.exe"
        dirs = [Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps",
                Path(os.environ.get("APPDATA", "")) / "Spotify"]
    elif sys.platform == "darwin":
        exe = name
        dirs = [Path("/Applications/Spotify.app/Contents/MacOS"), Path("/Applications/Spotify.app/Contents/Resources")]
    else:
        return ""
    return next((str(d / exe) for d in dirs if os.path.lexists(d / exe)), "")


def available() -> bool:
    return bool(_tool("spotify_cli"))


def _call(*args: str, timeout: float = CALL_S) -> tuple[int, str]:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        r = proc.call([_tool("spotify_cli"), *args, "--format", "json"], capture_output=True, text=True,
                      encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, **flags)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SpotifyError("failed", "Spotify didn't answer.") from e
    return r.returncode, (r.stdout or r.stderr or "").strip()


def _json(*args: str) -> dict:
    code, out = _call(*args)
    if code != 0:
        raise SpotifyError("failed", "Spotify couldn't do that.")
    try:
        got = json.loads(out or "{}")
    except ValueError as e:
        raise SpotifyError("failed", "Spotify didn't answer.") from e
    return got if isinstance(got, dict) else {}


def _start() -> None:
    exe = _tool("Spotify")
    if not exe:
        raise SpotifyError("missing", "I can't find the Spotify app on this computer.")
    try:
        if sys.platform == "darwin":
            proc.spawn(["/usr/bin/open", "-g", "-j", "-a", "Spotify"])  # hidden, in the background
        else:
            proc.spawn([exe, "--minimized"], creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    except OSError as e:
        raise SpotifyError("failed", "Spotify didn't start.") from e


def ready() -> None:
    """Spotify running and signed in; started minimised when it isn't running."""
    started, end = False, time.monotonic() + START_S
    while True:
        code, out = _call("status")
        try:
            got = json.loads(out) if code == 0 else {}
        except ValueError:
            got = {}
        if got.get("logged_in"):
            return
        if not got.get("running") and not started:
            started = True
            _start()
        if time.monotonic() > end:
            if got.get("running"):
                raise SpotifyError("signed_out", "Sign in to Spotify first, then ask me again.")
            raise SpotifyError("failed", "Spotify didn't start.")
        time.sleep(0.3)


def _words(text: str) -> set[str]:
    bare = re.sub(r"\(.*?\)|\[.*?\]", " ", text or "")
    return {w for w in re.findall(r"\w+", bare.lower()) if w not in _FILLER}


def _fit(want: str, item: dict) -> tuple:
    """Lower is better: words asked for that neither the name nor its artists have, then the artist's, then words too
    many."""
    title, _, by = want.lower().partition(" by ")
    asked, artist = _words(title), _words(by)
    name = _words(str(item.get("name") or ""))
    people = _words(" ".join(item.get("artists") or []))
    return len(asked - name - people), len(artist - people), len(name - asked)


def best(want: str, items: list[dict]) -> dict | None:
    """The item that names what was asked; the earlier one on a tie (Spotify's own ranking). None: none does."""
    ranked = sorted((i for i in items if _URI.match(str(i.get("uri") or ""))), key=lambda i: _fit(want, i))
    if not ranked:
        return None
    asked = len(_words(want.lower().partition(" by ")[0]))
    return ranked[0] if _fit(want, ranked[0])[0] * 2 < max(1, asked) else None


def playlists() -> list[dict]:
    """The user's own playlists (name and uri)."""
    out: list[dict] = []
    for page in range(6):
        got = _json("library", "list", "--type", "playlist", "--limit", "50", "--offset", str(page * 50))
        out += [i for i in got.get("items") or [] if isinstance(i, dict)]
        if not got.get("has_more"):
            break
    return out


def search(what: str, kind: str = "track", limit: int = 8) -> list[dict]:
    got = _json("search", what[:160], "--type", kind, "--limit", str(limit))
    return [i for i in got.get(f"{kind}s") or [] if isinstance(i, dict)]


def find(what: str, kind: str = "track") -> dict | None:
    """{"uri", "name", "artists"} for what was asked. A playlist: the user's own first, then Spotify's."""
    what = " ".join((what or "").split())
    if LIKED.match(what):
        return {"uri": f"spotify:user:{_json('me').get('username') or ''}:collection", "name": "your liked songs",
                "artists": []}
    if kind == "playlist":
        mine = best(what, playlists())
        if mine is not None:
            return mine
    return best(what, search(what.replace(" by ", " "), kind))


def named(item: dict) -> str:
    who = ", ".join((item.get("artists") or [])[:2])
    return f"{item.get('name') or 'it'}" + (f" by {who}" if who else "")


def play(what: str, kind: str = "track") -> dict:
    """Find it and play it. {"name", "title", "uri"}. SpotifyError("none"): nothing is called that."""
    ready()
    item = find(what, kind)
    if item is None:
        raise SpotifyError("none", f"I couldn't find {what} on Spotify.")
    _run("play", str(item["uri"]))
    return {"name": named(item), "title": str(item.get("name") or ""), "uri": str(item["uri"])}


def queue(what: str) -> dict:
    ready()
    item = find(what)
    if item is None:
        raise SpotifyError("none", f"I couldn't find {what} on Spotify.")
    _run("queue", "add", str(item["uri"]))
    return {"name": named(item)}


def radio_next() -> bool:
    """"Next song" when a song was played on its own ("play Perfect"): nothing is lined up after it, so next would
    start it again. Its own radio carries on, as Spotify does after a song. False: something is lined up."""
    got = _json("queue", "list")
    now = str((got.get("currently_playing") or {}).get("uri") or "")
    after = {str(t.get("uri") or "") for t in got.get("next_tracks") or [] if isinstance(t, dict)}
    if not re.fullmatch(r"spotify:track:[A-Za-z0-9]{1,40}", now) or after - {now}:
        return False
    _run("play", f"spotify:station:{now.removeprefix('spotify:')}")
    return True


def volume(percent: int) -> None:
    ready()
    _run("volume", f"{max(0, min(100, percent)) / 100:.2f}")


def _run(*args: str) -> None:
    if any(a.startswith("spotify:") and not _URI.match(a) for a in args):
        raise SpotifyError("failed", "Spotify gave me an odd address, so I left it.")
    code, _ = _call(*args)
    if code != 0:
        raise SpotifyError("failed", "Spotify couldn't play that.")
