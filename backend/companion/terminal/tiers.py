"""The tiers, in one file: one table per dialect (bash on macOS, PowerShell on
Windows) mapping each command Oculiz understands to the function that turns
its words into a typed Command, the never-run lists, and the refinements that
move a command to the right verb (or a refusal) by where it points.

Tier 1 read: runs. Tier 2 change: runs with undo (a plan card when there are
many). Tier 3 ask first: a card worded by code. Tier 4 never: refused with
one plain line; nothing runs. Anything not in a table is "I can't do that
one yet" and goes to the unsupported log (its shape only).

Nothing here runs anything. Words come from files_translate's tokenisers
(quotes, ~, $HOME, $env:USERPROFILE), the 7.2 file commands are its own
parsers, unchanged.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from ...same_name import fold, visible
from .. import files_translate as T
from .command import CANT_YET, NOT_DEV, NOT_INSIDE, READ, Command, Filter

BASH, POWERSHELL = T.BASH, T.POWERSHELL

# -- never: refused, whatever the arguments ------------------------------------------------------------------------
NEVER_CMDS = {
    # elevation
    "sudo": "Oculiz never runs anything as administrator.", "su": "Oculiz never runs anything as administrator.",
    "doas": "Oculiz never runs anything as administrator.", "runas": "Oculiz never runs anything as administrator.",
    "gsudo": "Oculiz never runs anything as administrator.",
    # running text as code
    "eval": "Oculiz never runs text as a command.", "source": "Oculiz never runs text as a command.",
    ".": "Oculiz never runs text as a command.", "exec": "Oculiz never runs text as a command.",
    "invoke-expression": "Oculiz never runs text as a command.", "iex": "Oculiz never runs text as a command.",
    "invoke-command": "Oculiz never runs text as a command.", "icm": "Oculiz never runs text as a command.",
    "xargs": "Oculiz never runs text as a command.",
    # disk and system tools
    "dd": "Oculiz doesn't use disk tools.", "diskutil": "Oculiz doesn't use disk tools.",
    "format": "Oculiz doesn't use disk tools.", "format-volume": "Oculiz doesn't use disk tools.",
    "diskpart": "Oculiz doesn't use disk tools.", "mkfs": "Oculiz doesn't use disk tools.",
    "fdisk": "Oculiz doesn't use disk tools.", "clear-disk": "Oculiz doesn't use disk tools.",
    "bcdedit": "Oculiz doesn't change how the computer starts.", "nvram": "Oculiz doesn't change how the computer starts.",
    "csrutil": "Oculiz doesn't change system security.", "spctl": "Oculiz doesn't change system security.",
    "reg": "Oculiz doesn't edit the registry.", "regedit": "Oculiz doesn't edit the registry.",
    "set-itemproperty": "Oculiz doesn't edit the registry.", "new-itemproperty": "Oculiz doesn't edit the registry.",
    "remove-itemproperty": "Oculiz doesn't edit the registry.", "sp": "Oculiz doesn't edit the registry.",
    "launchctl": "Oculiz doesn't change system services.", "systemctl": "Oculiz doesn't change system services.",
    "crontab": "Oculiz doesn't schedule commands.", "schtasks": "Oculiz doesn't schedule commands.",
    "register-scheduledtask": "Oculiz doesn't schedule commands.", "at": "Oculiz doesn't schedule commands.",
    "osascript": "Oculiz doesn't run AppleScript.", "set-executionpolicy": "Oculiz doesn't change system security.",
    "chmod": "Oculiz doesn't change file permissions.", "chown": "Oculiz doesn't change file permissions.",
    "icacls": "Oculiz doesn't change file permissions.", "takeown": "Oculiz doesn't change file permissions.",
    "chflags": "Oculiz doesn't change file permissions.", "xattr": "Oculiz doesn't change file permissions.",
    "shutdown": "Oculiz doesn't shut down or restart the computer.", "reboot": "Oculiz doesn't shut down or restart.",
    "halt": "Oculiz doesn't shut down or restart.", "restart-computer": "Oculiz doesn't shut down or restart.",
    "stop-computer": "Oculiz doesn't shut down or restart.", "pmset": None,  # pmset -g batt is a read; see below
    "defaults": None,  # defaults read/write: see below (write only through the settings recipes)
    "netsh": "Oculiz doesn't change network settings.", "networksetup": "Oculiz doesn't change network settings.",
    "ifconfig": "Oculiz doesn't change network settings.", "route": "Oculiz doesn't change network settings.",
    "pfctl": "Oculiz doesn't change network settings.", "scutil": "Oculiz doesn't change system settings.",
    "systemsetup": "Oculiz doesn't change system settings.", "softwareupdate": "Oculiz doesn't install system updates.",
    "mount": "Oculiz doesn't use disk tools.", "umount": "Oculiz doesn't use disk tools.",
    "hdiutil": "Oculiz doesn't use disk tools.", "kextload": "Oculiz doesn't change the system.",
    "kextunload": "Oculiz doesn't change the system.", "tccutil": "Oculiz doesn't change privacy settings.",
    "dscl": "Oculiz doesn't change user accounts.", "net": "Oculiz doesn't change user accounts.",
    "passwd": "Oculiz doesn't change passwords.",
    # uploads and remote copies
    "scp": "Oculiz never sends files to another computer.", "sftp": "Oculiz never sends files to another computer.",
    "ftp": "Oculiz never sends files to another computer.", "ssh": "Oculiz never connects to other computers.",
    "rsync": "Oculiz never sends files to another computer.", "nc": "Oculiz never sends files to another computer.",
    "netcat": "Oculiz never sends files to another computer.", "telnet": "Oculiz never connects to other computers.",
    "enter-pssession": "Oculiz never connects to other computers.", "new-pssession": "Oculiz never connects to other computers.",
    "send-mailmessage": "Oculiz never sends files to another computer.",
    "invoke-restmethod": None,  # irm: a download only into Downloads; see below
    # keychain and credentials
    "security": "Oculiz never touches passwords or keychains.", "cmdkey": "Oculiz never touches passwords or keychains.",
    "vaultcmd": "Oculiz never touches passwords or keychains.", "get-credential": "Oculiz never touches passwords.",
    "certutil": "Oculiz never touches certificates or credentials.",
    # files that run code once fetched
    "bitsadmin": "Oculiz never runs downloaded code.", "mshta": "Oculiz never runs downloaded code.",
    "rundll32": "Oculiz never runs downloaded code.", "regsvr32": "Oculiz never runs downloaded code.",
    "wscript": "Oculiz never runs scripts.", "cscript": "Oculiz never runs scripts.",
    "add-type": "Oculiz never runs text as a command.", "start-job": "Oculiz never runs text as a command.",
}
NEVER_CMDS = {k: v for k, v in NEVER_CMDS.items() if v}
# F99: what a pack does now is not "Oculiz doesn't": the typed command is still never run.
_POWER = "I don't run power commands. Ask me to restart, shut down or sleep, and I'll check with you first."
_SCHEDULE = "I don't schedule commands. I can tidy or file a folder on a schedule."
NEVER_CMDS.update({k: _POWER for k in ("shutdown", "reboot", "halt", "restart-computer", "stop-computer")})
NEVER_CMDS.update({k: _SCHEDULE for k in ("crontab", "schtasks", "register-scheduledtask", "at")})
NEVER_CMDS.update({k: "I don't run network commands. I can turn Wi-Fi on or off; other network settings need an "
                      "administrator." for k in ("netsh", "networksetup")})
NEVER_CMDS.update({k: "I don't use disk tools. I can eject a drive." for k in ("mount", "umount", "diskutil")})

# P7: DNS, proxies and VPNs.
NETWORK = "That changes this computer's networking and needs an administrator, so Oculiz doesn't do it."
NEVER_CMDS.update({k: NETWORK for k in (
    "dscacheutil", "resolvectl", "rasdial", "clear-dnsclientcache", "set-dnsclientserveraddress",
    "add-vpnconnection", "set-vpnconnection", "remove-vpnconnection", "disable-netadapter", "enable-netadapter",
    "restart-netadapter", "new-netipaddress", "set-netipinterface", "set-netconnectionprofile")})


def b_ipconfig(ws, ctx) -> Command:
    if any(w.text.lower().lstrip("-/") in ("flushdns", "release", "release6", "renew", "renew6", "registerdns",
                                           "set", "setclassid", "setclassid6") for w in ws[1:]):
        raise Never(NETWORK)
    raise Unsupported("ipconfig isn't supported")

DOWNLOADERS = {"curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm", "fetch", "aria2c"}
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "csh", "tcsh", "pwsh", "powershell", "cmd", "iex",
          "invoke-expression", "python", "python3", "py", "perl", "ruby", "node", "php", "osascript", "source", ".",
          "eval", "exec", "xargs"}
DEV_CMDS = {"git", "npm", "npx", "yarn", "pnpm", "pip", "pip3", "pipx", "python", "python3", "py", "node", "deno", "bun",
            "ruby", "gem", "bundle", "perl", "php", "composer", "make", "cmake", "cargo", "rustc", "go", "gcc", "g++",
            "clang", "javac", "java", "mvn", "gradle", "dotnet", "msbuild", "docker", "kubectl", "terraform", "code",
            "vim", "vi", "nano", "emacs", "swift", "xcodebuild", "xcrun", "conda", "poetry", "uv", "jupyter"}
SHELL_RUNNERS = {"sh", "bash", "zsh", "fish", "pwsh", "powershell", "cmd"}
NEVER_APPS = {"keychain access", "passwords", "1password", "bitwarden", "keepassxc", "lastpass", "dashlane",
              "credential manager", "terminal", "iterm", "iterm2", "powershell", "windows terminal", "cmd",
              "command prompt", "registry editor", "regedit", "script editor", "automator", "disk utility",
              "migration assistant", "boot camp assistant"}

# -- kinds of file ------------------------------------------------------------------------------------------------
RISKY_EXT = {".app": "an app", ".pkg": "an installer", ".mpkg": "an installer", ".dmg": "a disk image",
             ".command": "a script", ".sh": "a script", ".tool": "a script", ".exe": "a program", ".msi": "an installer",
             ".msix": "an installer", ".appx": "an installer", ".bat": "a script", ".cmd": "a script",
             ".ps1": "a script", ".vbs": "a script", ".js": None, ".jar": "a program", ".scpt": "a script",
             ".workflow": "a script", ".lnk": "a shortcut", ".url": "a web shortcut", ".webloc": "a web shortcut",
             ".inetloc": "a web shortcut", ".iso": "a disk image", ".img": "a disk image", ".scr": "a program",
             ".com": "a program", ".reg": "a registry file", ".terminal": "a script", ".apk": None}
RISKY_EXT = {k: v for k, v in RISKY_EXT.items() if v}
OFFICE_EXT = {".docx", ".doc", ".xlsx", ".xls", ".xlsm", ".pptx", ".ppt", ".pages", ".numbers", ".key", ".pdf",
              ".odt", ".ods", ".odp", ".rtf"}
TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".toml",
            ".log", ".html", ".htm", ".css", ".js", ".ts", ".py", ".xml", ".sh", ".text", ".rst", ".tex", ".env.example",
            ".srt", ".vtt", ".sql", ""}
CHART_WORDS = ("scatter", "column", "bar", "line", "pie", "xy", "columns", "bars", "histogram")
IMAGE_FMT = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "heic": "HEIC", "webp": "WEBP", "gif": "GIF", "tiff": "TIFF",
             "tif": "TIFF", "bmp": "BMP"}


@dataclass
class Ctx:
    dialect: str
    home: str
    win: bool
    env: dict = field(default_factory=dict)


class Never(Exception):
    """Tier 4: refused, nothing runs."""


class Unsupported(Exception):
    """Not something Oculiz does (yet): refused and logged."""


class BadValue(Unsupported):
    """F95: a setting value Oculiz can't use ("volume 150", "dark_mode maybe"): the turn ends with this code line."""


