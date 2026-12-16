"""F2: reuse the tab. Before Oculiz opens a page, if a tab in the user's browser already shows it, that tab's window comes
to the front instead of a second identical tab opening. This applies to every open_url (act()'s, so the engine,
Autopilot, the play lane and Files), across a whole task and its follow-ups.

The same page:
- the same host (www. and m. ignored) and path (a trailing slash ignored), and then:
  - on a known search page (SEARCH_PAGES), the same search words; any other query parameter is ignored;
  - anywhere else, the same query. The fragment is ignored.

Where a tab is looked for, and with no new permission prompt:
- macOS: each supported browser window's current page, read through Accessibility (platform.browser_page, the
  BrowserDriver's own lookup). No AppleScript, so no Automation prompt.
- Windows: the page can't be read yet (platform/win.py's browser_page is a known follow-up). So the rule uses what
  Oculiz itself opened this session: the browser window that came up for it, while it still exists and its title
  hasn't changed since (the tab is still showing that page).

A match is used only when it's its browser's frontmost window, so activating that browser shows it. The platform's
show_window brings it to the front: the app activated on macOS, SetForegroundWindow on Windows. Anything unsure: the
page opens as before.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote, urlsplit

BROWSER_KEYS = {"com.apple.Safari", "com.google.Chrome", "com.microsoft.edgemac", "company.thebrowser.Browser",
                "com.brave.Browser", "chrome", "msedge", "brave"}
# host -> (path, the query parameter holding the search words)
SEARCH_PAGES = {
    "youtube.com": ("/results", "search_query"), "google.com": ("/search", "q"), "bing.com": ("/search", "q"),
    "duckduckgo.com": ("/", "q"), "en.wikipedia.org": ("/w/index.php", "search"),
    "amazon.in": ("/s", "k"), "amazon.com": ("/s", "k"), "flipkart.com": ("/search", "q"),
}
REMEMBER_S = 30 * 60  # a page Oculiz opened counts for this long (a task and its follow-ups)
SETTLE_S = 2.0  # after opening, when the browser window's title is read for the record


def _host(h: str) -> str:
    h = (h or "").lower()
    for p in ("www.", "m."):
        if h.startswith(p):
            h = h[len(p):]
    return h


def page_key(url: str) -> Optional[tuple]:
    """What identifies a page for this rule, or None (not a web page)."""
    try:
        u = urlsplit(str(url or "").strip())
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname:
        return None
    host = _host(u.hostname)
    path = unquote(u.path or "/").rstrip("/") or "/"
    search = SEARCH_PAGES.get(host)
    if search is not None and path == (search[0].rstrip("/") or "/"):
        words = (parse_qs(u.query).get(search[1]) or [""])[0]
        return host, path, " ".join(words.lower().split())
    if host == "open.spotify.com" and path.startswith("/search/"):
        return host, " ".join(path.lower().split()), ""
    return host, path, u.query


def same_page(a: str, b: str) -> bool:
    ka, kb = page_key(a), page_key(b)
    return ka is not None and ka == kb


# -- what Oculiz opened (the Windows rule, and a second look on macOS) ----------------------------------------------

_lock = threading.Lock()
OPENED: list[dict] = []  # {"key", "at", "window": {...}, "title": str}


def _recent(now: float) -> list[dict]:
    with _lock:
        OPENED[:] = [o for o in OPENED if now - o["at"] <= REMEMBER_S]
        return list(OPENED)


def note_opened(url: str, get=None, *, sleep: Callable[[float], None] = time.sleep, wait: bool = False) -> None:
    """After an open: remember the browser window that came up for it, and its title once the page has loaded."""
    key = page_key(url)
    if key is None:
        return

    def run() -> None:
        sleep(SETTLE_S)
        try:
            P = (get or _platform)()
            front = P.windows().front or {}
        except Exception:
            return
        if _browser(front) and front.get("hwnd"):
            with _lock:
                OPENED.append({"key": key, "at": time.time(), "window": dict(front),
                               "title": str(front.get("title") or "")})

    if wait:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="oculiz-tab-note").start()


# -- finding and showing ------------------------------------------------------------------------------------------------

def _platform():
    from . import platform

    return platform.get()


def _browser(w: dict) -> bool:
    return str((w or {}).get("bundle_id") or (w or {}).get("process") or "") in BROWSER_KEYS


def _frontmost_of_its_app(win: dict, stack: list) -> bool:
    pid = win.get("pid")
    first = next((w for w in stack if w.get("pid") == pid), None)
    return first is not None and first.get("hwnd") == win.get("hwnd")


def find(url: str, get=None) -> Optional[dict]:
    """The browser window already showing this page (its browser's frontmost window), or None."""
    key = page_key(url)
    if key is None:
        return None
    P = (get or _platform)()
    try:
        stack = [w for w in (P.windows().stack or []) if _browser(w)]
    except Exception:
        return None
    for w in stack:  # macOS: read each browser window's page (Accessibility; nothing on Windows yet)
        try:
            page = P.browser_page(w)
        except Exception:
            page = None
        if page and page.get("url") and page_key(page["url"]) == key and _frontmost_of_its_app(w, stack):
            return w
    by_hwnd = {w.get("hwnd"): w for w in stack}
    for o in reversed(_recent(time.time())):  # what Oculiz opened: the window is still there, still on that page
        w = by_hwnd.get(o["window"].get("hwnd"))
        if o["key"] == key and w is not None and str(w.get("title") or "") == o["title"] and o["title"] \
                and _frontmost_of_its_app(w, stack):
            return w
    return None


def reuse(url: str, get=None) -> bool:
    """True when a tab already showing this page was brought to the front (then nothing new opens)."""
    w = find(url, get)
    if w is None:
        return False
    P = (get or _platform)()
    show = getattr(P, "show_window", None)
    if show is None:
        return False
    try:
        return bool(show(w))
    except Exception:
        return False
