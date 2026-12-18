"""The system's own Settings pages, by the names people use: one table for Windows and the Mac.

"Open display settings" opens that page. Changing a setting never comes here: "dark mode on", "use only my monitor" are
done in the background (platform/recipes.py) and no page opens.

With Settings (or Control Panel) already in front, "go to display settings" is clicked through in that window
(engine/loop._page_by_clicks, along `path`); the page's address is used when nothing is open yet, or when a name on the
path isn't on the screen (another language, a newer Windows)."""

from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Page:
    key: str        # what it is called when Oculiz speaks
    words: str      # a pattern: what people call it
    win: str        # its address on Windows
    mac: str = ""   # its System Settings pane ("" : no such page there)
    path: tuple = ()  # the names to click in Windows' Settings, outermost first
    bare: bool = False  # understood without the word "settings" ("open personalisation")


_NET, _SYS, _PERS, _DEV = "Network & internet", "System", "Personalization", "Bluetooth & devices"
PAGES = (
    Page("Control Panel", r"(?:the\s+)?control\s+panels?", "control.exe", "", (), True),
    Page("Settings", r"(?:(?:windows|system|pc|computer|laptop|mac)\s+)?(?:settings|preferences)", "ms-settings:", "com.apple.systempreferences", (), True),
    Page("advanced display", r"advanced\s+(?:display|screen)|refresh\s+rate", "ms-settings:display-advanced",
         "com.apple.Displays-Settings.extension", (_SYS, "Display", "Advanced display")),
    Page("display", r"(?:display|screen|monitor)s?|(?:screen\s+)?resolution|brightness|multiple\s+displays", "ms-settings:display",
         "com.apple.Displays-Settings.extension", (_SYS, "Display")),
    Page("night light", r"night\s+(?:light|shift)", "ms-settings:nightlight", "com.apple.Displays-Settings.extension",
         (_SYS, "Display", "Night light")),
    Page("sound", r"sounds?|audio|volume|speakers?|microphone", "ms-settings:sound", "com.apple.Sound-Settings.extension", (_SYS, "Sound"), True),
    Page("notifications", r"notifications?|do\s+not\s+disturb|focus", "ms-settings:notifications",
         "com.apple.Notifications-Settings.extension", (_SYS, "Notifications")),
    Page("power", r"power(?:\s+(?:and|&)\s+(?:battery|sleep))?|battery|sleep", "ms-settings:powersleep",
         "com.apple.Battery-Settings.extension", (_SYS, "Power & battery")),
    Page("storage", r"storage|disk\s+space", "ms-settings:storagesense", "com.apple.settings.Storage", (_SYS, "Storage")),
    Page("multitasking", r"multi-?tasking|snap(?:ping)?", "ms-settings:multitasking", "com.apple.Desktop-Settings.extension",
         (_SYS, "Multitasking")),
    Page("about this PC", r"about(?:\s+(?:this|my)\s+(?:pc|computer|mac|laptop))?|(?:pc|device|system)\s+(?:info|information|specs?|specifications?)",
         "ms-settings:about", "com.apple.SystemProfiler.AboutExtension", (_SYS, "About")),
    Page("Bluetooth", r"bluetooth(?:\s+(?:and|&)\s+devices)?", "ms-settings:bluetooth", "com.apple.BluetoothSettings",
         (_DEV,), True),
    Page("printers", r"printers?(?:\s+(?:and|&)\s+scanners?)?|scanners?", "ms-settings:printers",
         "com.apple.Print-Scan-Settings.extension", (_DEV, "Printers & scanners"), True),
    Page("mouse", r"mouse", "ms-settings:mousetouchpad", "com.apple.Mouse-Settings.extension", (_DEV, "Mouse")),
    Page("touchpad", r"touch\s?pad|track\s?pad", "ms-settings:devices-touchpad", "com.apple.Trackpad-Settings.extension",
         (_DEV, "Touchpad")),
    Page("Wi-Fi", r"wi-?\s?fi|wireless", "ms-settings:network-wifi", "com.apple.wifi-settings-extension", (_NET, "Wi-Fi"), True),
    Page("VPN", r"vpn", "ms-settings:network-vpn", "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension", (_NET, "VPN")),
    Page("mobile hotspot", r"(?:mobile\s+)?hot\s?spot", "ms-settings:network-mobilehotspot", "com.apple.Sharing-Settings.extension",
         (_NET, "Mobile hotspot")),
    Page("network", r"(?:network|internet)(?:\s+(?:and|&)\s+(?:internet|network))?|ethernet", "ms-settings:network-status",
         "com.apple.Network-Settings.extension", (_NET,)),
    Page("background", r"(?:desktop\s+)?(?:background|wallpaper)", "ms-settings:personalization-background",
         "com.apple.Wallpaper-Settings.extension", (_PERS, "Background")),
    Page("colours", r"colou?rs?|dark\s+mode|accent\s+colou?r", "ms-settings:colors", "com.apple.Appearance-Settings.extension",
         (_PERS, "Colors")),
    Page("themes", r"themes?", "ms-settings:themes", "com.apple.Appearance-Settings.extension", (_PERS, "Themes")),
    Page("lock screen", r"lock\s?screen|screen\s?saver", "ms-settings:lockscreen", "com.apple.Lock-Screen-Settings.extension",
         (_PERS, "Lock screen")),
    Page("taskbar", r"task\s?bar|dock", "ms-settings:taskbar", "com.apple.Desktop-Settings.extension", (_PERS, "Taskbar")),
    Page("Start menu", r"start(?:\s+menu)?", "ms-settings:personalization-start", "", (_PERS, "Start")),
    Page("personalisation", r"personali[sz]ation|appearance", "ms-settings:personalization",
         "com.apple.Appearance-Settings.extension", (_PERS,), True),
    Page("default apps", r"default\s+(?:apps?|browser|programs?)", "ms-settings:defaultapps", "com.apple.Desktop-Settings.extension",
         ("Apps", "Default apps"), True),
    Page("startup apps", r"start-?\s?up\s+(?:apps?|programs?)|login\s+items", "ms-settings:startupapps",
         "com.apple.LoginItems-Settings.extension", ("Apps", "Startup"), True),
    Page("installed apps", r"(?:installed\s+)?apps?(?:\s+(?:and|&)\s+features)?|installed\s+programs?", "ms-settings:appsfeatures", "",
         ("Apps", "Installed apps")),
    Page("accounts", r"(?:user\s+)?accounts?|(?:my|your)\s+info", "ms-settings:yourinfo", "com.apple.Users-Groups-Settings.extension",
         ("Accounts",)),
    Page("sign-in options", r"sign-?\s?in(?:\s+options)?|password|fingerprint|face\s+recognition", "ms-settings:signinoptions",
         "com.apple.Touch-ID-Settings.extension", ("Accounts", "Sign-in options")),
    Page("date and time", r"(?:date|time)(?:\s+(?:and|&)\s+(?:time|date))?|time\s?zone|clock", "ms-settings:dateandtime",
         "com.apple.Date-Time-Settings.extension", ("Time & language", "Date & time")),
    Page("language", r"language(?:\s+(?:and|&)\s+region)?|region|keyboard\s+(?:language|layout)", "ms-settings:regionlanguage",
         "com.apple.Localization-Settings.extension", ("Time & language", "Language & region")),
    Page("keyboard", r"keyboard|typing", "ms-settings:typing", "com.apple.Keyboard-Settings.extension", ("Time & language", "Typing")),
    Page("gaming", r"gaming|game\s+mode", "ms-settings:gaming-gamemode", "com.apple.Game-Center-Settings.extension", ("Gaming", "Game Mode")),
    Page("accessibility", r"accessibility|ease\s+of\s+access", "ms-settings:easeofaccess", "com.apple.Accessibility-Settings.extension",
         ("Accessibility",), True),
    Page("camera privacy", r"camera(?:\s+(?:privacy|access|permissions?))?", "ms-settings:privacy-webcam",
         "com.apple.settings.PrivacySecurity.extension", ("Privacy & security", "Camera")),
    Page("privacy", r"privacy(?:\s+(?:and|&)\s+security)?|security", "ms-settings:privacy",
         "com.apple.settings.PrivacySecurity.extension", ("Privacy & security",)),
    Page("Windows Update" if sys.platform == "win32" else "Software Update", r"(?:windows|software|system)\s+updates?|updates?", "ms-settings:windowsupdate",
         "com.apple.Software-Update-Settings.extension", ("Windows Update",)),
)
_BY_KEY = {p.key.lower(): p for p in PAGES}
_ASK = re.compile(r"^(?:open(?:\s+up)?|show(?:\s+me)?|go\s+(?:in)?to|take\s+me\s+to|bring\s+up|pull\s+up|launch|switch\s+to|click(?:\s+on)?)\s+"
                  r"(?:the\s+|my\s+)?(?P<x>.+?)$|^(?P<y>.+?)\s+(?:kholo|khol\s+do|dikhao)$")