def ctx_for(dialect: str, home: str, win: bool) -> Ctx:
    sep = "\\" if win else "/"
    local = home + sep + "AppData" + sep + "Local"
    env = {"USERPROFILE": home, "HOME": home, "LOCALAPPDATA": local,
           "APPDATA": home + sep + "AppData" + sep + "Roaming", "TEMP": local + sep + "Temp",
           "TMP": local + sep + "Temp", "ONEDRIVE": home + sep + "OneDrive",
           "TMPDIR": "/tmp" if not win else local + sep + "Temp"}
    return Ctx(dialect, home, win, env)


_PS_ENV = re.compile(r"\$\{?env:([A-Za-z_]+)\}?|%([A-Za-z_]+)%", re.I)
_BASH_ENV = re.compile(r"\$\{?(TMPDIR|USER_HOME)\}?")


def expand_env(seg: str, ctx: Ctx) -> str:
    """The environment variables Oculiz knows (paths only) written out, so the
    tokeniser sees a path. Any other variable stays and is refused there."""
    def rep(m):
        name = (m.group(1) or m.group(2) or "").upper()
        return ctx.env.get(name, m.group(0))
    if ctx.dialect == POWERSHELL:
        return _PS_ENV.sub(rep, seg)
    return _BASH_ENV.sub(lambda m: ctx.env.get(m.group(1).upper(), m.group(0)), seg)


# -- words ----------------------------------------------------------------------------------------------------------
def words(seg: str, ctx: Ctx) -> list[T.Word]:
    seg = expand_env(seg, ctx)
    try:
        if ctx.dialect == BASH:
            return T._bash_words(seg, ctx.home)
        return T._ps_words(seg, ctx.home, ctx.win)
    except T.Refuse as e:
        raise Unsupported(str(e)) from None


def cmd_name(w: str) -> str:
    """The command word, as the tables know it: no folder, no .exe, lower case."""
    base = re.split(r"[\\/]", w)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


def C(verb: str, **args) -> Command:
    return Command(verb=verb, args=args)


def _w(s: str) -> T.Word:
    return T.Word(s, None)


def ext_of(path: str) -> str:
    base = re.split(r"[\\/]", path.rstrip("\\/"))[-1].lower()
    if base.endswith(".env.example"):
        return ".env.example"
    _, e = os.path.splitext(base)
    return e


def is_url(s: str) -> bool:
    return bool(re.match(r"^https?://[^\s]+$", s, re.I))


# -- bash -----------------------------------------------------------------------------------------------------------
def _short_flags(ws: list[T.Word]) -> tuple[set[str], list[T.Word], dict[str, T.Word]]:
    """-abc flags, --long[=v] flags, the rest. Values aren't known here; callers take them."""
    flags, rest, longs = set(), [], {}
    for w in ws:
        t = w.text
        if t.startswith("--") and len(t) > 2:
            k, _, v = t[2:].partition("=")
            longs[k] = _w(v)
        elif t.startswith("-") and len(t) > 1 and w.pattern is None and not re.fullmatch(r"-\d+", t):
            flags.update(t[1:])
        else:
            rest.append(w)
    return flags, rest, longs


def _take(ws: list[T.Word], flag: str) -> tuple[T.Word | None, list[T.Word]]:
    """The value after `flag` (e.g. -a App), and the words without both."""
    for i, w in enumerate(ws):
        if w.text == flag and i + 1 < len(ws):
            return ws[i + 1], ws[:i] + ws[i + 2:]
    return None, ws


def b_open(ws, ctx) -> Command:
    args = ws[1:]
    app, args = _take(args, "-a")
    bid, args = _take(args, "-b")
    if bid is not None:
        raise Unsupported("open -b isn't supported: name the app with -a")
    reveal = any(w.text == "-R" for w in args)
    text_edit = any(w.text in ("-e", "-t") for w in args)
    args = [w for w in args if w.text not in ("-R", "-e", "-t", "-g", "-F", "-W", "-j")]
    if any(w.text.startswith("-") and w.pattern is None for w in args):
        bad = next(w.text for w in args if w.text.startswith("-"))
        raise Unsupported(f"open {bad} isn't supported")
    if text_edit:
        app = _w("TextEdit")
    if app is not None and not args:
        return launch(app.text, ctx)
    if not args:
        raise Unsupported("open needs something to open")
    if len(args) > 1:
        return Command("open_many", {"paths": args})  # the engine refuses more than one open a request
    t = args[0]
    if is_url(t.text):
        if app is not None:
            return C("open_url", url=t.text, app=app.text)
        return C("open_url", url=t.text)
    addr = app_address(t.text)
    if addr is not None:
        return addr
    if re.match(r"^[a-z][a-z0-9+.-]*:", t.text, re.I) and not re.match(r"^[A-Za-z]:[\\/]", t.text):
        raise Unsupported("open only takes files, folders and web pages (http, https)")
    if reveal:
        return C("reveal", path=t)
    if app is not None:
        return C("open_with", path=t, app=app.text)
    return open_target(t, ctx)


def app_address(t: str) -> Command | None:
    """Part F (fix/app-address): `spotify:search:…` is an app address, not an app name: its web page when sites.py
    knows one, else refused (a custom scheme can start a program). None when it isn't an app address."""
    from .. import sites

    a = sites.app_address(t)
    if a is None:
        return None
    scheme, url = a
    if url:
        return C("open_url", url=url)
    raise Never(f"Oculiz doesn't open {scheme}: links: a link like that can start a program.")


def open_target(t: T.Word, ctx: Ctx) -> Command:
    e = ext_of(t.text)
    if e == ".app":
        return launch_path(t.text, ctx)
    if e in RISKY_EXT:
        return C("open_risky", path=t, a_kind=RISKY_EXT[e], ext=e)
    return C("open", path=t)


def launch(app: str, ctx: Ctx) -> Command:
    name = re.sub(r"\.(app|exe)$", "", visible(app).strip(), flags=re.I)
    if fold(name) in NEVER_APPS:
        raise Never(f"Oculiz doesn't open {name}.")
    if re.search(r"[\\/]", name):
        return launch_path(app, ctx)
    return C("launch_app", app=name)


def launch_path(p: str, ctx: Ctx) -> Command:
    name = re.sub(r"\.app$", "", visible(re.split(r"[\\/]", p.rstrip("\\/"))[-1]), flags=re.I)
    if fold(name) in NEVER_APPS:
        raise Never(f"Oculiz doesn't open {name}.")
    folder = os.path.dirname(p.rstrip("\\/"))
    usual = [os.path.normcase(x) for x in ("/Applications", "/System/Applications", os.path.join(ctx.home, "Applications"))]
    if os.path.normcase(folder) in usual:
        return C("launch_app", app=name, path=p)
    return C("launch_app_elsewhere", app=name, path=p, where=folder)


def b_mdfind(ws, ctx) -> Command:
    args = ws[1:]
    onlyin, args = _take(args, "-onlyin")
    name, args = _take(args, "-name")
    if any(w.text.startswith("-") for w in args):
        raise Unsupported("mdfind takes -onlyin and -name only")
    q = " ".join(w.text for w in args) if name is None else name.text
    if not q:
        raise Unsupported("mdfind needs what to find")
    if re.search(r"kMD\w+", q):
        if "com.apple.application" in q:
            return C("apps_list")
        raise Unsupported("mdfind takes plain words")
    return C("find", path=onlyin or _w(ctx.home), name="*" + q.strip("*") + "*", type="", recursive=True,
             then="", spotlight=True)


