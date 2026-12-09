"""The home guard (phase 8, after four incidents in test runs: browser tabs opened, the real Desktop,
Documents and Downloads were listed, a keychain dialog appeared, an eval run spoke aloud).

One guard for the pytest suite (tests/conftest.py) and the eval runners (tests/files_terminal_eval.py,
tests/files_eval.py), offline and live:

- HOME and USERPROFILE point at a temp folder for the whole run (`install`).
- Python's audit hook stops, with HomeGuardError and before it happens, any read, listing or change of a
  path under the real home folder. The only exceptions: the repo folder itself (not the rest of the
  Desktop), the Python install, and the exact temp folder (on Windows %TEMP%, not the whole profile).
- Starting a program that opens, speaks, reaches the keychain, installs or quits apps (`open`, `say`,
  `security`, `brew`, `winget`, `killall`, `explorer`, ...) is stopped the same way, and so are
  webbrowser.open, os.startfile and os.system.
- The keychain is an in-memory one; the real macOS, Windows and Secret Service backends stop with the
  error if anything reaches them.
- Sound output (pyttsx3 speaking, sounddevice streams) stops with the error, unless OCULIZ_AUDIBLE_TESTS=1
  (the audible tests, run only when asked). Listing voices stays allowed, as `say -v ?` is on macOS.
- F103: no network but this computer. HF_HUB_OFFLINE and TRANSFORMERS_OFFLINE are 1, and a name lookup or
  connection to any host other than localhost (127.0.0.0/8, ::1, "localhost", Unix sockets) stops with the
  error naming the host. A live eval adds exactly the one host it needs (`allow_hosts`: the Oculiz AI server).
  The audit hook sees this process only: programs it starts are covered by the program list above.

Every block is recorded, so a caller that catches and ignores the error still fails: conftest fails the
test, the eval runners exit non-zero (`take`)."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))  # backend.keychain_vault, for the in-memory keychain
if str(REPO / "tests") not in sys.path:
    sys.path.insert(0, str(REPO / "tests"))  # run_tmp
_FOLD = sys.platform in ("darwin", "win32")  # case-insensitive file systems

# Programs a test or an eval must never start: they open things, speak, reach the keychain, or install,
# quit or register apps. Matched on the program's own name (no folder, no .exe).
NEVER_START = frozenset({
    "open", "xdg-open", "gio", "osascript", "say", "afplay", "security", "brew", "winget", "mas",
    "killall", "pkill", "kill", "taskkill", "launchctl", "lsregister", "defaults", "explorer",
    "rundll32", "mshta", "start", "reg", "msiexec", "choco", "scoop",
    # Phase 9: power, devices, backups, printing, the network and the screen
    "shutdown", "reboot", "halt", "caffeinate", "pmset", "diskutil", "tmutil", "fdesetup", "socketfilterfw",
    "softwareupdate", "system_profiler", "networksetup", "networkquality", "ping", "lsof", "lp", "lpstat",
    "screencapture", "powercfg", "manage-bde", "mpcmdrun", "fhmanagew", "netsh",
})
_SHELL_START = ("start-process", "invoke-item", "start ", "ii ")  # cmd /c start, powershell Start-Process

_PATH_EVENTS = {
    "open": (0,), "os.listdir": (0,), "os.scandir": (0,), "glob.glob": (0,), "glob.glob/2": (0,),
    "os.rename": (0, 1), "os.remove": (0,), "os.rmdir": (0,), "os.mkdir": (0,), "os.chmod": (0,),
    "os.chown": (0,), "os.utime": (0,), "os.truncate": (0,), "os.symlink": (1,), "os.link": (0, 1),
    "os.chdir": (0,), "os.chflags": (0,), "os.listxattr": (0,), "os.getxattr": (0,),
    "os.setxattr": (0,), "os.removexattr": (0,), "shutil.copyfile": (0, 1), "shutil.copymode": (0, 1),
    "shutil.copystat": (0, 1), "shutil.copytree": (0, 1), "shutil.rmtree": (0,), "shutil.move": (0, 1),
    "shutil.make_archive": (2,), "shutil.unpack_archive": (0, 1),
}
# os.symlink: only the link itself is a place touched; its target is text, relative to the link's folder.
_RUN_EVENTS = {"subprocess.Popen", "os.system", "os.posix_spawn", "os.exec", "os.spawn", "os.startfile",
               "webbrowser.open", "os.fork"}


class HomeGuardError(RuntimeError):
    """Something a test or an eval tried that would have touched the real computer."""


class _State:
    def __init__(self) -> None:
        self.on = False
        self.sound_ok = False
        self.homes: tuple[str, ...] = ()
        self.allowed: tuple[str, ...] = ()
        self.blocked: list[str] = []
        self.lock = threading.Lock()
        self.inside = threading.local()
        self.temp_home = ""
        self.net_ok: frozenset[str] = frozenset()  # F103: hosts a live run may reach besides this computer


S = _State()


def _norm(p) -> str:
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    p = os.path.abspath(os.fspath(p))
    verbatim = chr(92) * 2 + "?" + chr(92)  # Windows' long-path form names the same file
    if p.startswith(verbatim):
        p = chr(92) * 2 + p[8:] if p[4:8].upper() == "UNC" + chr(92) else p[4:]
    return p.lower() if _FOLD else p


def _under(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


def real_homes() -> tuple[str, ...]:
    """The real home folder, from the account itself (not HOME, which the guard moves)."""
    found = set()
    for env in ("HOME", "USERPROFILE"):
        v = os.environ.get(env)
        if v and not (S.temp_home and _under(_norm(v), _norm(S.temp_home))):
            found.add(v)
    if sys.platform != "win32":
        import pwd

        found.add(pwd.getpwuid(os.getuid()).pw_dir)
    else:
        drive, path = os.environ.get("HOMEDRIVE", ""), os.environ.get("HOMEPATH", "")
        if drive and path:
            found.add(drive + path)
    homes = []
    for h in found:
        for form in (h, os.path.realpath(h)):
            n = _norm(form)
            if n not in homes and n not in (os.sep, _norm(os.sep)):
                homes.append(n)
    return tuple(homes)


def allowed_roots() -> tuple[str, ...]:
    """Only these places under the home may be used: the repo, the Python install, the temp folder."""
    roots = [REPO, Path(sys.prefix), Path(sys.base_prefix), Path(sys.exec_prefix)]
    temp = tempfile.gettempdir()
    out = []
    for r in [*map(str, roots), temp]:
        for form in (r, os.path.realpath(r)):
            n = _norm(form)
            if n not in out:
                out.append(n)
    return tuple(out)


def blocked_path(p) -> bool:
    try:
        n = _norm(p)
    except (TypeError, ValueError):
        return False
    return any(_under(n, h) for h in S.homes) and not any(_under(n, a) for a in S.allowed)


def _program(argv0) -> str:
    name = os.path.basename(os.fsdecode(argv0) if isinstance(argv0, bytes) else str(argv0)).lower()
    return name[:-4] if name.endswith(".exe") else name


def blocked_program(args) -> str | None:
    if args is None:
        return None
    if isinstance(args, (str, bytes)):
        text = os.fsdecode(args) if isinstance(args, bytes) else args
        parts = text.split()
    else:
        parts = [os.fsdecode(a) if isinstance(a, bytes) else str(a) for a in args]
        text = " ".join(parts)
    if not parts:
        return None
    name = _program(parts[0])
    if name == "say" and parts[1:] == ["-v", "?"]:
        return None  # lists the installed voices; speaks nothing (tests/test_tts_mac.py)
    if name in NEVER_START:
        if name in ("say", "afplay") and S.sound_ok:
            return None
        return name
    if name in ("cmd", "powershell", "pwsh", "sh", "bash", "zsh") and any(s in text.lower() for s in _SHELL_START):
        return name + " (start)"
    if name in ("sh", "bash", "zsh") and any(f" {p} " in f" {text} " for p in ("open", "say", "osascript", "security")):
        return name + " (opens)"
    return None


def _block(kind: str, what: str) -> None:
    msg = f"home guard: {kind} blocked: {what}"
    with S.lock:
        S.blocked.append(msg)
    raise HomeGuardError(msg)


_NET_EVENTS = {"socket.getaddrinfo": 0, "socket.gethostbyname": 0, "socket.gethostbyname_ex": 0,
               "socket.gethostbyaddr": 0, "socket.connect": 1, "socket.sendto": 1, "socket.sendmsg": 1}
_LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback", "", "0.0.0.0", "::"}


def _net_blocked(host) -> str | None:
    """The host to name when reaching it isn't allowed (None: this computer, or a live run's own server)."""
    import ipaddress

    if host is None or isinstance(host, (int, bytes)) and not host:
        return None
    h = (host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)).strip("[]").lower().rstrip(".")
    if h in _LOCAL_NAMES or h.endswith(".localhost") or h in S.net_ok:
        return None
    try:
        ip = ipaddress.ip_address(h.split("%", 1)[0])
        return None if ip.is_loopback or ip.is_unspecified else h
    except ValueError:
        return h


def allow_hosts(hosts) -> None:
    """F103: the hosts a live eval may reach (its Oculiz AI server); [] for none. Never used offline."""
    S.net_ok = frozenset(str(h).lower().rstrip(".") for h in hosts if h)


def net_guard(allow=()) -> None:
    """F103's part of the guard alone (for a runner that doesn't move HOME, tests/guide_eval.py): the model hubs
    offline, and no host but this computer (and `allow`)."""
    global _installed_net
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    allow_hosts(allow)
    if not _installed_net:
        sys.addaudithook(_net_hook)
        _installed_net = True
    S.net_on = True


_installed_net = False


def _net_hook(event: str, args: tuple) -> None:
    if not getattr(S, "net_on", False) or event not in _NET_EVENTS:
        return
    i = _NET_EVENTS[event]
    target = args[i] if i < len(args) else None
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        if not isinstance(target, tuple) or not target:
            return  # a Unix socket (a path) or no address: this computer
        target = target[0]
    host = _net_blocked(target)
    if host:
        _block("network", f"{host} ({event})")


def _hook(event: str, args: tuple) -> None:
    if not S.on:
        return
    idx = _PATH_EVENTS.get(event)
    if idx is not None:
        if getattr(S.inside, "busy", False):
            return
        S.inside.busy = True
        try:
            for i in idx:
                if i < len(args) and isinstance(args[i], (str, bytes, os.PathLike)) and blocked_path(args[i]):
                    hit = args[i]
                    break
            else:
                return
        finally:
            S.inside.busy = False
        _block("path under the real home", f"{event} {os.fsdecode(hit) if isinstance(hit, bytes) else os.fspath(hit)}")
    if event not in _RUN_EVENTS:
        return
    if event == "webbrowser.open":
        _block("web page", str(args[0]) if args else "?")
    if event == "os.startfile":
        _block("startfile", str(args[0]) if args else "?")
    if event == "os.system":
        name = blocked_program(args[0] if args else None)
        if name:
            _block("program", name)
        return
    if event == "subprocess.Popen":
        executable, argv = args[0], args[1]
        first = argv[0] if isinstance(argv, (list, tuple)) and argv else None
        name = blocked_program(argv) or (blocked_program([executable]) if executable and executable != first else None)
    elif event in ("os.posix_spawn", "os.exec", "os.spawn"):
        path = args[1] if event == "os.spawn" else args[0]
        argv = args[2] if event == "os.spawn" else args[1]
        name = blocked_program([path]) or blocked_program(argv)
    else:
        return
    if name:
        _block("program", name)


# -- keychain and sound: fakes underneath, and the real ones stop -------------------------------------------

def _refuse(what: str):
    def refuse(*_a, **_k):
        if not S.on:
            raise HomeGuardError(f"home guard: {what} is off-limits in tests")
        _block("keychain" if "keychain" in what else "sound", what)
    return refuse


def _fence_keychain() -> None:
    import keyring

    from backend import keychain_vault

    for modname, cls in (("keyring.backends.macOS", "Keyring"), ("keyring.backends.Windows", "WinVaultKeyring"),
                         ("keyring.backends.SecretService", "Keyring"), ("keyring.backends.kwallet", "DBusKeyring"),
                         ("keyring.backends.libsecret", "Keyring")):
        try:
            mod = __import__(modname, fromlist=[cls])
            klass = getattr(mod, cls)
        except Exception:  # noqa: BLE001 - a backend this OS doesn't have
            continue
        for meth in ("get_password", "set_password", "delete_password", "get_credential"):
            if hasattr(klass, meth):
                setattr(klass, meth, _refuse(f"the real keychain ({modname}.{cls}.{meth})"))
    keyring.set_keyring(keychain_vault.MemoryKeyring())


def _fence_sound() -> None:
    if S.sound_ok:
        return
    try:
        # Making an engine and listing its voices is silent (GET /api/voice/voices does that on Windows, the
        # way `say -v ?` is allowed on macOS); everything that speaks or writes speech stops.
        from pyttsx3 import engine as _engine

        for name in ("say", "runAndWait", "startLoop", "iterate", "save_to_file"):
            if hasattr(_engine.Engine, name):
                setattr(_engine.Engine, name, _refuse(f"speech (pyttsx3 Engine.{name})"))
    except Exception:  # noqa: BLE001 - not installed on this OS
        pass
    try:
        import sounddevice

        for name in ("play", "OutputStream", "RawOutputStream", "Stream", "RawStream"):
            if hasattr(sounddevice, name):
                setattr(sounddevice, name, _refuse(f"sound output (sounddevice.{name})"))
    except Exception:  # noqa: BLE001 - no PortAudio on this machine
        pass


_installed = False


def install(keyring_token: dict | None = None, allow: tuple | list = ()) -> str:
    """Turn the guard on for this process (idempotent). Returns the temp home. `keyring_token`: secrets to
    put in the in-memory keychain (a live eval's sign-in token, read before the guard went on). `allow`: the
    one host a live eval may reach (F103); offline, nothing but this computer."""
    global _installed
    if not _installed:
        import run_tmp  # F88: in this run's folder, deleted at exit; a crashed run's, at the next start

        S.temp_home = os.path.realpath(run_tmp.mkdtemp("oculiz-test-home-"))  # /var is a link on macOS
        S.homes = real_homes()
        S.allowed = allowed_roots()
        S.sound_ok = os.environ.get("OCULIZ_AUDIBLE_TESTS") == "1"
        os.environ["HOME"] = S.temp_home
        os.environ["USERPROFILE"] = S.temp_home
        if sys.platform == "win32":
            os.environ["HOMEDRIVE"], os.environ["HOMEPATH"] = os.path.splitdrive(S.temp_home)
            # AppData too: only %TEMP% is allowed under the real profile (TEMP itself is left as it is).
            os.environ["APPDATA"] = os.path.join(S.temp_home, "AppData", "Roaming")
            os.environ["LOCALAPPDATA"] = os.path.join(S.temp_home, "AppData", "Local")
        sys.addaudithook(_hook)
        _installed = True
    net_guard(allow)
    _fence_keychain()
    _fence_sound()
    if keyring_token:
        import keyring

        for (service, user), secret in keyring_token.items():
            keyring.set_password(service, user, secret)
    S.on = True
    return S.temp_home


def take() -> list[str]:
    """What was blocked since the last take (and forget it)."""
    with S.lock:
        out, S.blocked[:] = list(S.blocked), []
    return out


@contextmanager
def expect_block():
    """For the guard's own tests: what the body tried is blocked, and the block is consumed here."""
    take()
    got: list[str] = []
    try:
        yield got
    except HomeGuardError:
        pass
    finally:
        got.extend(take())
