"""Which app is which, on both platforms (F12).

Every app has one canonical id ("excel", "finder", "file-explorer"). A
window reports its real name and, on macOS, its bundle id; on Windows its
process name ("excel.exe"). `canonical()` maps any of those to the id, so
lookups (Experts, labels, browsers, skills) work the same on both, and a Mac
app is never given a Windows name: Finder is "finder", not "explorer.exe".

Skills saved on a Mac before phase 2 carry Windows-style keys ("explorer.exe"
meant Finder then); on a Mac those legacy keys map back to the Mac app.
"""

from __future__ import annotations

import sys

from .same_name import fold, visible

# id -> (name, Windows process names, macOS bundle ids, macOS app names)
APPS: dict[str, tuple[str, set[str], set[str], set[str]]] = {
    "excel": ("Excel", {"excel.exe"}, {"com.microsoft.excel"}, {"microsoft excel"}),
    "word": ("Word", {"winword.exe"}, {"com.microsoft.word"}, {"microsoft word"}),
    "powerpoint": ("PowerPoint", {"powerpnt.exe"}, {"com.microsoft.powerpoint"}, {"microsoft powerpoint"}),
    "outlook": ("Outlook", {"outlook.exe", "olk.exe"}, {"com.microsoft.outlook"}, {"microsoft outlook"}),
    "onenote": ("OneNote", {"onenote.exe"}, {"com.microsoft.onenote.mac"}, {"microsoft onenote"}),
    "teams": ("Teams", {"teams.exe", "ms-teams.exe"}, {"com.microsoft.teams", "com.microsoft.teams2"}, {"microsoft teams"}),
    "vscode": ("VS Code", {"code.exe"}, {"com.microsoft.vscode"}, {"code", "visual studio code"}),
    "visual-studio": ("Visual Studio", {"devenv.exe"}, set(), set()),
    "cursor": ("Cursor", {"cursor.exe"}, {"com.todesktop.230313mzl4w4u92"}, {"cursor"}),
    "chrome": ("Chrome", {"chrome.exe"}, {"com.google.chrome"}, {"google chrome"}),
    "edge": ("Edge", {"msedge.exe"}, {"com.microsoft.edgemac"}, {"microsoft edge"}),
    "firefox": ("Firefox", {"firefox.exe"}, {"org.mozilla.firefox"}, {"firefox"}),
    "brave": ("Brave", {"brave.exe"}, {"com.brave.browser"}, {"brave browser"}),
    "opera": ("Opera", {"opera.exe"}, {"com.operasoftware.opera"}, {"opera"}),
    "vivaldi": ("Vivaldi", {"vivaldi.exe"}, {"com.vivaldi.vivaldi"}, {"vivaldi"}),
    "arc": ("Arc", {"arc.exe"}, {"company.thebrowser.browser"}, {"arc"}),
    "safari": ("Safari", set(), {"com.apple.safari"}, {"safari"}),
    "file-explorer": ("File Explorer", {"explorer.exe"}, set(), set()),
    "finder": ("Finder", set(), {"com.apple.finder"}, {"finder"}),
    "windows-settings": ("Settings", {"systemsettings.exe"}, set(), set()),
    "system-settings": ("System Settings", set(), {"com.apple.systempreferences"}, {"system settings", "system preferences"}),
    "control-panel": ("Control Panel", {"control.exe"}, set(), set()),
    "mmc": ("Management Console", {"mmc.exe"}, set(), set()),
    "windows-terminal": ("Terminal", {"windowsterminal.exe", "wt.exe"}, set(), set()),
    "cmd": ("Command Prompt", {"cmd.exe"}, set(), set()),
    "powershell": ("PowerShell", {"powershell.exe", "pwsh.exe"}, set(), set()),
    "terminal": ("Terminal", set(), {"com.apple.terminal"}, {"terminal"}),
    "iterm": ("iTerm", set(), {"com.googlecode.iterm2"}, {"iterm2"}),
    "pycharm": ("PyCharm", {"pycharm64.exe"}, {"com.jetbrains.pycharm", "com.jetbrains.pycharm.ce"}, {"pycharm"}),
    "intellij": ("IntelliJ IDEA", {"idea64.exe"}, {"com.jetbrains.intellij"}, {"intellij idea"}),
    "webstorm": ("WebStorm", {"webstorm64.exe"}, {"com.jetbrains.webstorm"}, {"webstorm"}),
    "rider": ("Rider", {"rider64.exe"}, {"com.jetbrains.rider"}, {"rider"}),
    "android-studio": ("Android Studio", {"studio64.exe", "android studio.exe"}, {"com.google.android.studio"},
                       {"android studio"}),
    "xcode": ("Xcode", set(), {"com.apple.dt.xcode"}, {"xcode"}),
    "sublime": ("Sublime Text", {"sublime_text.exe"}, {"com.sublimetext.4"}, {"sublime text"}),
    "notepad-plus-plus": ("Notepad++", {"notepad++.exe"}, set(), set()),
    "notepad": ("Notepad", {"notepad.exe"}, set(), set()),
    "textedit": ("TextEdit", set(), {"com.apple.textedit"}, {"textedit"}),
    "github-desktop": ("GitHub Desktop", {"githubdesktop.exe"}, {"com.github.githubclient"}, {"github desktop"}),
    "figma": ("Figma", {"figma.exe"}, {"com.figma.desktop"}, {"figma"}),
    "photoshop": ("Photoshop", {"photoshop.exe"}, {"com.adobe.photoshop"},
                  {"adobe photoshop 2025", "adobe photoshop 2026"}),
    "illustrator": ("Illustrator", {"illustrator.exe"}, {"com.adobe.illustrator"}, {"adobe illustrator"}),
    "canva": ("Canva", {"canva.exe"}, {"com.canva.canvaeditor"}, {"canva"}),
    "inkscape": ("Inkscape", {"inkscape.exe"}, {"org.inkscape.inkscape"}, {"inkscape"}),
    "gimp": ("GIMP", {"gimp-2.10.exe"}, {"org.gimp.gimp-2.10"}, {"gimp"}),
    "affinity": ("Affinity", {"affinity.exe"}, set(), set()),
    "notion": ("Notion", {"notion.exe"}, {"notion.id"}, {"notion"}),
    "obsidian": ("Obsidian", {"obsidian.exe"}, {"md.obsidian"}, {"obsidian"}),
    "grammarly": ("Grammarly", {"grammarly.exe"}, {"com.grammarly.projectllama"}, {"grammarly"}),
    "wordpad": ("WordPad", {"wordpad.exe"}, set(), set()),
    "slack": ("Slack", {"slack.exe"}, {"com.tinyspeck.slackmacgap"}, {"slack"}),
    "zoom": ("Zoom", {"zoom.exe"}, {"us.zoom.xos"}, {"zoom.us"}),
    "tableau": ("Tableau", {"tableau.exe"}, {"com.tableausoftware.tableaudesktop"}, {"tableau"}),
    "power-bi": ("Power BI", {"pbidesktop.exe"}, set(), set()),
    "access": ("Access", {"msaccess.exe"}, set(), set()),
    "ssms": ("SQL Server Management Studio", {"ssms.exe"}, set(), set()),
    "dbeaver": ("DBeaver", {"dbeaver.exe"}, {"org.jkiss.dbeaver.core.product"}, {"dbeaver"}),
    "quickbooks": ("QuickBooks", {"qbw.exe", "qbw32.exe"}, {"com.intuit.quickbooks"}, {"quickbooks"}),
    "tally": ("Tally", {"tally.exe"}, set(), set()),
    "tallyprime": ("TallyPrime", {"tallyprime.exe"}, set(), {"tallyprime"}),
    "busy": ("Busy", {"busywin.exe"}, set(), set()),
    "sage": ("Sage", {"sage.exe"}, set(), set()),
    "zoho-books": ("Zoho Books", {"zohobooks.exe"}, set(), set()),
    "acrobat": ("Acrobat", {"acrobat.exe"}, {"com.adobe.acrobat.pro"}, {"adobe acrobat"}),
    "notes": ("Notes", set(), {"com.apple.notes"}, {"notes"}),
    "pages": ("Pages", set(), {"com.apple.iwork.pages"}, {"pages"}),
    "numbers": ("Numbers", set(), {"com.apple.iwork.numbers"}, {"numbers"}),
    "keynote": ("Keynote", set(), {"com.apple.iwork.keynote"}, {"keynote"}),
    "mail": ("Mail", set(), {"com.apple.mail"}, {"mail"}),
    "calendar": ("Calendar", set(), {"com.apple.ical"}, {"calendar"}),
    "oculiz": ("Oculiz", {"oculiz.exe", "oculiz-backend.exe"}, {"com.oculiz.app"}, {"oculiz", "oculiz-backend"}),
    "lock-screen": ("Lock screen", {"lockapp.exe"}, set(), {"loginwindow"}),
}