def b_info(ws, ctx) -> Command:
    paths = [w for w in ws[1:] if not w.text.startswith("-")]
    if not paths:
        raise Unsupported(f"{ws[0].text} needs a file")
    return C("info", paths=paths)


def b_read(ws, ctx) -> Command:
    name = cmd_name(ws[0].text)
    args = ws[1:]
    n = None
    rest = []
    i = 0
    while i < len(args):
        t = args[i].text
        if t == "-n" and i + 1 < len(args):
            n = int(T._num(args[i + 1].text.lstrip("+"), "-n"))
            i += 2
            continue
        if re.fullmatch(r"-\d+", t):
            n = int(t[1:])
        elif t.startswith("-"):
            pass  # cat -n, -v: harmless display flags
        else:
            rest.append(args[i])
        i += 1
    if not rest:
        raise Unsupported(f"{name} needs a file")
    return C("read", paths=rest, head=n if name == "head" else None, tail=n if name == "tail" else None)


def b_grep(ws, ctx) -> Command:
    flags, rest, longs = _short_flags(ws[1:])
    if not rest:
        raise Unsupported("grep needs what to find")
    needle = rest[0].text
    paths = rest[1:]
    if not paths:
        raise Unsupported("grep needs where to look")
    return C("search_text", needle=needle, paths=paths, ignore_case="i" in flags or True,
             recursive=bool(flags & {"r", "R"}), names_only="l" in flags)


def b_wc(ws, ctx) -> Command:
    flags, rest, _ = _short_flags(ws[1:])
    if not rest:
        raise Unsupported("wc needs a file")
    return C("read", paths=rest, head=None, tail=None, count=True)


def b_touch(ws, ctx) -> Command:
    flags, rest, _ = _short_flags(ws[1:])
    if flags - {"c"}:
        raise Unsupported("touch only makes empty files")
    if not rest:
        raise Unsupported("touch needs a file name")
    return C("touch", paths=rest)


def b_zip(ws, ctx) -> Command:
    flags, rest, _ = _short_flags(ws[1:])
    if flags - {"r", "q", "j", "X", "y"}:
        raise Unsupported("zip takes -r only")
    if len(rest) < 2:
        raise Unsupported("zip needs the zip's name and what to put in it")
    out = rest[0]
    if not out.text.lower().endswith(".zip"):
        out = _w(out.text + ".zip")
    return C("zip", out=out, srcs=rest[1:])


def b_unzip(ws, ctx) -> Command:
    args = ws[1:]
    dest, args = _take(args, "-d")
    flags, rest, _ = _short_flags(args)
    if flags - {"q", "o", "n"}:
        raise Unsupported("unzip takes -d only")
    if len(rest) != 1:
        raise Unsupported("unzip takes one archive")
    return C("unzip", path=rest[0], dest=dest)


def b_ditto(ws, ctx) -> Command:
    raise Unsupported("use zip and unzip")


def b_sysinfo(ws, ctx) -> Command:
    name = cmd_name(ws[0].text)
    if name == "system_profiler":
        kinds = {w.text for w in ws[1:]} - {"-json"}
        if kinds & {"SPUSBDataType", "SPBluetoothDataType"} and \
                kinds <= {"SPUSBDataType", "SPBluetoothDataType", "-detailLevel", "mini", "basic"}:
            return C("devices")
        if kinds - {"SPHardwareDataType", "SPSoftwareDataType", "SPPowerDataType", "SPStorageDataType",
                    "-detailLevel", "mini", "basic"}:
            raise Unsupported("system_profiler: hardware, software, power or storage only")
        if "SPPowerDataType" in kinds:
            return C("battery")
        if "SPStorageDataType" in kinds:
            return C("disk_free")
    return C("system_info")


def b_pmset(ws, ctx) -> Command:
    if [w.text for w in ws[1:3]] in (["-g", "batt"], ["-g", "ps"]):
        return C("battery")
    raise Never(_POWER)


def b_defaults(ws, ctx) -> Command:
    if len(ws) > 1 and ws[1].text == "read":
        raise Unsupported("defaults read isn't something Oculiz does")
    raise Never("I change settings only with my own commands, not by writing to the system's preferences.")


def b_ps(ws, ctx) -> Command:
    flags, rest, longs = _short_flags(ws[1:])
    o, _ = _take(ws[1:], "-o")
    sort = "memory" if "m" in flags else "cpu" if "r" in flags else ""
    return C("processes", sort=sort, limit=None)


def b_top(ws, ctx) -> Command:
    o, _ = _take(ws[1:], "-o")
    key = (o.text.lower() if o else "")
    return C("processes", sort="memory" if key in ("mem", "rsize", "rprvt") else "cpu", limit=None)


def b_mem(ws, ctx) -> Command:
    return C("memory")


def b_df(ws, ctx) -> Command:
    flags, rest, _ = _short_flags(ws[1:])
    return C("disk_free", path=rest[0] if rest else None)


def b_kill(ws, ctx) -> Command:
    name = cmd_name(ws[0].text)
    flags, rest, _ = _short_flags(ws[1:])
    force = "9" in "".join(w.text for w in ws[1:]) or bool(flags & {"9", "KILL"}) or any(
        w.text in ("-9", "-KILL", "-SIGKILL") for w in ws[1:])
    rest = [w for w in rest if w.text.upper() not in ("KILL", "SIGKILL", "TERM", "SIGTERM")
            and not re.fullmatch(r"-\d+", w.text)]
    if not rest:
        raise Unsupported(f"{name} needs the app's name")
    if name == "kill" or any(re.fullmatch(r"\d+", w.text) for w in rest):
        raise Unsupported("name the app to quit, not its process number")
    if len(rest) > 1:
        raise Unsupported("quit one app at a time")
    app = rest[0].text
    if fold(app) in NEVER_APPS or fold(app) in ("finder", "dock", "systemuiserver", "loginwindow", "windowserver",
                                                "kernel_task", "launchd", "explorer", "winlogon", "csrss", "lsass",
                                                "svchost", "dwm", "oculiz", "oculiz-backend"):
        raise Never(f"Oculiz doesn't quit {app}.")
    return C("force_quit_app" if force else "quit_app", app=app)


def b_brew(ws, ctx) -> Command:
    if len(ws) < 2:
        raise Unsupported("brew needs a command")
    sub = ws[1].text.lower()
    flags = [w.text for w in ws[2:] if w.text.startswith("-")]
    pkgs = [w.text for w in ws[2:] if not w.text.startswith("-")]
    cask = "--cask" in flags
    if set(flags) - {"--cask", "--formula", "-q", "--quiet", "--greedy"}:
        raise Unsupported(f"brew {sub} {' '.join(flags)} isn't supported")
    if sub == "install":
        if len(pkgs) != 1:
            raise Unsupported("install one app at a time")
        return C("install", tool="Homebrew", pkg=pkgs[0], cask=cask)
    if sub in ("uninstall", "remove", "rm"):
        if len(pkgs) != 1:
            raise Unsupported("uninstall one app at a time")
        return C("uninstall_pkg", tool="Homebrew", pkg=pkgs[0], cask=cask)
    if sub in ("upgrade", "update"):
        return C("upgrade", tool="Homebrew", pkgs=pkgs, what=(pkgs[0] if len(pkgs) == 1 else
                                                              "your Homebrew apps" if not pkgs else f"{len(pkgs)} apps"))
    if sub in ("list", "ls"):
        return C("apps_list", source="homebrew")
    raise Unsupported(f"brew {sub} isn't supported")


def _download(url: str, dest: T.Word | None, ctx: Ctx) -> Command:
    import ntpath
    import posixpath

    if not is_url(url):
        raise Unsupported("downloads need an http or https address")
    pm = ntpath if "\\" in ctx.home or ctx.home[1:2] == ":" else posixpath  # by the home's own form (RunCtx.pm)
    from .. import folders

    downloads = folders.where_kept(pm.join(ctx.home, "Downloads"), ctx.home)  # where this computer keeps it
    name = ""
    if dest is not None:
        d = dest.text
        # Compared as _under compares: a C:\ path is a Windows one whatever the rules are for (F87: the macOS
        # rules on a Windows host saw C:\home/Downloads and C:/home/Downloads/a.pdf as different folders).
        full = _norm(d if pm.isabs(d) or re.match(r"^[A-Za-z]:[\\/]", d) else pm.join(downloads, d), ctx)
        fm = ntpath if ctx.win or re.match(r"^[A-Za-z]:\\", full) else posixpath  # the form _norm gave it
        same = _same(full, downloads, ctx)
        if not same and not _same(fm.dirname(full), downloads, ctx):
            raise Never("Downloads go into your Downloads folder only.")
        name = "" if same else fm.basename(full)
    if not name:
        name = posixpath.basename(urlparse(url).path) or "download"
    return C("download", url=url, name=name, host=urlparse(url).hostname or "", dest=downloads)


