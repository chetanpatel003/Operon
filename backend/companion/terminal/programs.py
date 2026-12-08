"""The only programs Oculiz's executors may start, by name, each with an
argument list built by code (never a shell, never a command string). The
T2 never-run test (tests/terminal_guard.py) fails any other process start.

One process is not in these tables: an approved Files script runs in Oculiz's
own backend again (platform/script.py, "--run-script"), fenced by
script_child.py, after the user confirms a card that shows all of it."""

from __future__ import annotations

MAC = {
    "open": ("/usr/bin/open",),                 # open a document, folder, web page or app; reveal (-R)
    "brew": ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"),  # install / uninstall / upgrade (tier 3)
    "mdfind": ("/usr/bin/mdfind",),             # Spotlight search by name
    "sw_vers": ("/usr/bin/sw_vers",),
    "pmset": ("/usr/bin/pmset",),               # -g batt (read); sleepnow (the power pack, after its card)
    # Phase 9: reads
    "system_profiler": ("/usr/sbin/system_profiler",),
    "softwareupdate": ("/usr/sbin/softwareupdate",),  # -l only
    "tmutil": ("/usr/bin/tmutil",),             # status, latestbackup, destinationinfo; startbackup (asks)
    "fdesetup": ("/usr/bin/fdesetup",),         # status
    "socketfilterfw": ("/usr/libexec/ApplicationFirewall/socketfilterfw",),  # --getglobalstate
    "diskutil": ("/usr/sbin/diskutil",),        # list, info; eject
    "ping": ("/sbin/ping",),
    "networkQuality": ("/usr/bin/networkQuality",),
    # Phase 9: changes and devices
    "networksetup": ("/usr/sbin/networksetup",),  # Wi-Fi power only
    "caffeinate": ("/usr/bin/caffeinate",),
    "screencapture": ("/usr/sbin/screencapture",),
    "lsof": ("/usr/sbin/lsof",),
    "lp": ("/usr/bin/lp",),
    "lpstat": ("/usr/bin/lpstat",),
}
WINDOWS = {
    "explorer": ("explorer.exe",),              # open a folder; /select, to reveal
    "winget": ("winget.exe", "winget"),         # install / uninstall / upgrade (tier 3)
    # Phase 9
    "ping": ("ping.exe",),
    "powercfg": ("powercfg.exe",),              # /batteryreport into a temp file
    "manage-bde": ("manage-bde.exe",),          # -status
    "shutdown": ("shutdown.exe",),              # restart, shut down, sign out (after the card and countdown)
    "fhmanagew": ("FhManagew.exe",),            # -backupnow
    "mpcmdrun": ("MpCmdRun.exe",),              # a Defender quick scan
    "netsh": ("netsh.exe",),                    # wlan show interfaces only (never "key=")
}
ALLOWED_NAMES = frozenset(MAC) | frozenset(WINDOWS) | frozenset(
    p.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower() for ps in (*MAC.values(), *WINDOWS.values()) for p in ps)


def path(name: str, win: bool = False) -> str:
    """The program to start for `name`: its fixed path (macOS) or executable name (Windows)."""
    return (WINDOWS if win else MAC)[name.lower() if win else name][0]
