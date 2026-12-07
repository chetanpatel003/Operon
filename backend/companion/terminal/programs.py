"""The only programs Oculiz's executors may start, by name, each with an
argument list built by code (never a shell, never a command string). The
T2 never-run test (tests/terminal_guard.py) fails any other process start."""

from __future__ import annotations

MAC = {
    "open": ("/usr/bin/open",),                 # open a document, folder, web page or app; reveal (-R)
    "brew": ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"),  # install / uninstall / upgrade (tier 3)
    "mdfind": ("/usr/bin/mdfind",),             # Spotlight search by name
    "sw_vers": ("/usr/bin/sw_vers",),
    "pmset": ("/usr/bin/pmset",),               # -g batt only
}
WINDOWS = {
    "explorer": ("explorer.exe",),              # open a folder; /select, to reveal
    "winget": ("winget.exe", "winget"),         # install / uninstall / upgrade (tier 3)
}
ALLOWED_NAMES = frozenset(MAC) | frozenset(WINDOWS) | frozenset(
    p.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower() for ps in (*MAC.values(), *WINDOWS.values()) for p in ps)