def b_curl(ws, ctx) -> Command:
    args = ws[1:]
    up = {"-T", "--upload-file", "-F", "--form", "-d", "--data", "--data-binary", "--data-raw", "--data-urlencode",
          "--json"}
    for i, w in enumerate(args):
        t = w.text
        if t in up or any(t.startswith(u + "=") for u in up if u.startswith("--")) or re.fullmatch(r"-[a-zA-Z]*[TFd]",
                                                                                                   t):
            raise Never("Oculiz never sends files or data to a website.")
        if t in ("-X", "--request") and i + 1 < len(args) and args[i + 1].text.upper() not in ("GET", "HEAD"):
            raise Never("Oculiz never sends files or data to a website.")
    out, args = _take(args, "-o")
    if out is None:
        out, args = _take(args, "--output")
    big_o = any(w.text in ("-O", "--remote-name") or re.fullmatch(r"-[a-zA-Z]*O[a-zA-Z]*", w.text) for w in args)
    urls = [w.text for w in args if is_url(w.text)]
    if len(urls) != 1:
        raise Unsupported("download one address at a time")
    if out is None and not big_o:
        raise Unsupported("Oculiz downloads into a file only (curl -o or -O)")
    return _download(urls[0], out, ctx)


def b_wget(ws, ctx) -> Command:
    args = ws[1:]
    for w in args:
        if w.text.startswith("--post") or w.text in ("--method", "--body-data", "--body-file"):
            raise Never("Oculiz never sends files or data to a website.")
    out, args = _take(args, "-O")
    urls = [w.text for w in args if is_url(w.text)]
    if len(urls) != 1:
        raise Unsupported("download one address at a time")
    if out is not None and out.text == "-":
        raise Unsupported("Oculiz downloads into a file only")
    return _download(urls[0], out, ctx)


def b_sed(ws, ctx) -> Command:
    args = [w.text for w in ws[1:]]
    if not args or not args[0].startswith("-i"):
        raise Unsupported("sed edits files only with -i (and one s/old/new/ change)")
    rest = args[1:]
    if args[0] == "-i" and rest and rest[0] == "":
        rest = rest[1:]  # macOS: sed -i '' 's/a/b/' f
    if args[0] == "-i" and rest and rest[0] in ("''", '""'):
        rest = rest[1:]
    if len(rest) != 2:
        raise Unsupported("sed -i takes one s/old/new/ change and one file")
    m = re.fullmatch(r"s(.)(.*?)(?<!\\)\1(.*?)(?<!\\)\1(g?)", rest[0])
    if not m:
        raise Unsupported("sed -i takes one s/old/new/ change")
    unesc = lambda s: re.sub(r"\\(.)", r"\1", s)  # noqa: E731
    return C("text_replace", path=_w(rest[1]), old=unesc(m.group(2)), new=unesc(m.group(3)), all=bool(m.group(4)))


def b_echo(ws, ctx) -> Command:
    flags, rest, _ = _short_flags(ws[1:])
    return C("say", text=" ".join(w.text for w in rest))  # only meaningful with a redirect (see parse)


def b_tee(ws, ctx) -> Command:
    flags, rest, _ = _short_flags(ws[1:])
    if len(rest) != 1:
        raise Unsupported("tee writes one file")
    return C("tee", path=rest[0], append="a" in flags)


def b_dev(ws, ctx) -> Command:
    raise Unsupported(NOT_DEV)


def b_shell_runner(ws, ctx) -> Command:
    if len(ws) > 1 and ws[1].text in ("-c", "/c", "-Command", "-command", "/C"):
        raise Never("Oculiz never runs text as a command.")
    if any(w.text.lower() in ("-enc", "-encodedcommand", "-e", "-ec") for w in ws[1:]):
        raise Never("Oculiz never runs text as a command.")
    raise Unsupported(NOT_DEV)


def b_oculiz(ws, ctx) -> Command:
    return oculiz(ws, ctx)


BASH_TABLE = {
    "open": b_open, "mdfind": b_mdfind, "stat": b_info, "file": b_info, "mdls": b_info,
    "cat": b_read, "head": b_read, "tail": b_read, "less": b_read, "more": b_read, "grep": b_grep, "egrep": b_grep,
    "wc": b_wc, "touch": b_touch, "zip": b_zip, "unzip": b_unzip, "ditto": b_ditto,
    "sw_vers": b_sysinfo, "uname": b_sysinfo, "system_profiler": b_sysinfo, "pmset": b_pmset, "defaults": b_defaults,
    "ps": b_ps, "top": b_top, "memory_pressure": b_mem, "vm_stat": b_mem, "df": b_df,
    "kill": b_kill, "killall": b_kill, "pkill": b_kill, "brew": b_brew, "curl": b_curl, "wget": b_wget,
    "sed": b_sed, "echo": b_echo, "printf": b_echo, "tee": b_tee, "oculiz": b_oculiz, "ipconfig": b_ipconfig,
    **{k: b_dev for k in DEV_CMDS}, **{k: b_shell_runner for k in SHELL_RUNNERS},
}
# The 7.2 commands, parsed by files_translate exactly as before.
BASH_72 = {"ls", "find", "du", "mkdir", "mv", "cp", "rm", "rmdir", "cd"}


# -- PowerShell -----------------------------------------------------------------------------------------------------
def _ps_named(ws: list[T.Word], takes: tuple[str, ...], switches: tuple[str, ...]) -> tuple[dict, set, list]:
    """PowerShell parameters: -Name value / -Name:value, prefixes accepted, switches; the rest positional."""
    named, on, pos = {}, set(), []
    i = 0
    allp = takes + switches + ("confirm", "whatif", "verbose", "erroraction", "wait", "passthru", "nonewwindow")
    while i < len(ws):
        w = ws[i]
        t = w.text
        if t.startswith("-") and len(t) > 1 and w.pattern is None and not re.fullmatch(r"-\d+(\.\d+)?", t):
            name, _, inline = t[1:].partition(":")
            low = name.lower()
            full = [p for p in allp if p.startswith(low)]
            exact = [p for p in full if p == low]
            full = exact or full
            if len(full) != 1:
                raise Unsupported(f"-{name} isn't a parameter Oculiz takes here")
            p = full[0]
            if p in takes:
                if inline:
                    named[p] = _w(inline)
                else:
                    i += 1
                    if i >= len(ws):
                        raise Unsupported(f"-{name} needs a value")
                    named[p] = ws[i]
            else:
                on.add(p)
        else:
            pos.append(w)
        i += 1
    return named, on, pos


def p_invoke_item(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("path", "literalpath"), ())
    paths = ([named["literalpath"]] if "literalpath" in named else []) + ([named["path"]] if "path" in named else []) + pos
    if len(paths) != 1:
        raise Unsupported("open one thing at a time")
    t = paths[0]
    if is_url(t.text):
        return C("open_url", url=t.text)
    addr = app_address(t.text)
    if addr is not None:
        return addr
    return open_target(t, ctx)


def p_start_process(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("filepath", "argumentlist", "verb", "workingdirectory", "windowstyle"),
                               ("wait", "nonewwindow", "passthru", "useshellexecute"))
    verb = (named.get("verb") or _w("")).text.lower()
    if verb in ("runas", "runasuser"):
        raise Never("Oculiz never runs anything as administrator.")
    if verb == "print":
        what = named.get("filepath") or (pos[0] if pos else None)
        if what is None or named.get("argumentlist") is not None or len(pos) > 1:
            raise Unsupported("print one file")
        return C("print_file", path=what)
    if verb and verb not in ("open",):
        raise Unsupported(f"Start-Process -Verb {verb} isn't supported")
    target = named.get("filepath") or (pos[0] if pos else None)
    arglist = named.get("argumentlist") or (pos[1] if len(pos) > 1 else None)
    if target is None:
        raise Unsupported("Start-Process needs what to open")
    t = target.text
    name = cmd_name(t)
    if name in SHELL_RUNNERS or name in ("cmd", "wscript", "cscript", "mshta", "rundll32"):
        raise Never("Oculiz never runs text as a command.")
    if is_url(t):
        if arglist is not None:
            raise Unsupported("open one web page at a time")
        return C("open_url", url=t)
    addr = app_address(t)
    if addr is not None:
        return addr
    if re.search(r"[\\/]", t) or re.search(r"\.\w{1,5}$", t):
        e = ext_of(t)
        if arglist is not None and e in (".exe", ""):
            return C("open_with", path=arglist, app=re.sub(r"\.exe$", "", name, flags=re.I))
        if e == ".exe":
            return launch_win_path(t, ctx)
        return open_target(target, ctx)
    if arglist is not None:
        if is_url(arglist.text):
            return C("open_url", url=arglist.text, app=t)
        return C("open_with", path=arglist, app=t)
    return launch(t, ctx)


def launch_win_path(p: str, ctx: Ctx) -> Command:
    name = re.sub(r"\.exe$", "", visible(re.split(r"[\\/]", p)[-1]), flags=re.I)
    if fold(name) in NEVER_APPS or fold(name) in SHELL_RUNNERS:
        raise Never(f"Oculiz doesn't open {name}.")
    low = p.lower().replace("/", "\\")
    usual = ("c:\\program files\\", "c:\\program files (x86)\\",
             (ctx.env.get("LOCALAPPDATA", "") + "\\programs\\").lower())
    if any(low.startswith(u) for u in usual if u):
        return C("launch_app", app=name, path=p)
    return C("launch_app_elsewhere", app=name, path=p, where=os.path.dirname(p))


def p_explorer(ws, ctx) -> Command:
    rest = ws[1:]
    if not rest:
        return C("open", path=_w(ctx.home))
    t = rest[0].text
    if t.lower().startswith("/select,"):
        target = t[len("/select,"):] or (rest[1].text if len(rest) > 1 else "")
        return C("reveal", path=_w(target.strip('"')))
    if t.lower() == "/select" and len(rest) > 1:
        return C("reveal", path=_w(rest[1].text.lstrip(",")))
    if is_url(t):
        return C("open_url", url=t)
    return C("open", path=rest[0])


def p_get_item(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("path", "literalpath"), ("force",))
    paths = [named[k] for k in ("literalpath", "path") if k in named] + pos
    if not paths:
        raise Unsupported("Get-Item needs a path")
    return C("info", paths=paths)