_WORD = re.compile(r"\s+(?:settings?|preferences|options?|page|panel|section)(?:\s+page)?$|\s+in\s+(?:the\s+)?(?:settings|control\s+panel)$")


def page(key: str) -> Optional[Page]:
    return _BY_KEY.get((key or "").lower())


def match(s: str, inside: bool = False) -> Optional[str]:
    """The page's key for "open display settings", "go to personalisation", "wifi settings kholo"; None for anything
    else. A name that could also be an app or a thing ("open camera", "open storage") needs the word "settings",
    unless a Settings window is in front (inside): "go to storage" then means that page."""
    m = _ASK.match(s)
    if not m:
        return None
    x = re.sub(r"^(?:the|my)\s+", "", (m.group("x") or m.group("y")).strip())
    said = inside
    for p in PAGES[:2]:  # the whole thing: Control Panel, Settings
        if re.fullmatch(p.words, x):
            return p.key
    x = re.sub(r"^(?:settings?|control\s+panel)\s+(?:for|of)\s+(?:the\s+|my\s+)?", "settings of ", x)
    if x.startswith("settings of "):
        x, said = x[len("settings of "):], True
    while _WORD.search(x):
        x, said = _WORD.sub("", x).strip(), True
    x = re.sub(r"^(?:windows|system)\s+(?=\w+$)(?!updates?$)", "", x)
    return next((p.key for p in PAGES[2:] if (said or p.bare or "windows update" == x) and re.fullmatch(p.words, x)), None)