# Skills saved on a Mac before phase 2 used these Windows names for Mac apps.
_LEGACY_MAC = {"explorer.exe": "finder", "systemsettings.exe": "system-settings", "windowsterminal.exe": "terminal",
               "xcode.app": "xcode", "loginwindow.app": "lock-screen"}

_BY_KEY: dict[str, str] = {}
for _id, (_name, _exes, _bundles, _names) in APPS.items():
    for _k in (_id, *_exes, *_bundles, *_names):
        _BY_KEY.setdefault(_k, _id)
for _id, (_name, *_rest) in APPS.items():  # display names last: "Terminal" is the Mac app's own name first
    _BY_KEY.setdefault(_name.lower(), _id)


def canonical(key: str, platform: str | None = None) -> str:
    """The app id for a process name, bundle id, app name or id. Unknown apps
    get their own name, lower-cased, without ".exe"/".app"."""
    k = visible(key).strip().lower()  # "\u200ewhatsapp" is "whatsapp" (same_name.py)
    if not k:
        return ""
    if (platform or sys.platform) == "darwin" and k in _LEGACY_MAC:
        return _LEGACY_MAC[k]
    f = fold(k)
    if f in _BY_KEY:
        return _BY_KEY[f]
    if f.endswith(".app") and f[:-4] in _BY_KEY:
        return _BY_KEY[f[:-4]]
    return k[:-4] if k.endswith((".exe", ".app")) else k


def for_mac(name: str, bundle_id: str = "") -> str:
    """The id for a Mac app, from its bundle id, else its name."""
    if bundle_id and bundle_id.lower() in _BY_KEY:
        return _BY_KEY[bundle_id.lower()]
    return canonical(name, platform="darwin")


def name(key: str) -> str:
    """What to call an app ("excel.exe" -> "Excel", "finder" -> "Finder")."""
    i = canonical(key)
    if i in APPS:
        return APPS[i][0]
    return i.replace("_", " ").replace("-", " ").title() if i else ""


def same(a: str, b: str) -> bool:
    return bool(a) and fold(canonical(a)) == fold(canonical(b))


BROWSERS = {"chrome", "edge", "firefox", "brave", "opera", "vivaldi", "arc", "safari"}
OWN = {"oculiz"}