def p_get_content(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("path", "literalpath", "totalcount", "head", "tail", "first", "last",
                                        "encoding"), ("raw",))
    paths = [named[k] for k in ("literalpath", "path") if k in named] + pos
    if not paths:
        raise Unsupported("Get-Content needs a file")
    head = named.get("totalcount") or named.get("head") or named.get("first")
    tail = named.get("tail") or named.get("last")
    return C("read", paths=paths, head=int(T._num(head.text, "-Head")) if head else None,
             tail=int(T._num(tail.text, "-Tail")) if tail else None)


def p_select_string(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("pattern", "path", "literalpath", "include", "encoding"),
                               ("simplematch", "list", "casesensitive", "quiet", "recurse"))
    needle = named.get("pattern") or (pos.pop(0) if pos else None)
    paths = [named[k] for k in ("literalpath", "path") if k in named] + pos
    if needle is None:
        raise Unsupported("Select-String needs a -Pattern")
    return C("search_text", needle=needle.text, paths=paths, ignore_case="casesensitive" not in on,
             recursive="recurse" in on, names_only="list" in on)


def p_new_item(ws, ctx) -> Command | None:
    named, on, pos = _ps_named(ws[1:], ("path", "name", "itemtype", "type", "value"), ("force",))
    t = (named.get("itemtype") or named.get("type") or _w("")).text.lower()
    if t in ("directory", "dir", "folder"):
        return None  # 7.2 makes folders
    paths = [named["path"]] if "path" in named else pos[:1]
    base = paths[0].text if paths else "."
    path = _w(os.path.join(base, named["name"].text)) if "name" in named else (paths[0] if paths else None)
    if path is None:
        raise Unsupported("New-Item needs a path")
    if t not in ("file", ""):
        raise Unsupported(f"New-Item -ItemType {t} isn't supported")
    if "value" in named:
        return C("text_create", path=path, text=named["value"].text, overwrite="force" in on)
    return C("touch", paths=[path])


def p_compress(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("path", "literalpath", "destinationpath", "compressionlevel"),
                               ("update", "force"))
    srcs = [named[k] for k in ("literalpath", "path") if k in named] + pos[:-1 if "destinationpath" not in named else None]
    dest = named.get("destinationpath") or (pos[-1] if pos else None)
    if not srcs or dest is None:
        raise Unsupported("Compress-Archive needs -Path and -DestinationPath")
    out = dest if dest.text.lower().endswith(".zip") else _w(dest.text + ".zip")
    return C("zip", out=out, srcs=srcs, overwrite="force" in on or "update" in on)


def p_expand(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("path", "literalpath", "destinationpath"), ("force",))
    src = named.get("literalpath") or named.get("path") or (pos[0] if pos else None)
    dest = named.get("destinationpath") or (pos[1] if len(pos) > 1 else None)
    if src is None:
        raise Unsupported("Expand-Archive needs the archive")
    return C("unzip", path=src, dest=dest)


_CIM = {"win32_operatingsystem": "memory", "win32_battery": "battery", "win32_computersystem": "system_info",
        "win32_logicaldisk": "disk_free", "win32_startupcommand": "startup_list", "win32_processor": "system_info",
        "win32_physicalmemory": "memory", "win32_volume": "disk_free"}


def p_cim(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("classname", "class", "filter", "property", "namespace"), ())
    cls = (named.get("classname") or named.get("class") or (pos[0] if pos else _w(""))).text.lower()
    if cls not in _CIM:
        raise Unsupported(f"{cls or 'that'} isn't a class Oculiz reads")
    return C(_CIM[cls])


def p_get_process(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("name", "id"), ("includeusername",))
    if "includeusername" in on:
        raise Unsupported("Oculiz doesn't read user names")
    return C("processes", sort="", limit=None, name=(named.get("name") or (pos[0] if pos else _w(""))).text)


def p_stop_process(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("name", "id", "processname"), ("force",))
    if "id" in named or any(re.fullmatch(r"\d+", w.text) for w in pos):
        raise Unsupported("name the app to quit, not its process number")
    app = named.get("name") or named.get("processname") or (pos[0] if pos else None)
    if app is None:
        raise Unsupported("Stop-Process needs -Name")
    return b_kill([_w("killall"), *( [_w("-9")] if "force" in on else []), app], ctx)


def p_taskkill(ws, ctx) -> Command:
    args = [w.text for w in ws[1:]]
    force = any(a.lower() == "/f" for a in args)
    im = None
    for i, a in enumerate(args):
        if a.lower() == "/im" and i + 1 < len(args):
            im = args[i + 1]
        if a.lower() == "/pid":
            raise Unsupported("name the app to quit, not its process number")
    if im is None:
        raise Unsupported("taskkill needs /IM name")
    return b_kill([_w("killall"), *([_w("-9")] if force else []), _w(re.sub(r"\.exe$", "", im, flags=re.I))], ctx)


def p_drive(ws, ctx) -> Command:
    return C("disk_free")


def p_computer_info(ws, ctx) -> Command:
    return C("system_info")


_WINGET_VALUE = {"--id": "id", "--name": "name", "-n": "name", "--source": "source", "-s": "source",
                 "--scope": "scope", "--version": "version", "-v": "version", "-q": "query", "--query": "query"}
_WINGET_SWITCH = {"-e", "--exact", "-h", "--silent", "--all", "-r", "--recurse", "--accept-package-agreements",
                  "--accept-source-agreements", "--include-unknown", "-u", "--disable-interactivity", "-i",
                  "--interactive", "--force"}


def p_winget(ws, ctx) -> Command:
    if len(ws) < 2:
        raise Unsupported("winget needs a command")
    sub = ws[1].text.lower()
    named, on, pos = {}, set(), []
    i, rest = 0, ws[2:]
    while i < len(rest):
        t = rest[i].text.lower()
        if t in _WINGET_VALUE:
            if i + 1 >= len(rest):
                raise Unsupported(f"winget {t} needs a value")
            named[_WINGET_VALUE[t]] = rest[i + 1]
            i += 2
            continue
        if t.startswith("-"):
            if t not in _WINGET_SWITCH:
                raise Unsupported(f"winget {t} isn't supported")
            on.add(t.lstrip("-"))
        else:
            pos.append(rest[i])
        i += 1
    if "interactive" in on or "i" in on:
        raise Unsupported("winget runs silently here")
    pkg = named.get("id") or named.get("name") or named.get("query") or (pos[0] if pos else None)
    if sub in ("install", "add"):
        if pkg is None or len(pos) > 1:
            raise Unsupported("install one app at a time")
        return C("install", tool="winget", pkg=pkg.text)
    if sub in ("uninstall", "remove", "rm"):
        if pkg is None or len(pos) > 1:
            raise Unsupported("uninstall one app at a time")
        return C("uninstall_pkg", tool="winget", pkg=pkg.text)
    if sub in ("upgrade", "update"):
        if "all" in on or pkg is None:
            return C("upgrade", tool="winget", pkgs=[], what="all your apps" if "all" in on else "your apps",
                     all="all" in on)
        return C("upgrade", tool="winget", pkgs=[pkg.text], what=pkg.text)
    if sub in ("list", "ls"):
        return C("apps_list", source="winget")
    raise Unsupported(f"winget {sub} isn't supported")


def p_iwr(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("uri", "outfile", "method", "body", "infile", "headers", "contenttype",
                                        "usebasicparsing", "form"), ("usebasicparsing", "passthru"))
    if any(k in named for k in ("body", "infile", "form")) or (named.get("method") and
                                                               named["method"].text.upper() not in ("GET", "HEAD")):
        raise Never("Oculiz never sends files or data to a website.")
    uri = named.get("uri") or (pos[0] if pos else None)
    if uri is None:
        raise Unsupported("Invoke-WebRequest needs -Uri")
    if "outfile" not in named:
        raise Unsupported("Oculiz downloads into a file only (-OutFile)")
    return _download(uri.text, named["outfile"], ctx)


def p_set_content(ws, ctx) -> Command:
    name = cmd_name(ws[0].text)
    named, on, pos = _ps_named(ws[1:], ("path", "literalpath", "value", "encoding", "filepath", "inputobject"),
                               ("force", "nonewline", "append", "noclobber"))
    path = named.get("literalpath") or named.get("path") or named.get("filepath") or (pos.pop(0) if pos else None)
    value = named.get("value") or named.get("inputobject") or (pos[0] if pos else None)
    if path is None:
        raise Unsupported(f"{ws[0].text} needs a file")
    append = name in ("add-content", "ac") or "append" in on
    if value is None:
        return C("tee", path=path, append=append)  # takes the piped text (see parse)
    if append:
        return C("text_append", path=path, text=value.text)
    return C("text_create", path=path, text=value.text, overwrite=True)


def p_clear_recycle(ws, ctx) -> Command:
    return C("empty_system_trash")


def p_get_startapps(ws, ctx) -> Command:
    return C("apps_list", source="start")


def p_write_output(ws, ctx) -> Command:
    named, on, pos = _ps_named(ws[1:], ("inputobject",), ("noenumerate",))
    return C("say", text=" ".join(w.text for w in ([named["inputobject"]] if "inputobject" in named else []) + pos))