# -- the window --------------------------------------------------------------------------------------------------------------
# Control Panel is a File Explorer window; inside it the title is the section's
_CONTROL = re.compile(r"control panel|^(?:system and security|network and internet|hardware and sound|programs|user accounts|"
                      r"appearance and personali[sz]ation|clock and region|ease of access|network and sharing cent(?:er|re)|"
                      r"devices and printers|power options|programs and features)$")


def _spell(name: str) -> str:
    """One spelling: Windows says "Personalisation" and "Colours" in British English, "Personalization" in American."""
    n = " ".join((name or "").split()).casefold().replace("&", "and")
    return re.sub(r"isation\b", "ization", re.sub(r"(?<=col)our", "or", n))


def same(a: str, b: str) -> bool:
    return bool(a) and _spell(a) == _spell(b)


def is_settings(w: Optional[dict]) -> str:
    """"settings", "control" or "": what kind of settings window this is."""
    w = w or {}
    names = {str(w.get(k) or "").lower().removesuffix(".exe") for k in ("process", "app", "bundle_id")}
    title = str(w.get("title") or "").strip().lower()
    if names & {"systemsettings", "system settings", "system preferences", "com.apple.systempreferences"} \
            or ("applicationframehost" in names and title == "settings"):
        return "settings"
    if "explorer" in names and _CONTROL.search(title):
        return "control"
    return ""


def in_front() -> str:
    from .. import platform

    try:
        return is_settings(platform.get().windows().front)
    except Exception:
        return ""


def open_page(key: str, wait_s: float = 3.0) -> bool:
    """Open the page and bring its window forward. False: this system has no such page."""
    from .. import platform
    from . import proc

    p = page(key)
    if p is None:
        return False
    if sys.platform == "win32":
        proc.startfile(p.win)
    else:
        if not p.mac:
            return False
        address = ["-b", p.mac] if p.key == "Settings" else [f"x-apple.systempreferences:{p.mac}"]
        return proc.run(["/usr/bin/open", *address], timeout=10).returncode == 0
    want, t_end = "control" if p.key == "Control Panel" else "settings", time.monotonic() + wait_s
    while time.monotonic() < t_end:
        try:
            P = platform.get()
            w = next((w for w in P.windows().stack or () if is_settings(w) == want), None)
            if w is not None:
                P.show_window(w)
                return True
        except Exception:
            return True  # opened; only the bringing forward failed
        time.sleep(0.15)
    return True


_PRESS = {"listitem", "treeitem", "link", "button", "tab", "option", "hyperlink", "row"}


def here(controls) -> str:
    """The page a Settings window is on: the last of the buttons in its title line ("Personalisation > Taskbar").
    Pressing that one does nothing (live, 18 Dec: it was pressed on the way to Taskbar, and the click "failed")."""
    boxed = [c for c in controls if c.box and len(c.box) == 4]
    if not boxed:
        return ""
    top = min(c.box[1] for c in boxed)
    title = next((c for c in boxed if (c.role or "") == "text" and _spell(c.name) == "settings"), None)
    line = [c for c in boxed if (c.role or "") == "button" and title is not None and c.box[1] >= title.box[1] + 10
            and c.box[1] - top < 110 and c.box[3] >= 30 and c.name]
    if not line:
        return ""
    first = min(c.box[1] for c in line)
    return max((c for c in line if c.box[1] - first < 12), key=lambda c: c.box[0]).name


def on_screen(controls, name: str, loose: bool = False):
    """The control that opens `name` in a Settings window: its own name, or that name followed by its description
    ("Display Monitors, brightness, night light"). None when it isn't there, or two are equally likely.
    loose: the name anywhere in a link's words ("network" in "Network and Internet"), for Control Panel."""
    n = _spell(name)
    # A switch never opens a page. Live, 19 Dec: Night light's row has its switch and its arrow, both called "Night
    # light", and "go to night light settings" pressed the switch, turning Night light on.
    hits = [c for c in controls if (c.role or "").lower().replace(" ", "") in _PRESS and not c.secure
            and not {"disabled", "on", "off", "checked"} & set(c.state or ())]
    tests = [lambda t: t == n, lambda t: t.startswith((n + " ", n + ","))]
    if loose:
        hits = [c for c in hits if (c.role or "").lower() in ("link", "hyperlink", "listitem")]
        tests.append(lambda t: re.search(rf"\b{re.escape(n)}\b", t) is not None)
    for test in tests:
        got = [c for c in hits if test(_spell(c.name))]
        if got:
            return got[0] if len(got) == 1 or len({c.name for c in got}) == 1 else None
    return None
