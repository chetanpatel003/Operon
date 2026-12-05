"""Recorded snapshots of what a companion turn reads, for replay tests.

Debug only. With OCULIZ_RECORD_SNAPSHOTS=1 every turn that looks at the
screen saves one snapshot: the monitor, cursor, foreground window, window
under the cursor, the window stack and popups, each window's accessibility
tree exactly as `uia.elements` returned it, the screenshot size (never the
pixels), the question's kind, and the model's raw reply (`.reply.txt`).

Where: OCULIZ_SNAPSHOT_DIR if set; otherwise `tests/fixtures/snapshots/`
when running from source, or `<data dir>/snapshots/` in the installed app.

Every snapshot is scrubbed before it's written: field values are dropped,
and this computer's home folder and user name are replaced everywhere
(`/Users/demo`, `demo`), and windows of other apps keep their bounds and
place in the stack but their title becomes "Other window". Re-scrub files by hand with
`python -m backend.companion.snapshot --scrub FILE...`.

`tests/companion_replay.py` loads them and feeds them back into a turn.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import time
from pathlib import Path

ENV_FLAG = "OCULIZ_RECORD_SNAPSHOTS"
DEMO_USER = "demo"
FORMAT = 1


def enabled() -> bool:
    return os.environ.get(ENV_FLAG) == "1"


def snapshot_dir() -> Path:
    override = os.environ.get("OCULIZ_SNAPSHOT_DIR")
    if override:
        return Path(override)
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "snapshots"
    from .. import paths

    return paths.data_dir() / "snapshots"


class Recorder:
    """Collects the raw OS answers one `session._raw_controls` call got."""

    def __init__(self) -> None:
        self.stack: list[dict] = []
        self.popups: list[dict] = []
        # Every display and every window on them, front to back (F17/F18), and
        # windows of the user's apps on other Spaces (not on screen).
        self.displays: list[dict] = []
        self.all_windows: list[dict] = []
        self.off_screen: list[dict] = []
        self.elements: dict[str, list[list[dict]]] = {}  # hwnd -> each call's answer, in order

    def got_elements(self, hwnd, result: list[dict]) -> None:
        self.elements.setdefault(str(hwnd), []).append([dict(c) for c in result])


# -- scrub ---------------------------------------------------------------------
def _identity() -> tuple[str, str]:
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    return str(Path.home()), user


def _demo_home(home: str) -> str:
    """The home folder with its last part replaced by the demo user, in the
    home path's own style (a Mac home recorded on Mac but scrubbed on
    Windows stays /Users/demo)."""
    if not home:
        return ""
    import ntpath
    import posixpath

    style = ntpath if "\\" in home else posixpath
    return style.join(style.dirname(home.rstrip("/\\")), DEMO_USER)


def scrub(obj, home: str | None = None, user: str | None = None):
    """A copy of `obj` with field values removed and the home folder and user
    name replaced in every string (keys included)."""
    h, u = _identity()
    home = h if home is None else home
    user = u if user is None else user
    demo_home = _demo_home(home)

    def text(s: str) -> str:
        if home:
            s = s.replace(home, demo_home)
        if user and len(user) >= 3:
            s = re.sub(re.escape(user), DEMO_USER, s, flags=re.I)
        return s

    def walk(o):
        if isinstance(o, str):
            return text(o)
        if isinstance(o, list):
            return [walk(x) for x in o]
        if isinstance(o, dict):
            return {text(k) if isinstance(k, str) else k: walk(v) for k, v in o.items() if k != "value"}
        return o

    out = walk(obj)
    if isinstance(out, dict) and "app_windows" in out:
        out = hide_other_windows(out)
    return out


OTHER_WINDOW = "Other window"


def recorded_app(snap: dict) -> str:
    """The app the turn was about: the window under the cursor, else the
    foreground window."""
    for key in ("under", "window"):
        w = snap.get(key) or {}
        if w.get("app") or w.get("process"):
            return w.get("app") or w.get("process")
    return ""


def hide_other_windows(snap: dict) -> dict:
    """Titles of windows that don't belong to the recorded app become
    "Other window"; bounds, order and everything else stay."""
    app = recorded_app(snap)

    def fix(w):
        if isinstance(w, dict) and "title" in w and (w.get("app") or w.get("process")) != app:
            w = {**w, "title": OTHER_WINDOW}
        return w

    out = dict(snap)
    for key in ("window", "under"):
        if out.get(key):
            out[key] = fix(out[key])
    for key in ("app_windows", "popup_windows", "all_windows", "off_screen"):
        if isinstance(out.get(key), list):
            out[key] = [fix(w) for w in out[key]]
    return out


def is_clean(obj, home: str | None = None, user: str | None = None) -> bool:
    """True when nothing in `obj` names the home folder or user name."""
    h, u = _identity()
    home = h if home is None else home
    user = u if user is None else user
    blob = json.dumps(obj, ensure_ascii=False)
    # A Windows home (C:\Users\name) is escaped in JSON text: look for both forms.
    if home and (home in blob or json.dumps(home, ensure_ascii=False)[1:-1] in blob):
        return False
    return not (user and len(user) >= 3 and re.search(re.escape(user), blob, re.I))


# -- save / load ---------------------------------------------------------------
def build(prep, rec: Recorder, shot, *, path: str, reply: str = "") -> dict:
    mon = prep.monitor.to_dict() if prep.monitor is not None else None
    return {
        "format": FORMAT,
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "platform": sys.platform,
        "path": path,
        "monitor": mon,
        "cursor": list(prep.cursor) if prep.cursor else None,
        "window": prep.window,
        "under": prep.under,
        "app_windows": rec.stack,
        "popup_windows": rec.popups,
        "elements": rec.elements,
        "shot": {"w": shot.w, "h": shot.h} if shot is not None else None,
        "monitors": rec.displays or ([mon] if mon else []),
        "all_windows": rec.all_windows,
        "off_screen": rec.off_screen,
    }


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:30] or "screen"


def save(snap: dict, reply: str = "", name: str = "") -> Path:
    """Scrub and write a snapshot (and its reply). Returns the .json path."""
    folder = snapshot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not name:
        win = snap.get("under") or snap.get("window") or {}
        name = f"{_slug(win.get('process') or win.get('title') or '')}-{time.strftime('%Y%m%d-%H%M%S')}"
    out = folder / f"{name}.json"
    # The reply first, then the .json in one step (written under another name,
    # then renamed): once a .json is there, it and its reply are complete.
    if reply:
        (folder / f"{name}.reply.txt").write_text(scrub(reply), encoding="utf-8")
    tmp = folder / f"{name}.json.part"
    tmp.write_text(json.dumps(scrub(snap), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    return out


def save_in_background(snap: dict, reply: str, log=None) -> None:
    import threading

    def run():
        try:
            p = save(snap, reply)
            if log:
                log(f"snapshot saved: {p}")
        except Exception as e:
            if log:
                log(f"snapshot not saved: {e!r}")

    threading.Thread(target=run, name="companion-snapshot", daemon=True).start()


def load(name_or_path: str | Path) -> dict:
    p = Path(name_or_path)
    if not p.suffix:
        p = snapshot_dir() / f"{p.name}.json"
    return json.loads(p.read_text(encoding="utf-8"))


def reply_for(name_or_path: str | Path) -> str | None:
    p = Path(name_or_path)
    p = (snapshot_dir() / p.name) if not p.suffix else p.with_suffix("")
    r = p.parent / f"{p.name}.reply.txt"
    return r.read_text(encoding="utf-8") if r.exists() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Companion snapshot tools")
    ap.add_argument("--scrub", nargs="+", metavar="FILE", help="scrub these snapshot (.json) or reply (.txt) files in place")
    args = ap.parse_args(argv)
    if not args.scrub:
        ap.print_help()
        return 1
    for f in args.scrub:
        p = Path(f)
        if p.suffix == ".json":
            data = scrub(json.loads(p.read_text(encoding="utf-8")))
            p.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            clean = is_clean(data)
        else:
            data = scrub(p.read_text(encoding="utf-8"))
            p.write_text(data, encoding="utf-8")
            clean = is_clean(data)
        print(f"{p}: {'clean' if clean else 'STILL NAMES YOU — check by hand'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