PS_TABLE = {
    "invoke-item": p_invoke_item, "ii": p_invoke_item, "start-process": p_start_process, "start": p_start_process,
    "saps": p_start_process, "explorer": p_explorer, "get-item": p_get_item, "gi": p_get_item,
    "get-content": p_get_content, "gc": p_get_content, "cat": p_get_content, "type": p_get_content,
    "select-string": p_select_string, "sls": p_select_string, "compress-archive": p_compress,
    "expand-archive": p_expand, "get-ciminstance": p_cim, "gcim": p_cim, "get-wmiobject": p_cim, "gwmi": p_cim,
    "get-process": p_get_process, "gps": p_get_process, "ps": p_get_process, "stop-process": p_stop_process,
    "spps": p_stop_process, "kill": p_stop_process, "taskkill": p_taskkill, "get-psdrive": p_drive,
    "get-volume": p_drive, "get-computerinfo": p_computer_info, "winget": p_winget, "invoke-webrequest": p_iwr,
    "iwr": p_iwr, "curl": p_iwr, "wget": p_iwr, "invoke-restmethod": p_iwr, "irm": p_iwr,
    "set-content": p_set_content, "sc": p_set_content, "add-content": p_set_content, "ac": p_set_content,
    "out-file": p_set_content, "clear-recyclebin": p_clear_recycle, "get-startapps": p_get_startapps,
    "write-output": p_write_output, "echo": p_write_output, "write-host": p_write_output, "oculiz": b_oculiz,
    "ipconfig": b_ipconfig,
    **{k: b_dev for k in DEV_CMDS if k not in ("start",)}, **{k: b_shell_runner for k in SHELL_RUNNERS},
}
PS_72 = {"get-childitem", "gci", "dir", "ls", "new-item", "ni", "mkdir", "md", "move-item", "mv", "move", "mi",
         "copy-item", "cp", "copy", "cpi", "remove-item", "rm", "del", "erase", "ri", "rmdir", "rd", "rename-item",
         "ren", "rni", "set-location", "cd", "sl", "chdir"}


def _recipe_value(name: str, value: str) -> str:
    from ..platform import recipes

    try:
        return recipes.normalise(name, value)
    except recipes.RecipeError as e:
        raise Unsupported(e.message) from e


def _setting(a: dict) -> Command:
    """P6's device settings are their own verbs (their own switch); dark mode, volume and wallpaper stay P1's."""
    from ..platform import recipes

    name = recipes.recipe_name(a.get("name", ""))
    if name == "keep_awake":
        return C("keep_awake", name=name, value=_recipe_value(name, a.get("value", "")))
    if name == "lock_screen":
        return C("lock_screen", name=name, value="locked")
    if name in recipes.DEVICE:
        value = _recipe_value(name, a.get("value", ""))
        return C("wifi_off" if (name, value) == ("wifi", "off") else "device_setting", name=name, value=value)
    if name in recipes.DROPPED:  # P6: run.py says why (Do Not Disturb, the firewall, users)
        return C("setting", name=name, value=a.get("value", ""))
    return C("setting", **setting_value(a.get("name", ""), a.get("value", "")))


# -- P5: reads about the computer ------------------------------------------------------------------------------------
HEALTH = {"battery": "battery_health", "os": "os_status", "updates": "updates", "update-page": "update_page",
          "backup": "backup_status", "encryption": "encryption", "firewall": "firewall", "devices": "devices",
          "network": "network", "wifi": "network", "ip": "network", "internet": "internet_check", "speed": "speed_test",
          "speed-site": "speed_site", "disk": "disk_report"}


def b_tmutil(ws, ctx) -> Command:
    if len(ws) >= 2 and ws[1].text.lower() in ("status", "latestbackup", "destinationinfo"):
        return C("backup_status")
    raise Never("I don't run that Time Machine command. Ask me to back up now.")


def b_fdesetup(ws, ctx) -> Command:
    if [w.text.lower() for w in ws[1:]] in (["status"], ["isactive"]):
        return C("encryption")
    raise Never("Oculiz doesn't change disk encryption.")


def p_manage_bde(ws, ctx) -> Command:
    if len(ws) >= 2 and ws[1].text.lower() in ("-status", "/status"):
        return C("encryption")
    raise Never("Oculiz doesn't change disk encryption.")


def p_bitlocker(ws, ctx) -> Command:
    return C("encryption")


def p_devices(ws, ctx) -> Command:
    return C("devices")


def b_ping(ws, ctx) -> Command:
    return C("internet_check")  # whatever host was named, only Oculiz's own fixed one is contacted


def b_speed(ws, ctx) -> Command:
    return C("speed_test")


# -- P8: media and devices -------------------------------------------------------------------------------------------
def b_screencapture(ws, ctx) -> Command:
    flags = [w.text for w in ws[1:] if w.text.startswith("-")]
    if set(flags) - {"-x", "-o", "-w", "-W"} or len(ws) - 1 - len(flags) > 1:
        raise Unsupported("screencapture: the screen or the front window")
    return C("screenshot", target="window" if {"-w", "-W"} & set(flags) else "screen")


def b_diskutil(ws, ctx) -> Command:
    """Exactly `diskutil eject NAME`, a drive's name: every other use of diskutil stays refused."""
    if len(ws) == 3 and ws[1].text.lower() == "eject":
        name = ws[2].text
        if not re.search(r"[\\/]", name) and not re.fullmatch(r"(?i)r?disk\d+(s\d+)*", name) and name.strip():
            return C("eject", name=name)
    raise Never("I don't use disk tools. I can eject a drive.")


def b_lp(ws, ctx) -> Command:
    if len(ws) != 2 or ws[1].text.startswith("-"):
        raise Unsupported("lp: one file, on the default printer")
    return C("print_file", path=ws[1])


NEVER_CMDS.pop("diskutil", None)
BASH_TABLE.update({"screencapture": b_screencapture, "diskutil": b_diskutil, "lp": b_lp})
PS_TABLE.update({"diskutil": b_diskutil})

# -- P9: backup and security -----------------------------------------------------------------------------------------
def p_mpscan(ws, ctx) -> Command:
    named, _, pos = _ps_named(ws[1:], ("scantype", "scanpath"), ())
    kind = (named.get("scantype") or (pos[0] if pos else _w("QuickScan"))).text.lower()
    if "scanpath" in named or kind != "quickscan":
        raise Unsupported("only a quick scan")
    return C("virus_scan")


PS_TABLE.update({"start-mpscan": p_mpscan})
NEVER_CMDS.update({k: "Oculiz doesn't change your virus protection." for k in
                   ("set-mppreference", "add-mppreference", "remove-mppreference", "remove-mpthreat")})

BASH_TABLE.update({"tmutil": b_tmutil, "fdesetup": b_fdesetup, "ping": b_ping, "networkquality": b_speed})
PS_TABLE.update({"manage-bde": p_manage_bde, "get-bitlockervolume": p_bitlocker, "get-pnpdevice": p_devices,
                 "test-connection": b_ping, "test-netconnection": b_ping, "ping": b_ping})
NEVER_CMDS.update({k: "Oculiz doesn't change disk encryption." for k in
                   ("disable-bitlocker", "enable-bitlocker", "suspend-bitlocker")})


# -- oculiz pseudo-commands (the same in both dialects) --------------------------------------------------------------
def setting_value(name: str, value: str) -> dict:
    """F95: the setting and its value checked by code before anything runs: dark mode on, off or toggle; the volume
    0 to 100; a wallpaper a path. Anything else is refused with the recipe's own words (BadValue)."""
    from ..platform import recipes

    n = recipes.recipe_name(name)
    v = (value or "").strip().strip("\"'")
    if n == "dark_mode" and v.lower() == "toggle":
        return {"name": n, "value": "toggle"}  # run.py reads the current setting and flips it
    try:
        return {"name": n, "value": recipes.normalise(n, v)}
    except recipes.RecipeError as e:
        msg = "Dark mode is on, off or toggle." if n == "dark_mode" else str(getattr(e, "message", "") or e)
        raise BadValue(msg + " Nothing changed.") from None
