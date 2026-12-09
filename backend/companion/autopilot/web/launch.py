"""The ONE place the web lane starts a browser (`launch_browser`), and the only places it may start one from.

Which program starts is fixed by code, never by a model or a page:

- `None` / "managed" (the default): the Chromium Playwright manages in Oculiz's browsers folder (install.py).
- an installed Chrome or Edge, only if its path is exactly one of `known_browsers()` (fixed, per-OS install
  locations) and the file exists. Any other path is refused (`BrowserMissing`).

The profile is always Oculiz's own (window.check_profile_path), also when the program is an installed Chrome or Edge:
that browser's own profile is never used.

`launch_browser` returns the context and a record {executable, kind, args, headless, ms, ts} for the trace (the
executable's folder is shown as ~ under the home folder; there is no user text in it).
tests/test_web_driver.py checks that nothing else in the package starts a process or launches a browser.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

MANAGED = "managed"


class BrowserMissing(RuntimeError):
    """Playwright or its Chromium isn't installed, or the browser asked for isn't one we allow."""


def known_browsers() -> tuple[str, ...]:
    """Chrome and Edge at their standard install locations (fixed strings, no search, no PATH lookup)."""
    if sys.platform == "darwin":
        return ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
    if sys.platform == "win32":
        out = []
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
            base = os.environ.get(var)
            if base:
                out += [str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"),
                        str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")]
        return tuple(out)
    return ("/usr/bin/google-chrome", "/usr/bin/microsoft-edge")


def installed_browser() -> Optional[str]:
    """The first known Chrome or Edge that is installed, for "try the installed browser before downloading"."""
    for p in known_browsers():
        if os.path.isfile(p):
            return p
    return None


def _shown(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def check_executable(executable: Optional[str]) -> Optional[str]:
    """None for the managed Chromium, or the installed browser's path when it is exactly a known one; else refused."""
    if executable in (None, MANAGED):
        return None
    if executable not in known_browsers() or not os.path.isfile(executable):
        raise BrowserMissing("That browser isn't one Oculiz may start.")
    return executable


async def launch_browser(pw, *, profile: Path, headless: bool, viewport: Optional[dict],
                         allow_hosts: Optional[Iterable[str]], executable: Optional[str] = None):
    """Start the browser with this profile. The only call of `launch_persistent_context` in the package."""
    exe = check_executable(executable)
    args: list[str] = []
    kw: dict = dict(user_data_dir=str(profile), headless=headless, accept_downloads=False,
                    ignore_default_args=["--enable-automation"])
    if viewport:
        kw["viewport"] = viewport
    else:
        kw["no_viewport"] = True  # the real window size: the user can resize it
    if allow_hosts is not None:  # tests only
        kw["service_workers"] = "block"
        rules = ", ".join(["MAP * ~NOTFOUND"] + [f"EXCLUDE {h}" for h in sorted(allow_hosts)])
        args.append(f"--host-resolver-rules={rules}")
    kw["args"] = args
    if exe:
        kw["executable_path"] = exe
    t0 = time.monotonic()
    try:
        ctx = await pw.chromium.launch_persistent_context(**kw)
    except Exception as e:
        raise BrowserMissing(f"Oculiz's browser couldn't start: {type(e).__name__}") from e
    shown = exe or pw.chromium.executable_path
    record = {"executable": _shown(shown), "kind": "installed" if exe else MANAGED, "args": list(args),
              "headless": headless, "ms": int((time.monotonic() - t0) * 1000), "ts": time.time()}
    return ctx, record
