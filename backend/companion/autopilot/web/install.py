"""Is Oculiz's browser there, and if not, getting it (on first use, after a confirm card).

browser_status()   a plain answer, never an exception: ready, playwright_missing (the Python package isn't in this
                   build), or not_installed (Chromium hasn't been downloaded).
ensure_browser()   status, and when Chromium is missing: ask `confirm` (the card's yes/no; None means "can't ask",
                   so the answer is just not_installed), and only on a yes download it (one program start, through
                   platform/proc.py, with a progress-free, time-limited stream). Declined, failed and the rest are
                   answers, not crashes. Nothing is downloaded without a yes.

Chromium goes in `<data dir>/browsers` (or PLAYWRIGHT_BROWSERS_PATH when set), never the user's own browser folders.
Importing this module never imports Playwright.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Optional

from .... import paths

READY, PLAYWRIGHT_MISSING, NOT_INSTALLED, DECLINED, FAILED = "ready", "playwright_missing", "not_installed", "declined", "failed"
INSTALL_TIMEOUT_S = 900.0

MESSAGES = {
    READY: "",
    PLAYWRIGHT_MISSING: "This build of Oculiz doesn't have the browser driver.",
    NOT_INSTALLED: "Oculiz's browser isn't installed yet.",
    DECLINED: "Okay, I didn't download the browser.",
    FAILED: "I couldn't download the browser.",
}


@dataclass(frozen=True)
class BrowserStatus:
    state: str
    path: str = ""

    @property
    def ready(self) -> bool:
        return self.state == READY

    @property
    def message(self) -> str:
        return MESSAGES.get(self.state, "")


def browsers_dir() -> Path:
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    return Path(env) if env and env != "0" else paths.data_dir() / "browsers"


def configure_env() -> None:
    """Point Playwright at Oculiz's own browsers folder unless the environment already does."""
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers_dir()))


def _have_playwright() -> bool:
    return importlib.util.find_spec("playwright") is not None


def browser_status(headless: bool = False) -> BrowserStatus:
    if not _have_playwright():
        return BrowserStatus(PLAYWRIGHT_MISSING)
    root = browsers_dir()
    want = ["chromium_headless_shell-*"] if headless else ["chromium-*"]
    for pattern in want:
        for d in sorted(root.glob(pattern)) if root.is_dir() else []:
            if d.is_dir() and (d / "INSTALLATION_COMPLETE").exists():
                return BrowserStatus(READY, str(d))
    return BrowserStatus(NOT_INSTALLED)


def _install_argv() -> list[str]:
    from playwright._impl._driver import compute_driver_executable  # lazy: only when installing

    node, cli = compute_driver_executable()
    return [str(node), str(cli), "install", "chromium"]


def _download() -> bool:
    from ...platform import proc

    configure_env()
    try:
        r = proc.stream(_install_argv(), timeout=INSTALL_TIMEOUT_S)
    except Exception:
        return False
    return r.returncode == 0


async def ensure_browser(confirm: Optional[Callable[[], Awaitable[bool]]] = None, *, headless: bool = False) -> BrowserStatus:
    st = browser_status(headless)
    if st.state != NOT_INSTALLED:
        return st
    if confirm is None:
        return st
    if not await confirm():
        return BrowserStatus(DECLINED)
    if not await asyncio.to_thread(_download):
        return BrowserStatus(FAILED)
    return browser_status(headless)