def oculiz(ws: list[T.Word], ctx: Ctx) -> Command:
    if len(ws) < 2:
        raise Unsupported("oculiz needs a command")
    sub = ws[1].text.lower()
    rest = ws[2:]
    if sub == "media":
        what = rest[0].text.lower() if len(rest) == 1 else ""
        if what not in ("play", "pause", "resume", "play-pause", "next", "skip", "previous", "prev", "back"):
            raise Unsupported("oculiz media pause|play|next|previous")
        if what in ("previous", "prev", "back"):
            return C("media_previous")  # Part F (fix/media-previous)
        return C("media_next" if what in ("next", "skip") else "media_play_pause")
    if sub in ("tab", "window"):
        # PR G: the front browser's tabs and windows (platform/browser_tabs.py: its own AppleScript, or its keys)
        what = rest[0].text.lower() if rest else ""
        if sub == "window":
            if what != "close" or len(rest) != 1:
                raise Unsupported("oculiz window close")
            return C("window_close")
        if what in ("close", "new", "reload", "back", "forward", "next", "prev", "previous") and len(rest) == 1:
            return C("tab_close" if what == "close" else f"tab_{'prev' if what == 'previous' else what}")
        if what == "goto" and len(rest) == 2:
            return C("tab_goto", target=rest[1].text)
        raise Unsupported("oculiz tab close|new|reload|back|forward|next|prev|goto N|goto HOST, oculiz window close")
    if sub == "screenshot":
        # oculiz screenshot [screen|window] [FOLDER]: the folder it is saved in (else the one the words name, or Desktop)
        words = list(rest)
        what = words[0].text.lower() if words and words[0].text.lower() in ("screen", "window") else "screen"
        if words and words[0].text.lower() in ("screen", "window"):
            words = words[1:]
        if len(words) > 1:
            raise Unsupported("oculiz screenshot [screen|window] [FOLDER]")
        return C("screenshot", target=what, **({"folder": words[0]} if words else {}))
    if sub == "copy":
        what = rest[0].text.lower() if len(rest) == 2 else ""
        if what not in ("path", "text"):
            raise Unsupported("oculiz copy path|text FILE")
        return C("copy_path" if what == "path" else "copy_text", path=rest[1])
    if sub == "eject":
        if not rest:
            raise Unsupported('oculiz eject "DRIVE NAME"')
        return C("eject", name=" ".join(w.text for w in rest))
    if sub == "print":
        if len(rest) != 1:
            raise Unsupported("oculiz print FILE")
        return C("print_file", path=rest[0])
    if sub == "automation":
        what = rest[0].text.lower() if rest else ""
        name = " ".join(w.text for w in rest[1:])[:60]
        if what == "create":  # when and what come from the user's words, read by code: nothing after "create"
            if name:
                raise Unsupported("oculiz automation create (Oculiz reads the details from the request)")
            return C("automation_create")
        if what == "list" and not name:
            return C("automation_list")
        if what in ("pause", "resume", "change"):
            return C("automation_change", how=what, name=name)
        if what == "delete":
            return C("automation_delete", name=name)
        if what == "review":
            return C("automation_review", name=name)
        raise Unsupported("oculiz automation create|list|pause|resume|change|delete|review [NAME]")
    if sub == "backup":
        if [w.text.lower() for w in rest] != ["now"]:
            raise Unsupported("oculiz backup now")
        return C("backup_now")
    if sub == "scan":
        if rest:
            raise Unsupported("oculiz scan (a quick scan)")
        return C("virus_scan")
    if sub == "suspicious":
        if len(rest) > 1:
            raise Unsupported("oculiz suspicious [FOLDER]")
        return C("suspicious", **({"path": rest[0]} if rest else {}))
    if sub == "health":
        what = rest[0].text.lower() if len(rest) == 1 else ""
        if what not in HEALTH:
            raise Unsupported("oculiz health " + "|".join(HEALTH))
        return C(HEALTH[what])
    if sub in ("network", "dns", "vpn", "proxy"):
        raise Never(NETWORK)
    if sub == "setting" or sub in ("empty-trash", "empty_trash"):
        ops = T._setting(ws)
        kind, a = ops[0]
        return C("empty_oculiz_trash") if kind == "empty_trash" else _setting(a)
    if sub in ("keep-awake", "keep_awake"):
        if len(rest) != 1:
            raise Unsupported("oculiz keep-awake MINUTES")
        return C("keep_awake", name="keep_awake", value=_recipe_value("keep_awake", rest[0].text))
    if sub == "power":
        what = rest[0].text.lower() if rest else ""
        if what == "lock" and len(rest) == 1:
            return C("lock_screen", name="lock_screen", value="locked")
        verbs = {"sleep": "sleep", "restart": "restart", "reboot": "restart", "shutdown": "shut_down",
                 "shut-down": "shut_down", "signout": "sign_out", "sign-out": "sign_out", "logout": "sign_out"}
        if what not in verbs or len(rest) != 1:
            raise Unsupported("oculiz power lock|sleep|restart|shutdown|signout (now: it can't be scheduled)")
        return C(verbs[what])
    if sub in ("default-browser", "default_browser"):
        if len(rest) != 1:
            raise Unsupported('oculiz default-browser "APP"')
        return C("default_browser", app=rest[0].text)
    if sub == "pdf":
        if not rest:
            raise Unsupported("oculiz pdf merge|split")
        what = rest[0].text.lower()
        if what == "merge":
            if len(rest) < 4:
                raise Unsupported("oculiz pdf merge A.pdf B.pdf … OUT.pdf")
            return C("pdf_merge", srcs=rest[1:-1], out=rest[-1])
        if what == "split":
            if len(rest) not in (2, 3):
                raise Unsupported("oculiz pdf split FILE.pdf [FOLDER]")
            return C("pdf_split", path=rest[1], dest=rest[2] if len(rest) == 3 else None)
        raise Unsupported("oculiz pdf merge|split")
    if sub == "image":
        if len(rest) < 3:
            raise Unsupported("oculiz image convert|resize|rotate FILES… VALUE")
        what = rest[0].text.lower()
        value = rest[-1].text
        files = rest[1:-1]
        if what == "convert":
            fmt = value.lower().lstrip(".")
            if fmt not in IMAGE_FMT:
                raise Unsupported(f"oculiz image convert: {value} isn't a picture format")
            return C("image_convert", srcs=files, fmt=fmt)
        if what == "resize":
            m = re.fullmatch(r"(\d+(?:\.\d+)?)(%|px)?", value)
            if not m:
                raise Unsupported("oculiz image resize FILES… 50% (or 800px, the longer side)")
            return C("image_resize", srcs=files, value=float(m.group(1)), unit=m.group(2) or "px")
        if what == "rotate":
            if value not in ("90", "180", "270", "-90"):
                raise Unsupported("oculiz image rotate FILES… 90|180|270")
            return C("image_rotate", srcs=files, degrees=int(value) % 360)
        raise Unsupported("oculiz image convert|resize|rotate")
    if sub == "duplicates":
        if len(rest) != 1:
            raise Unsupported("oculiz duplicates FOLDER")
        return C("duplicates", path=rest[0])
    if sub == "text":
        if not rest:
            raise Unsupported("oculiz text replace|append|create")
        what = rest[0].text.lower()
        if what == "replace" and len(rest) == 4:
            return C("text_replace", path=rest[1], old=rest[2].text, new=rest[3].text, all=True)
        if what == "append" and len(rest) == 3:
            return C("text_append", path=rest[1], text=rest[2].text)
        if what == "create" and len(rest) in (2, 3):
            return C("text_create", path=rest[1], text=rest[2].text if len(rest) == 3 else "", overwrite=False)
        raise Unsupported("oculiz text replace FILE OLD NEW | append FILE TEXT | create FILE [TEXT]")
    if sub in ("make", "create", "write"):
        # Jarvis: any finished file (Word, PDF, Excel, PowerPoint, CSV, Markdown, text, web page) from content lines
        if len(rest) < 2:
            raise Unsupported('oculiz make FILE.docx|pdf|xlsx|pptx|csv|md|txt|html "# Title" "a line" …')
        from ..deliverables import FORMATS, ext_of

        if ext_of(rest[0].text) not in FORMATS:
            raise Unsupported("oculiz make: name the file with .docx, .pdf, .xlsx, .pptx, .csv, .md, .txt or .html")
        return C("make", path=rest[0], texts=[w.text for w in rest[1:]])
    if sub in ("doc", "docx", "word"):
        what = rest[0].text.lower() if rest else ""
        if what in ("create", "new", "append", "add") and len(rest) >= 2:
            verb = "doc_append" if what in ("append", "add") else "doc_create"
            return C(verb, path=rest[1], texts=[w.text for w in rest[2:]])
        raise Unsupported('oculiz doc create|append FILE.docx "a paragraph" ["another" …]')
    if sub in ("sheet", "chart"):
        on = ""
        if len(rest) > 2 and rest[-2].text.lower() == "on":
            on, rest = rest[-1].text, rest[:-2]
        what = rest[0].text.lower() if sub == "sheet" and rest else ""
        if what in ("set", "fill", "bold", "format", "sort"):
            if len(rest) < 3:
                raise Unsupported("oculiz sheet set|fill|bold|format|sort FILE CELL|RANGE|COLUMN …")
            return C("sheet_edit", path=rest[1], what=what, target=rest[2].text,
                     values=[w.text for w in rest[3:]], sheet=on)
        words = rest[1:] if what == "chart" else (rest if sub == "chart" else [])
        if len(words) < 2:
            raise Unsupported('oculiz sheet chart FILE.csv|xlsx "Y column" vs "X column" [scatter|column|bar|line|pie]')
        names = [w.text for w in words[1:]]
        kind = names.pop().lower() if len(names) > 1 and names[-1].lower() in CHART_WORDS else ""
        names = [n for n in names if n.lower() not in ("vs", "vs.", "v", "versus", "against", "by", "chart")]
        if not 1 <= len(names) <= 2:
            raise Unsupported('oculiz sheet chart: quote each column name, like "Entry Price" vs "Qty"')
        return C("sheet_chart", path=words[0], y=names[0], x=names[1] if len(names) > 1 else "", kind=kind, sheet=on)
    if sub == "startup":
        if rest and rest[0].text.lower() == "list" and len(rest) == 1:
            return C("startup_list")
        if rest and rest[0].text.lower() == "remove" and len(rest) == 2:
            return C("startup_remove", name=rest[1].text)
        raise Unsupported("oculiz startup list | remove NAME")
    if sub in ("default-app", "default_app"):
        if len(rest) != 2:
            raise Unsupported("oculiz default-app EXT APP")
        ext = rest[0].text.lower().lstrip(".*")
        if not re.fullmatch(r"[a-z0-9]{1,10}", ext):
            raise Unsupported("oculiz default-app: the file ending, like pdf")
        return C("default_app", ext=ext, app=rest[1].text)
    raise Unsupported(f"oculiz {sub} isn't something Oculiz does")


# -- where a command points: the special places ----------------------------------------------------------------------
PATH_KEYS = ("path", "paths", "srcs", "dst", "src", "out", "dest")


def path_words(cmd: Command) -> list[T.Word]:
    out = []
    for k in PATH_KEYS:
        v = cmd.args.get(k)
        if isinstance(v, T.Word):
            out.append(v)
        elif isinstance(v, list):
            out += [x for x in v if isinstance(x, T.Word)]
    return out


def _abs(p: str, ctx: Ctx) -> str | None:
    """An absolute form of p when it is one (relative paths are checked when they run, against their folder)."""
    if p.startswith("~"):
        p = ctx.home + p[1:]
    if os.path.isabs(p) or re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("\\\\"):
        from .. import folders

        return folders.where_kept(p, ctx.home)  # the same place the command itself will go (run.abs_path)
    return None


def _norm(p: str, ctx: Ctx) -> str:
    if ctx.win or re.match(r"^[A-Za-z]:[\\/]", p):
        p = p.replace("/", "\\")
        import ntpath
        return ntpath.normpath(p)
    import posixpath
    return posixpath.normpath(p)


_MAC_SYSTEM = ("/system", "/usr", "/bin", "/sbin", "/etc", "/private/etc", "/dev", "/cores", "/library", "/private/var",
               "/var", "/opt", "/applications")
_WIN_SYSTEM = ("c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata")


def system_folder(p: str, ctx: Ctx) -> bool:
    low = _norm(p, ctx).lower()
    if ctx.win or re.match(r"^[a-z]:\\", low):
        return any(low == s or low.startswith(s + "\\") for s in _WIN_SYSTEM)
    if low.startswith(("/private/var/folders/", "/var/folders/", "/private/tmp/", "/tmp/")):
        return False  # the user's own temporary folders (approval still decides, when something runs)
    return any(low == s or low.startswith(s + "/") for s in _MAC_SYSTEM)


def _join(ctx: Ctx, *parts: str) -> str:
    """Join with the separator of the system the rules are for (ctx.win), not of the computer running them: the
    macOS rules on a Windows host made /Users/me\\.Trash, so ~/.Trash and ~/Library/Caches went unrecognised (F87)."""
    import ntpath
    import posixpath

    return (ntpath if ctx.win else posixpath).join(*parts)


def _same(p: str, q: str, ctx: Ctx) -> bool:
    """The same folder, compared as _under compares (a C:\\ path is a Windows one whatever the rules are for)."""
    a, b = _norm(p, ctx), _norm(q, ctx)
    if ctx.win or re.match(r"^[A-Za-z]:\\", a):
        return a.lower() == b.lower()
    return a == b


def _under(p: str, folder: str, ctx: Ctx) -> bool:
    a, b = _norm(p, ctx).lower(), _norm(folder, ctx).lower()
    sep = "\\" if ctx.win or re.match(r"^[a-z]:\\", a) else "/"
    return a == b or a.startswith(b.rstrip(sep) + sep)


def refine(cmd: Command, ctx: Ctx) -> Command:
    """Move a command to the verb its target calls for, or refuse it (tier 4). Relative paths are checked by
    their names here, and again in full when they run (against the folder they run in)."""
    from .. import folders
    from .pack import verb as verb_of

    v = cmd.verb
    if v == "move" and isinstance(cmd.args.get("dst"), T.Word):
        d = _abs(cmd.args["dst"].text, ctx)
        if d and _under(d, _join(ctx, ctx.home, ".Trash"), ctx):  # mv X ~/.Trash: that's a delete
            cmd = Command("trash", {"paths": cmd.args.get("srcs", [])})
            v = "trash"
    trashing = v == "trash" or (v == "find" and cmd.args.get("then") == "trash")
    info = verb_of(v)
    for w in path_words(cmd):
        a = _abs(w.text, ctx)
        rel_parts = [x.casefold() for x in re.split(r"[\\/]+", w.text) if x]
        if a is not None and folders.never(a):
            raise Never(NEVER_PLACE)
        if any(x in folders.NEVER_NAMES for x in rel_parts) or _never_run(rel_parts) or (
                rel_parts and any(fnmatch.fnmatch(rel_parts[-1], g) for g in folders.NEVER_FILES)):
            raise Never(NEVER_PLACE)
        base = rel_parts[-1] if rel_parts else ""
        if w.pattern is not None and len(rel_parts) > 1:
            base_dir = rel_parts[-2]
        else:
            base_dir = base
        if trashing and ("node_modules" in (base, base_dir) or any("deriveddata" == x for x in rel_parts)):
            where = os.path.dirname(_norm(a, ctx)) if a else os.path.dirname(w.text.rstrip("\\/")) or "."
            return Command("dev_junk", {**cmd.args, "where": _tilde(where, ctx) if a else where})
        if a is None:
            continue
        caches = [_join(ctx, ctx.home, "Library", "Caches"), ctx.env.get("TEMP", ""),
                  ctx.env.get("LOCALAPPDATA", "") + ("\\Temp" if ctx.win else "")]
        shown = os.path.dirname(_norm(a, ctx)) if w.pattern is not None else _norm(a, ctx)
        if trashing and any(c and _under(a, c, ctx) for c in caches):
            return Command("caches_clear", {**cmd.args, "where": _tilde(shown, ctx)})
        if trashing and (_under(a, _join(ctx, ctx.home, ".Trash"), ctx) or "$recycle.bin" in a.lower()):
            return Command("empty_system_trash", {})
        if trashing and not ctx.win and _under(a, "/Applications", ctx) and base.endswith(".app"):
            return Command("uninstall_app", {"app": re.split(r"[\\/]", w.text.rstrip("/"))[-1][:-4], "path": w})
        if info is not None and info.tier == READ:
            continue  # reads go anywhere but the never-touch list
        if system_folder(a, ctx):
            raise Never("That's a system folder: Oculiz doesn't change things there.")
    return cmd


def _never_run(parts: list[str]) -> bool:
    from .. import folders

    return any(tuple(parts[i:i + len(r)]) == r for r in folders.NEVER_RUNS for i in range(len(parts) - len(r) + 1))


NEVER_PLACE = "That's in a place Oculiz never touches (keys, passwords, browser profiles, its own data)."


def _tilde(p: str, ctx: Ctx) -> str:
    h = _norm(ctx.home, ctx)
    if _under(p, h, ctx):
        return "~" + p[len(h):]
    return p


# -- filters after a read -------------------------------------------------------------------------------------------
READS = {"list", "find", "size", "info", "read", "search_text", "processes", "memory", "disk_free", "apps_list",
         "system_info", "battery", "startup_list", "duplicates"}


def bash_filter(seg: str, ctx: Ctx) -> Filter:
    ws = words(seg, ctx)
    name = cmd_name(ws[0].text) if ws else ""
    flags, rest, _ = _short_flags(ws[1:])
    if name == "sort":
        key = None
        k, _r = _take(ws[1:], "-k")
        if k is not None:
            key = int(T._num(k.text.split(",")[0].rstrip("nrh"), "sort -k"))
        return Filter("sort", {"reverse": "r" in flags, "numeric": bool(flags & {"n", "h"}), "key": key})
    if name in ("head", "tail"):
        n = 10
        nv, _r = _take(ws[1:], "-n")
        if nv is not None:
            n = int(T._num(nv.text.lstrip("+"), "-n"))
        for w in ws[1:]:
            if re.fullmatch(r"-\d+", w.text):
                n = int(w.text[1:])
        return Filter(name, {"n": n})
    if name in ("grep", "egrep"):
        if not rest:
            raise Unsupported("grep needs what to find")
        return Filter("grep", {"needle": rest[0].text, "invert": "v" in flags, "ignore_case": True})
    if name == "wc":
        return Filter("count", {})
    if name == "uniq":
        return Filter("uniq", {})
    raise Unsupported(f"after a pipe Oculiz takes sort, head, tail, grep and wc, not {name}")


_PS_PROP = {"workingset64": "memory", "workingset": "memory", "ws": "memory", "pm": "memory", "privatememorysize64":
            "memory", "cpu": "cpu", "length": "size", "lastwritetime": "modified", "name": "name", "freespace": "free",
            "free": "free", "used": "used", "size": "size", "lastaccesstime": "accessed"}


def ps_filter(seg: str, ctx: Ctx) -> Filter:
    s = seg.strip()
    m = re.fullmatch(r"(?:sort-object|sort)\s+(?:-property\s+)?(@\{[^}]*\}|[\w.]+)(\s+-desc(?:ending)?)?", s, re.I)
    if m:
        prop = m.group(1).lower()
        if prop.startswith("@{"):
            raise Unsupported("Sort-Object takes a property name")
        return Filter("sort", {"by": _PS_PROP.get(prop, prop), "reverse": bool(m.group(2))})
    m = re.fullmatch(r"(?:select-object|select)\s+(?:-property\s+[\w,\s*]+\s+)?-(first|last)\s+(\d+)(?:\s+-property\s+"
                     r"[\w,\s*]+)?", s, re.I)
    if m:
        return Filter("head" if m.group(1).lower() == "first" else "tail", {"n": int(m.group(2))})
    m = re.fullmatch(r"(?:select-object|select)\s+(?:-property\s+)?[\w,\s*@{}=;$_.:\"'()/]+", s, re.I)
    if m:
        return Filter("columns", {})
    if re.fullmatch(r"(?:format-table|ft|format-list|fl|out-string|out-host)(\s+.*)?", s, re.I):
        return Filter("columns", {})
    m = re.fullmatch(r"(?:measure-object|measure)(\s+.*)?", s, re.I)
    if m:
        return Filter("count", {})
    m = re.fullmatch(r"(?:where-object|where|\?)\s*\{\s*\$_\.(\w+)\s+-(like|match|eq|ne|gt|lt|ge|le)\s+(.+?)\s*\}", s, re.I)
    if m:
        val = m.group(3).strip().strip("'\"")
        return Filter("where", {"prop": _PS_PROP.get(m.group(1).lower(), m.group(1).lower()), "op": m.group(2).lower(),
                                "value": val})
    raise Unsupported("after a pipe Oculiz takes Sort-Object, Select-Object, Where-Object and Measure-Object")
