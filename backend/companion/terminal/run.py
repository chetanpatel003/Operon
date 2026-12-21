"""Run parsed commands: expand each into concrete steps (paths made absolute
from the folder the round is in, wildcards matched by code against the real
folder, case-insensitively; loops expanded; the 50-change cap counted), then
run each step with one platform function. Nothing here touches the OS: the
platform layer does (platform/files.py, opener.py, system.py, …), and each
platform call checks its paths again right before it acts.

expand() changes nothing, so a plan card can list exactly the steps that will
run. Facts (facts.py) are written from what the steps reported, and only
when every step of a command succeeded.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import re
from dataclasses import dataclass, field

from ... import testclock
from .. import files_translate as T
from .. import folders as folders_mod
from ..platform import links
from ..platform.files import FilesError
from . import facts9, fmt
from .command import ASK_FIRST, CHANGE, READ, Command

MAX_CHANGES = 50
LONG_OPS = ("install", "uninstall_pkg", "upgrade", "download", "virus_scan", "speed_test")  # progress card and Stop (F84)
NOT_YET = "I can't do that one yet."


@dataclass
class RunCtx:
    task_id: str
    home: str
    os_name: str = "mac"              # mac | win
    cwd: str = ""                     # where relative paths start ("cd" moves it); the home folder at first
    max_changes: int = MAX_CHANGES
    gone: set = field(default_factory=set)   # paths moved or trashed earlier in this round
    made: set = field(default_factory=set)   # folders made earlier in this round
    said: str = ""                    # the user's own words
    cancel: object = None             # Stop (a threading.Event), for the step running now (F84)
    progress: object = None           # text -> None: the progress card, for a long step (F84)
    n: int = 0                        # which long step this is ...
    of: int = 0                       # ... of how many
    deadline: float | None = None     # F102: the running command's deadline (time.monotonic()), or None
    limits: object = None             # F102: the running read step's walk.Limits (its Stop and the deadline)
    feed: object = None               # F102: the running command's progress feed (lines and status), or None

    def __post_init__(self):
        self.cwd = self.cwd or self.home

    @property
    def pm(self):
        """Path rules by the home folder's own form (Windows paths on Windows), whatever the host."""
        h = self.home
        return ntpath if ("\\" in h or (len(h) > 1 and h[1] == ":")) else posixpath


@dataclass
class Step:
    verb: str                         # the command's verb
    op: str                           # the platform operation
    args: dict
    tier: int = READ
    change: bool = False              # counts toward the change cap and the plan card
    weight: int = 1                   # F94: a folder target weighs the files inside it (cap and plan card)
    card: str = ""                    # F94: a protected folder's code-worded card


@dataclass
class Outcome:
    cmd: Command
    steps: list[Step] = field(default_factory=list)
    outs: list = field(default_factory=list)       # what each step reported
    ok: bool = False
    error: str = ""                                # one plain line when it didn't work
    code: str = ""                                 # refused, denied, missing, failed, too_many, not_yet, nothing
    journal: list = field(default_factory=list)    # undo records, in order
    notes: list[str] = field(default_factory=list)  # code's own lines ("No files match *.pdf.")
    folder: str = ""                               # refused: the folder that needs the user's OK
    tail: list[str] = field(default_factory=list)   # F102: said last ("Library (app data) isn't counted.")

    @property
    def changed(self) -> int:
        return sum(s.weight for s in self.steps if s.change)  # F94: a folder counts every file inside it


# -- paths ----------------------------------------------------------------------------------------------------------
def abs_path(word: T.Word | str, rc: RunCtx) -> str:
    t = word.text if isinstance(word, T.Word) else word
    pm = rc.pm
    if t.startswith("~"):
        t = rc.home + t[1:]
    if not (pm.isabs(t) or (pm is ntpath and len(t) > 1 and t[1] == ":")):
        t = pm.join(rc.cwd, t)
    return folders_mod.where_kept(pm.normpath(t), rc.home)


def matches(word: T.Word, rc: RunCtx, *, read: bool) -> list[str]:
    """A word's paths: itself, or a wildcard's matches in its folder (case-insensitive, by code)."""
    from ..platform import files as files_mod

    if word.pattern is None:
        return [abs_path(word, rc)]
    full = abs_path(T.Word(word.pattern), rc)
    folder, pat = rc.pm.split(full)
    if any(c in folder for c in "*?["):
        return _deep(full, rc, read=read)
    base = abs_path(T.Word(rc.pm.dirname(word.text) or "."), rc) if rc.pm.dirname(word.text) else rc.cwd
    hits = files_mod.glob(base, pat, rc.task_id, anywhere=read)
    return [h for h in hits if h not in rc.gone]


DEEP_MAX = 2000


def _deep(full: str, rc: RunCtx, *, read: bool) -> list[str]:
    """~/projects/*/node_modules: a wildcard in a folder's name, matched one level at a time by code
    (case-insensitive; never-touch skipped; links not followed)."""
    import fnmatch

    from .. import folders as folders_mod

    parts = full.replace("\\", "/").split("/") if rc.pm is posixpath else full.split("\\")
    i = next(k for k, x in enumerate(parts) if any(c in x for c in "*?["))
    sep = "/" if rc.pm is posixpath else "\\"
    roots = [sep.join(parts[:i]) or sep]
    for part in parts[i:]:
        nxt = []
        for r in roots:
            if not any(c in part for c in "*?["):
                cand = rc.pm.join(r, part)
                if os.path.lexists(cand):
                    nxt.append(cand)
                continue
            try:
                for e in os.scandir(r):
                    if fnmatch.fnmatch(e.name.lower(), part.lower()) and not links.is_link(e.path) \
                            and not folders_mod.never(e.path):
                        nxt.append(e.path)
            except OSError:
                continue
            if len(nxt) > DEEP_MAX:
                raise FilesError("too_many", "That matches too many places; name a smaller folder.")
        roots = nxt
    return sorted(p for p in roots if p not in rc.gone)


def _all(words, rc: RunCtx, *, read: bool, notes: list[str]) -> list[str]:
    out: list[str] = []
    for w in words:
        hits = matches(w, rc, read=read)
        if not hits and w.pattern is not None:
            notes.append(f"No files match {w.text}.")
        out += [h for h in hits if h not in out]
    return out


def _is_folder(p: str, rc: RunCtx) -> bool:
    return p in rc.made or (os.path.isdir(p) and not os.path.islink(p))


# -- expand: command → steps (changes nothing) ------------------------------------------------------------------------
def expand(cmd: Command, rc: RunCtx) -> Outcome:
    o = Outcome(cmd)
    try:
        fn = _EXPAND.get(cmd.verb)
        if fn is None:
            raise FilesError("not_yet", NOT_YET)
        fn(cmd, rc, o)
        _folder_targets(o, rc)
    except FilesError as e:
        o.code, o.error, o.folder = e.code, e.message, getattr(e, "folder", "")
        return o
    if o.changed > rc.max_changes:
        o.code, o.error = "too_many", (f"That's {o.changed:,} changes, more than the {rc.max_changes} I make in one go. "
                                       f"Try a smaller part first.")
        o.steps = []
    return o


# -- F94: a whole folder as a target ---------------------------------------------------------------------------------
_FOLDER_OPS = {"trash": "path", "move": "src", "rename": "src"}
KNOWN_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Movies")


def _files_in(p: str, limit: int) -> int:
    """The files under folder p (links not followed), counted up to limit + 1."""
    n = 0
    for _d, _ds, fs in links.walk(p):
        n += len(fs)
        if n > limit:
            return n
    return n


def protected_folders(rc: RunCtx) -> list[str]:
    """Folders a model-written change never moves or deletes as one tier-2 step: the home folder, the known folders
    (and OneDrive's roots), and every folder the user approved."""
    home = folders_mod.normalise(rc.home)
    out = [str(home)] + [str(home / k) for k in KNOWN_FOLDERS]
    try:
        out += [str(home / e.name) for e in os.scandir(home) if e.name.lower().startswith("onedrive") and e.is_dir()]
    except OSError:
        pass
    out += [str(folders_mod.normalise(f)) for f in folders_mod.saved()]
    return out


def is_protected(p: str, rc: RunCtx) -> bool:
    """p is a protected folder, or a parent of one (moving it would move them)."""
    real = str(folders_mod.normalise(p))
    return any(real == q or q.startswith(real.rstrip(os.sep) + os.sep) for q in protected_folders(rc))


def _folder_targets(o: Outcome, rc: RunCtx) -> None:
    """F94: a change whose target is a folder weighs the files inside it (the 50-change cap, the plan card over 3);
    one that is (or holds) a protected folder always asks on a card written by code, and over the cap is refused."""
    for s in o.steps:
        key = _FOLDER_OPS.get(s.op)
        p = s.args.get(key) if key and s.change else None
        if not isinstance(p, str) or not _is_folder(p, rc) or p in rc.made:
            continue
        n = _files_in(p, rc.max_changes)
        s.weight = max(1, n)
        if not is_protected(p, rc):
            continue
        name = os.path.basename(p.rstrip(os.sep)) or p
        files = f"{n:,} file{'s' if n != 1 else ''}"
        if n > rc.max_changes:
            raise FilesError("too_many", f"That's the whole {name} folder, with more than {rc.max_changes} files. "
                                         f"I don't move or delete that in one go, so nothing changed.")
        s.tier = ASK_FIRST
        if s.op == "trash":
            s.card = f"Move the whole {name} folder ({files}) to Oculiz's trash?"
        elif s.op == "move":
            s.card = f"Move the whole {name} folder ({files}) to {os.path.basename(str(s.args.get('dst', '')).rstrip(os.sep))}?"
        else:
            s.card = f"Rename the whole {name} folder ({files}) to {s.args.get('new_name', '')}?"


def _step(o: Outcome, op: str, tier: int = READ, **args) -> None:
    o.steps.append(Step(o.cmd.verb, op, args, tier, change=tier >= CHANGE))


def _x_cd(c, rc, o):
    p = abs_path(c.args["path"], rc)
    if not _is_folder(p, rc):
        raise FilesError("missing", f"There's no folder called {os.path.basename(p) or p}.")
    rc.cwd = p
    o.steps.append(Step("cd", "cd", {"path": p}))


def _x_list(c, rc, o):
    w = c.args["path"]
    if w.pattern is not None:  # ls *.pdf: the matches
        hits = matches(w, rc, read=True)
        if not hits:
            o.notes.append(f"No files match {w.text}.")
        _step(o, "stat_many", paths=hits)
        return
    args = {k: c.args.get(k) for k in ("sort", "reverse", "hidden", "limit") if c.args.get(k) not in (None, "")}
    _step(o, "list", folder=abs_path(w, rc), **args)


_FIND_KEYS = ("name", "newer_days", "older_days", "min_size", "max_size", "type", "max_depth", "sort", "reverse",
              "limit", "kind", "time_of", "spotlight")


def _search_args(q: dict, rc: RunCtx) -> dict:
    args = {k: q[k] for k in _FIND_KEYS if q.get(k) not in (None, "")}
    args["recursive"] = bool(q.get("recursive", True))
    if q.get("type") == "":
        args["type"] = ""
    args["folder"] = abs_path(q["path"], rc)
    return args


def _found(q: dict, rc: RunCtx) -> list[str]:
    """A query's matches, read now (for find … -delete and PowerShell loops)."""
    from ..platform import files as files_mod

    from ..platform import walk

    a = _search_args(q, rc)
    out = files_mod.search(a["folder"], rc.task_id, anywhere=True, limits=walk.Limits(deadline=rc.deadline),
                           prune=walk.size_skip(rc.home, rc.os_name),
                           **{k: v for k, v in a.items() if k not in ("folder", "spotlight")})  # never from an index
    if out.get("partial"):  # F102: never change from a list cut short by the time limit
        raise FilesError("timed_out", "That search took too long, so I didn't change anything.")
    if out.get("truncated") or out["total"] > len(out["entries"]):
        raise FilesError("too_many", f"That matches {out['total']:,} files, more than I change in one go.")
    return [rc.pm.join(a["folder"], r["name"]) for r in out["entries"]]


def _x_find(c, rc, o):
    q = c.args
    if q.get("newer_than") is not None:
        raise FilesError("not_yet", NOT_YET)
    if q.get("then") == "trash":
        for p in _found(q, rc):
            if p not in rc.gone:
                _step(o, "trash", CHANGE, path=p)
                rc.gone.add(p)
        if not o.steps:
            o.notes.append("Nothing matched, so nothing was deleted.")
        return
    # Step 10: a read find tries the name loosely when the pattern matches nothing (never for -delete above).
    _step(o, "search", **_search_args(q, rc), **({"loose": True} if q.get("name") else {}))


def _x_size(c, rc, o):
    """F102: a wildcard's matches leave out what size scans never walk (~/Library, AppData, the Trash: named once
    in a note); a disk's root is its free space instead of a walk of the whole disk."""
    from ..platform import walk

    w = c.args["path"]
    if w.pattern:
        skip = walk.size_skip(rc.home, rc.os_name)
        left = set()
        for p in matches(w, rc, read=True):
            if links.is_junction(p) and not walk.refused(p):
                continue  # a second way into a folder, which is counted where it really is
            label = skip(p, rc.pm.basename(p)) if _is_folder(p, rc) else ""
            if label:
                left.add(label)
                continue
            _step(o, "size", path=p)
        o.tail += [skipped_line(x, rc) for x in sorted(left)]
        return
    p = abs_path(w, rc)
    if _disk_root(p, rc):
        _step(o, "disk_free")
        return
    _step(o, "size", path=p)


def _disk_root(p: str, rc: RunCtx) -> bool:
    if rc.pm is ntpath:
        return bool(re.fullmatch(r"[A-Za-z]:[\\/]?", p))
    return p.rstrip("/") in ("", "/System/Volumes/Data")


def skipped_line(label: str, rc: RunCtx) -> str:
    """What a size scan left out, said once."""
    if label in ("Library", "AppData"):
        return f"{label} (app data) isn't counted."
    if label == "Trash":
        return "The Trash isn't counted." if rc.os_name != "win" else "The Recycle Bin isn't counted."
    if label == "Dependencies":
        return "Folders like node_modules and .git aren't searched."
    return "System folders aren't counted."


def _x_info(c, rc, o):
    _step(o, "stat_many", paths=_all(c.args["paths"], rc, read=True, notes=o.notes))


def _one(c, rc, key="path") -> str:
    hits = matches(c.args[key], rc, read=True)
    if len(hits) != 1:
        raise FilesError("missing" if not hits else "invalid",
                         "Nothing matches that." if not hits else "That matches more than one; I open one at a time.")
    return hits[0]


def _x_open(c, rc, o):
    _step(o, "open", READ if c.verb == "open" else ASK_FIRST, path=_one(c, rc))


def _x_reveal(c, rc, o):
    _step(o, "reveal", path=_one(c, rc))


def _x_open_url(c, rc, o):
    _step(o, "open_url", url=c.args["url"], app=c.args.get("app"))


def _x_make_folder(c, rc, o):
    p = abs_path(c.args["path"], rc)
    if not _is_folder(p, rc):
        _step(o, "make_folder", CHANGE, path=p)
    rc.made.add(p)


def _x_touch(c, rc, o):
    for w in c.args["paths"]:
        p = abs_path(w, rc)
        if not os.path.lexists(p):
            _step(o, "touch", CHANGE, path=p)


def _srcs(c, rc, o) -> list[str]:
    if "each" in c.args:
        return [p for p in _found(c.args["each"], rc) if p not in rc.gone]
    return [p for p in _all(c.args["srcs"], rc, read=c.verb == "copy", notes=o.notes) if p not in rc.gone]


def _x_move_copy(c, rc, o):
    srcs = _srcs(c, rc, o)
    dst_word: T.Word = c.args["dst"]
    dst = abs_path(dst_word, rc)
    many = len(srcs) > 1 or "each" in c.args or any(w.pattern is not None for w in c.args.get("srcs", []))
    into = many or dst_word.text.endswith(("/", "\\")) or _is_folder(dst, rc)
    op = "move" if c.verb == "move" else "copy"
    for s in srcs:
        if into:
            if rc.pm.normcase(rc.pm.dirname(s)) == rc.pm.normcase(dst) or s == dst:
                continue  # already there
            _step(o, op, CHANGE, src=s, dst=dst)
            rc.made.add(dst)
        elif rc.pm.dirname(s) == rc.pm.dirname(dst) and op == "move":
            _step(o, "rename", CHANGE, src=s, new_name=rc.pm.basename(dst))
        elif op == "move" and rc.pm.basename(s) == rc.pm.basename(dst):
            _step(o, "move", CHANGE, src=s, dst=rc.pm.dirname(dst))
        else:
            raise FilesError("not_yet", "Moving or copying to a new name isn't something I do yet: I move it into a "
                                        "folder, then rename it there.")
        if op == "move":
            rc.gone.add(s)


def _x_rename(c, rc, o):
    if "prefix" in c.args:  # a renaming loop: prefix each name
        for s in _srcs(c, rc, o):
            _step(o, "rename", CHANGE, src=s, new_name=c.args["prefix"] + rc.pm.basename(s))
            rc.gone.add(s)
        return
    hits = matches(c.args["src"], rc, read=False)
    if len(hits) != 1:
        raise FilesError("invalid", f"Rename needs exactly one file ({len(hits)} match).")
    _step(o, "rename", CHANGE, src=hits[0], new_name=c.args["new_name"])
    rc.gone.add(hits[0])


def _x_trash(c, rc, o):
    paths = _srcs(c, rc, o) if "each" in c.args else _all(c.args["paths"], rc, read=False, notes=o.notes)
    for p in paths:
        if p not in rc.gone:
            _step(o, "trash", CHANGE if c.verb == "trash" else ASK_FIRST, path=p)
            rc.gone.add(p)


def _x_zip(c, rc, o):
    srcs = _all(c.args["srcs"], rc, read=True, notes=o.notes)
    if not srcs:
        raise FilesError("missing", "There's nothing there to zip.")
    _step(o, "zip", CHANGE, srcs=srcs, out=abs_path(c.args["out"], rc))


def _x_unzip(c, rc, o):
    dest = c.args.get("dest")
    _step(o, "unzip", CHANGE, path=_one(c, rc), dest=abs_path(dest, rc) if dest is not None else None)


def _x_setting(c, rc, o):
    from ..platform import recipes

    dropped = recipes.DROPPED.get(recipes.recipe_name(c.args["name"]))
    if dropped:  # P6: Do Not Disturb, the firewall, users: said, never asked about or run
        o.code, o.error = "refused", dropped
        return
    value = c.args.get("value", "")
    if c.args["name"] == "dark_mode" and value == "toggle":  # F95: flip what it is now (a read; nothing changes yet)
        try:
            now = recipes.normalise("dark_mode", recipes.runner().read("dark_mode"))
        except Exception:  # noqa: BLE001
            raise FilesError("failed", "I couldn't read whether dark mode is on, so nothing changed.") from None
        value = "off" if now == "on" else "on"
    _step(o, "setting", CHANGE, name=c.args["name"], value=value)


def _x_recipe(tier: int):
    def f(c, rc, o):
        _step(o, "setting", tier, name=c.args["name"], value=c.args["value"])
    return f


def _x_power(action: str):
    def f(c, rc, o):
        # The words, not the model, say when: a delayed action is never turned into an immediate one.
        if _DELAY.search(rc.said):
            what = {"shut_down": "a shutdown", "restart": "a restart", "sleep": "sleep", "sign_out": "a sign-out"}
            o.code, o.error = "refused", f"I can't schedule {what[action]} yet."
            return
        _step(o, "power", ASK_FIRST, action=action)
    return f


_DELAY = re.compile(r"\b(?:in|after)\s+(?:\d+|a|an|one|two|five|ten|half)\b.{0,12}?\b(?:sec|min|hour|hr|ghant)|"
                    r"\b(?:at\s+\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?(?:\s|$)|tonight|tomorrow|later|when\s+)|"
                    r"\b(?:minute|ghante?)\s+(?:baad|mein)\b", re.I)


def _x_media(action: str):
    def f(c, rc, o):
        _step(o, "media", READ, action=action)
    return f


def _x_tab(verb: str):
    """PR G: a tab or window command on the browser in front; closing is a change (undo: the browser reopens it)."""
    def f(c, rc, o):
        _step(o, "tab", CHANGE if verb in ("close", "window_close") else READ, verb=verb,
              target=str(c.args.get("target") or ""))
    return f


def _x_screenshot(c, rc, o):
    # Live, 19 Dec: home + "Desktop" wasn't there (Windows keeps the Desktop in OneDrive), so the folder check fell back to
    # the home folder and refused it. Every user folder is found the way a typed path is (abs_path, where_kept)
    # The plan names the one new file it makes, so the folder card's rule for a new file the user asked for applies
    # to exactly that file (live, 19 Dec: "take a screenshot" asked "Let Oculiz work in Desktop?")
    # The folder: the one the command names, else the one the user's words name ("save it in Downloads"), else the
    # Desktop (live, 20 Dec: "save this screenshot in the Downloads folder" went to the Desktop).
    from ..platform import media

    folder = c.args.get("folder")
    where = abs_path(folder, rc) if folder else abs_path(said_folder(rc.said) or "~/Desktop", rc)
    _step(o, "screenshot", CHANGE, path=media.screenshot_path(where), target=c.args.get("target", "screen"))


_SAID_FOLDER = re.compile(r"\b(?:in|into|to|inside|under|on)\s+(?:the\s+|my\s+)?(downloads?|documents|desktop|pictures|photos)"
                          r"(?:\s+folder)?\b", re.I)
_FOLDER_OF = {"download": "~/Downloads", "downloads": "~/Downloads", "documents": "~/Documents", "desktop": "~/Desktop",
              "pictures": "~/Pictures", "photos": "~/Pictures"}


def said_folder(words: str) -> str:
    """The usual folder the user's words put something in ("save it in my Downloads folder", "on the desktop"), ""
    when none. A folder only mentioned ("tidy my downloads") puts nothing there."""
    m = _SAID_FOLDER.search(words or "")
    return _FOLDER_OF[m.group(1).lower()] if m else ""


def _x_copy(op: str):
    def f(c, rc, o):
        _step(o, op, READ, path=abs_path(c.args["path"], rc))
    return f


def _x_eject(c, rc, o):
    from ..platform import media

    try:
        name = media.find_drive(c.args["name"], rc.os_name)[0]
    except FilesError as e:
        o.code, o.error = e.code, e.message
        return
    _step(o, "eject", CHANGE, name=name)


def _x_print(c, rc, o):
    from ..platform import media

    path = abs_path(c.args["path"], rc)
    try:
        got = media.print_facts(path, rc.task_id, rc.os_name)
    except FilesError as e:
        o.code, o.error = e.code, e.message
        return
    _step(o, "print_file", ASK_FIRST, path=path, printer=got["printer"], pages=got["pages"])


def _x_automation_create(c, rc, o):
    from . import files_auto

    spec = files_auto.parse(rc.said, rc.home)
    if spec is None:
        o.code = "nothing"
        o.error = ('Tell me when and what, like "every Friday tidy my Downloads" or "when a PDF arrives in '
                   'Downloads move it to Documents/Invoices".')
        return
    spec = {**spec, **files_auto.approval(spec)}  # the card shows this very map, and it is what gets saved
    shown = files_auto.plain({**spec, "schedule": spec.get("schedule", {"kind": "daily", "time": "00:00"})}, rc.home)
    _step(o, "automation_create", ASK_FIRST, spec=spec, plain=shown, lines=files_auto.card_lines(spec, rc.home))


def _x_automation_change(c, rc, o):
    from . import files_auto

    a, problem = files_auto.find(c.args.get("name", ""), rc.said)
    if a is None:
        o.code, o.error = "missing", problem
        return
    how = c.args["how"]
    if how == "change":
        new = files_auto._time(rc.said)
        if not new or a["trigger"] != "schedule":
            o.code, o.error = "nothing", f"Tell me the new time for {a['title']}, like \"at 7 pm\"."
            return
        question = f"Run {a['title']} at {new} from now on?"
    else:
        question = f"{how.capitalize()} the automation {a['title']}? {a['prompt']}"
    _step(o, "automation_change", ASK_FIRST, id=a["id"], how=how, question=question, title=a["title"])


def _x_automation_delete(c, rc, o):
    from . import files_auto

    a, problem = files_auto.find(c.args.get("name", ""), rc.said)
    if a is None:
        o.code, o.error = "missing", problem
        return
    _step(o, "automation_delete", ASK_FIRST, id=a["id"], title=a["title"], plain=a["prompt"])


def _x_automation_review(c, rc, o):
    from . import files_auto

    a, problem = files_auto.find(c.args.get("name", ""), rc.said)
    if a is None:
        o.code, o.error = "missing", problem
        return
    if files_auto.changed(a):
        o.code, o.error = "refused", f"I can't run {a['title']}: {files_auto.CHANGED}"
        return
    moves = files_auto.plan(a, testclock.now())[:rc.max_changes]
    if not moves:
        o.code, o.error = "nothing", f"{a['title']} has nothing waiting."
        return
    for src, dst in moves:
        _step(o, "move", CHANGE, src=src, dst=dst, automation=a["id"], mark=files_auto._mark(src))


def _x_backup(c, rc, o):
    from ..platform import health

    what = "File History" if rc.os_name == "win" else "Time Machine"
    try:
        configured = health.backup_status(rc.os_name).get("configured")
    except FilesError as e:
        o.code, o.error = e.code, e.message
        return
    if not configured:
        o.code, o.error = "missing", f"{what} isn't set up, so there's nothing to start."
        return
    _step(o, "backup_now", ASK_FIRST, what=what)


def _x_scan(c, rc, o):
    if rc.os_name != "win":
        o.code = "refused"
        o.error = ("macOS has no built-in on-demand virus scanner. It checks apps itself when you open them; "
                   "ask me what looks suspicious in your Downloads.")
        return
    _step(o, "virus_scan", ASK_FIRST)


def _x_suspicious(c, rc, o):
    path = abs_path(c.args["path"] if c.args.get("path") else "~/Downloads", rc)
    _step(o, "suspicious", READ, path=path)


def _x_default_browser(c, rc, o):
    a = {"app": c.args["app"]}
    _shown_name(a, rc)
    _step(o, "default_browser", ASK_FIRST, **a)


def _x_empty_oculiz_trash(c, rc, o):
    _step(o, "empty_oculiz_trash", ASK_FIRST)


# -- P2: inside files ---------------------------------------------------------------------------------------------
def _x_read(c, rc, o):
    for p in _all(c.args["paths"], rc, read=True, notes=o.notes)[:3]:
        _step(o, "read_text", path=p, head=c.args.get("head"), tail=c.args.get("tail"))


def _x_search_text(c, rc, o):
    paths = _all(c.args["paths"], rc, read=True, notes=o.notes) if c.args.get("paths") else [rc.cwd]
    _step(o, "search_text", paths=paths, needle=c.args["needle"], ignore_case=bool(c.args.get("ignore_case", True)),
          recursive=bool(c.args.get("recursive", True)))


def _x_text(c, rc, o):
    p = abs_path(c.args["path"], rc) if c.verb == "text_create" else _one(c, rc)
    a = {k: v for k, v in c.args.items() if k != "path" and not isinstance(v, (T.Word, list))}
    _step(o, c.verb, CHANGE, path=p, **a)


def _x_doc(c, rc, o):
    _step(o, c.verb, CHANGE, path=abs_path(c.args["path"], rc), texts=list(c.args.get("texts") or []))


def _x_sheet_chart(c, rc, o):
    w = c.args["path"]
    hits = matches(w, rc, read=True)
    if len(hits) != 1:
        raise FilesError("missing", f"I couldn't find {os.path.basename(w.text) or w.text}." if not hits
                         else "That matches more than one file; name the one to chart.")
    if not os.path.isfile(hits[0]):
        raise FilesError("missing", f"I couldn't find {os.path.basename(hits[0])}.")
    _step(o, "sheet_chart", CHANGE, path=hits[0], y=c.args["y"], x=c.args.get("x", ""), kind=c.args.get("kind", ""),
          sheet=c.args.get("sheet", ""))


def _x_sheet_edit(c, rc, o):
    p = _one(c, rc)
    _step(o, "sheet_edit", CHANGE, path=p, what=c.args["what"], target=c.args["target"],
          values=list(c.args.get("values") or []), sheet=c.args.get("sheet", ""))


def _x_script(c, rc, o):
    _step(o, "script", ASK_FIRST, code=c.args["code"])


def _x_image(c, rc, o):
    srcs = [p for p in _all(c.args["srcs"], rc, read=True, notes=o.notes) if not _is_folder(p, rc)]
    if not srcs and not o.notes:
        raise FilesError("missing", "There are no pictures there.")
    a = {k: v for k, v in c.args.items() if k != "srcs"}
    for p in srcs:
        _step(o, c.verb, CHANGE, path=p, **a)


def _x_pdf_merge(c, rc, o):
    srcs = _all(c.args["srcs"], rc, read=True, notes=o.notes)
    if len(srcs) < 2:
        raise FilesError("invalid", "Merging needs at least two PDFs.")
    _step(o, "pdf_merge", CHANGE, srcs=srcs, out=abs_path(c.args["out"], rc))


def _x_pdf_split(c, rc, o):
    dest = c.args.get("dest")
    _step(o, "pdf_split", CHANGE, path=_one(c, rc), dest=abs_path(dest, rc) if dest is not None else None)


def _x_duplicates(c, rc, o):
    _step(o, "duplicates", path=abs_path(c.args["path"], rc))


# -- P3: apps; P4: storage -----------------------------------------------------------------------------------------
def _shown_name(a: dict, rc) -> None:
    """F100: cards and lines say the app's real name; what the step acts on is unchanged."""
    from ..platform import apps

    if isinstance(a.get("app"), str) and a["app"]:
        a["shown"] = apps.display_name(a["app"], rc.os_name)


def _x_app(op: str, tier: int):
    def f(c, rc, o):
        a = {k: v for k, v in c.args.items() if not isinstance(v, T.Word)}
        if isinstance(c.args.get("path"), T.Word):
            a["path"] = abs_path(c.args["path"], rc)
        _shown_name(a, rc)
        _step(o, op, tier, **a)
    return f


def _x_launch(c, rc, o):
    from ..platform import apps

    if apps.find_app(c.args["app"], rc.os_name) is None:
        from .. import sites

        web = sites.web_for_app(c.args["app"])
        if web is not None:
            # F268 (Chetan, 12 Dec 2026): the app isn't installed and its website is known: ask, on a card written by
            # code, before opening the site in the browser (Open / Cancel; 60 s is Cancel)
            name, url = web
            from urllib.parse import urlsplit

            host = (urlsplit(url).hostname or url).removeprefix("www.")
            _step(o, "open_url", ASK_FIRST, url=url)
            o.steps[-1].card = f"{name} isn't installed as an app. Open {host} in your browser instead?"
            return
        raise FilesError("missing", f"{apps.display_name(c.args['app'], rc.os_name) or c.args['app']} isn't installed.")
    _step(o, "launch", READ, app=c.args["app"])


def _x_caches(c, rc, o):
    paths = [p for p in _all(c.args["paths"], rc, read=True, notes=o.notes) if p not in rc.gone]
    if not paths:
        if not o.notes:
            o.notes.append("The caches folder is empty already.")
        return
    rc.gone.update(paths)
    _step(o, "cache_trash", ASK_FIRST, paths=paths)  # one card for all of them


def _x_empty_system_trash(c, rc, o):
    from ..platform import system

    if rc.os_name != "win":
        raise FilesError("refused", system.MAC_TRASH_BLOCKED)
    info = system._recycle()
    if not info["items"]:
        raise FilesError("nothing", "The Recycle Bin is empty already.")
    _step(o, "empty_system_trash", ASK_FIRST, bytes=info["bytes"], items=info["items"])


def _x_read_only(op: str):
    def f(c, rc, o):
        _step(o, op, **{k: v for k, v in c.args.items() if not isinstance(v, (T.Word, list))})
    return f


_EXPAND = {
    "cd": _x_cd, "list": _x_list, "find": _x_find, "size": _x_size, "info": _x_info, "open": _x_open,
    "open_risky": _x_open, "reveal": _x_reveal, "open_url": _x_open_url, "make_folder": _x_make_folder,
    "touch": _x_touch, "move": _x_move_copy, "copy": _x_move_copy, "rename": _x_rename, "trash": _x_trash,
    "dev_junk": _x_trash, "zip": _x_zip, "unzip": _x_unzip, "setting": _x_setting,
    "device_setting": _x_recipe(CHANGE), "wifi_off": _x_recipe(ASK_FIRST), "keep_awake": _x_recipe(CHANGE),
    "lock_screen": _x_recipe(CHANGE), "sleep": _x_power("sleep"), "restart": _x_power("restart"),
    "shut_down": _x_power("shut_down"), "sign_out": _x_power("sign_out"), "default_browser": _x_default_browser,
    "empty_oculiz_trash": _x_empty_oculiz_trash, "memory": _x_read_only("memory"),
    "processes": _x_read_only("processes"), "system_info": _x_read_only("system_info"),
    "battery": _x_read_only("battery"), "disk_free": _x_read_only("disk_free"),
    "read": _x_read, "search_text": _x_search_text, "text_replace": _x_text, "text_append": _x_text,
    "text_create": _x_text, "image_convert": _x_image, "image_resize": _x_image, "image_rotate": _x_image,
    "pdf_merge": _x_pdf_merge, "pdf_split": _x_pdf_split, "duplicates": _x_duplicates,
    "doc_create": _x_doc, "doc_append": _x_doc, "sheet_chart": _x_sheet_chart, "sheet_edit": _x_sheet_edit,
    "make": _x_doc,
    "script": _x_script,
    "apps_list": _x_read_only("apps_list"), "launch_app": _x_launch, "launch_app_elsewhere": _x_app("launch", ASK_FIRST),
    "open_with": _x_app("open_with", READ), "quit_app": _x_app("quit", ASK_FIRST),
    "force_quit_app": _x_app("force_quit", ASK_FIRST), "install": _x_app("install", ASK_FIRST),
    "uninstall_pkg": _x_app("uninstall_pkg", ASK_FIRST), "upgrade": _x_app("upgrade", ASK_FIRST),
    "uninstall_app": _x_app("uninstall_app", ASK_FIRST), "startup_list": _x_read_only("startup_list"),
    "startup_remove": _x_app("startup_remove", ASK_FIRST), "default_app": _x_app("default_app", ASK_FIRST),
    "download": _x_app("download", ASK_FIRST), "caches_clear": _x_caches,
    "empty_system_trash": _x_empty_system_trash,
    "disk_report": _x_read_only("disk_report"),
    **{v: _x_read_only(v) for v in ("battery_health", "os_status", "updates", "update_page", "backup_status",
                                    "encryption", "firewall", "devices", "network", "internet_check", "speed_test",
                                    "speed_site")},
    "media_play_pause": _x_media("play_pause"), "media_next": _x_media("next"),
    "media_previous": _x_media("previous"), "screenshot": _x_screenshot,
    **{f"tab_{v}": _x_tab(v) for v in ("new", "reload", "back", "forward", "next", "prev", "goto")},
    "tab_close": _x_tab("close"), "window_close": _x_tab("window_close"),
    "copy_path": _x_copy("copy_path"), "copy_text": _x_copy("copy_text"), "eject": _x_eject, "print_file": _x_print,
    "backup_now": _x_backup, "virus_scan": _x_scan, "suspicious": _x_suspicious,
    "automation_create": _x_automation_create, "automation_change": _x_automation_change,
    "automation_delete": _x_automation_delete, "automation_review": _x_automation_review,
    "automation_list": _x_read_only("automation_list"),
}


# -- do: one step → the platform -------------------------------------------------------------------------------------
def do(step: Step, rc: RunCtx):
    """Run one step; returns what it reported. Raises FilesError when it didn't happen."""
    from ..platform import files as F, opener, system

    a, t = step.args, rc.task_id
    if step.op == "cd":
        return {"path": a["path"]}
    if step.op == "list":
        return F.list_dir(a["folder"], t, anywhere=True, **{k: v for k, v in a.items() if k != "folder"})
    if step.op == "search":
        from ..platform import walk

        return F.search(a["folder"], t, anywhere=True, limits=rc.limits,
                        prune=walk.search_skip(rc.home, rc.os_name, a.get("name") or ""),
                        **{k: v for k, v in a.items() if k != "folder"})
    if step.op == "stat_many":
        rows = []
        for p in a["paths"]:
            r = F.stat(p, t, anywhere=True)
            r["path"] = p
            rows.append(r)
        return {"entries": rows, "total": len(rows)}
    if step.op == "size":
        from ..platform import walk

        feed = rc.feed
        return F.size(a["path"], t, anywhere=True, limits=rc.limits, skip=walk.size_skip(rc.home, rc.os_name),
                      progress=(lambda b, n: feed.status(f"Counted {fmt.size(b)} so far")) if feed else None)
    if step.op == "disk_report":
        from ..platform import walk

        feed = rc.feed
        return walk.disk_report(rc.home, rc.os_name, rc.limits or walk.NO_LIMITS,
                                on_line=(lambda name, n, cut: feed.line(
                                    f"{name}: {'at least ' if cut else ''}{fmt.size(n)}")) if feed else None)
    if step.op == "open":
        return opener.open_path(a["path"], rc.os_name)
    if step.op == "reveal":
        return opener.reveal(a["path"], rc.os_name)
    if step.op == "open_url":
        return opener.open_url(a["url"], rc.os_name, a.get("app"))
    if step.op == "make_folder":
        return F.make_folder(a["path"], t)
    if step.op == "touch":
        return F.touch(a["path"], t)
    if step.op == "move":
        return F.move(a["src"], a["dst"], t)
    if step.op == "copy":
        return F.copy(a["src"], a["dst"], t)
    if step.op == "rename":
        return F.rename(a["src"], a["new_name"], t)
    if step.op == "trash":
        return F.trash(a["path"], t)
    if step.op == "zip":
        return F.zip_paths(a["srcs"], a["out"], t)
    if step.op == "unzip":
        return F.unzip(a["path"], a.get("dest"), t)
    if step.op == "empty_oculiz_trash":
        from . import trash

        out = trash.empty()
        return {"op": "empty_trash", "count": out["files"], "bytes": out["bytes"]}
    from ..platform import content

    if step.op == "read_text":
        return content.read_text(a["path"], t, a.get("head"), a.get("tail"))
    if step.op == "search_text":
        return content.search_text(a["paths"], a["needle"], t, a.get("ignore_case", True), a.get("recursive", True))
    if step.op == "text_replace":
        return content.text_replace(a["path"], a["old"], a["new"], t, bool(a.get("all", True)))
    if step.op == "text_append":
        return content.text_append(a["path"], a["text"], t)
    if step.op == "text_create":
        return content.text_create(a["path"], a.get("text", ""), t, bool(a.get("overwrite")))
    if step.op == "image_convert":
        return content.image_convert(a["path"], a["fmt"], t)
    if step.op == "image_resize":
        return content.image_resize(a["path"], float(a["value"]), a.get("unit", "px"), t)
    if step.op == "image_rotate":
        return content.image_rotate(a["path"], int(a["degrees"]), t)
    if step.op == "pdf_merge":
        return content.pdf_merge(a["srcs"], a["out"], t)
    if step.op == "pdf_split":
        return content.pdf_split(a["path"], a.get("dest"), t)
    if step.op == "duplicates":
        return content.duplicates(a["path"], t)
    if step.op in ("doc_create", "doc_append", "sheet_chart", "sheet_edit", "make"):
        from ..platform import docs

        if step.op == "make":
            return docs.make(a["path"], a.get("texts") or [], t)
        if step.op == "sheet_chart":
            return docs.sheet_chart(a["path"], a["y"], a.get("x", ""), a.get("kind", ""), t, a.get("sheet", ""),
                                    a.get("copy_to", ""))
        if step.op == "sheet_edit":
            return docs.sheet_edit(a["path"], a["what"], a["target"], a.get("values") or [], t, a.get("sheet", ""),
                                   a.get("copy_to", ""))
        if step.op == "doc_append":
            return docs.doc_append(a["path"], a.get("texts") or [], t, a.get("copy_to", ""))
        return docs.doc_create(a["path"], a.get("texts") or [], t)
    if step.op == "script":
        from ..platform import script

        return script.run(a["code"], t, rc.home, rc.cwd, cancel=rc.cancel)
    from ..platform import apps

    if step.op == "apps_list":
        return apps.installed(rc.os_name)
    if step.op == "launch":
        return apps.launch(a["app"], rc.os_name)
    if step.op == "open_with":
        return apps.open_with(a["path"], a["app"], t, rc.os_name)
    if step.op in ("quit", "force_quit"):
        return apps.quit(a["app"], step.op == "force_quit", rc.os_name)
    if step.op == "install":
        return apps.install(a["pkg"], bool(a.get("cask")), rc.os_name, cancel=rc.cancel, progress=rc.progress)
    if step.op == "uninstall_pkg":
        return apps.uninstall_pkg(a["pkg"], bool(a.get("cask")), rc.os_name, cancel=rc.cancel, progress=rc.progress)
    if step.op == "upgrade":
        return apps.upgrade(list(a.get("pkgs") or []), rc.os_name, cancel=rc.cancel, progress=rc.progress)
    if step.op == "uninstall_app":
        return apps.uninstall_app(a["path"], t, rc.os_name)
    if step.op == "startup_list":
        return apps.startup_list(rc.os_name)
    if step.op == "startup_remove":
        return apps.startup_remove(a["name"], t, rc.os_name)
    if step.op == "default_app":
        return apps.default_app(a["ext"], a["app"], rc.os_name)
    if step.op == "tab":
        from ..platform import browser_tabs

        return browser_tabs.tab(a["verb"], a.get("target", ""), rc.os_name)
    if step.op in ("media", "screenshot", "copy_path", "copy_text", "eject", "print_file"):
        from ..platform import media

        if step.op == "media":
            return media.media(a["action"], rc.os_name)
        if step.op == "screenshot":
            return media.screenshot(a["path"], a["target"], t, rc.os_name)
        if step.op == "eject":
            return media.eject(a["name"], rc.os_name)
        return getattr(media, step.op)(a["path"], t, rc.os_name)
    if step.op.startswith("automation_"):
        from ..platform import auto

        if step.op == "automation_create":
            return auto.create(a["spec"], rc.home)
        if step.op == "automation_list":
            return auto.listing()
        if step.op == "automation_delete":
            return auto.delete(a["id"], a["title"])
        return auto.change(a["id"], a["how"], rc.said)
    if step.op in ("backup_now", "virus_scan", "suspicious"):
        from ..platform import protect

        if step.op == "backup_now":
            return protect.backup_now(rc.os_name)
        if step.op == "virus_scan":
            return protect.virus_scan(rc.os_name, cancel=rc.cancel, progress=rc.progress)
        return protect.suspicious(a["path"], t, rc.os_name)
    if step.op in facts9.health_ops():
        from ..platform import health

        if step.op == "speed_test":
            return health.speed_test(rc.os_name, cancel=rc.cancel, progress=rc.progress)
        return getattr(health, step.op)(rc.os_name)
    if step.op == "power":
        from ..platform import power

        return power.act(a["action"], rc.os_name)
    if step.op == "default_browser":
        return apps.default_browser(a["app"], rc.os_name)
    if step.op == "download":
        return apps.download(a["url"], a["dest"], a.get("name", ""), t, cancel=rc.cancel, progress=rc.progress)
    if step.op == "cache_trash":
        recs = [system.trash_cache(p, t) for p in a["paths"]]
        return {"op": "batch", "items": recs, "bytes": sum(r.get("bytes", 0) for r in recs)}
    if step.op == "empty_system_trash":
        return system.empty_system_trash(rc.os_name)
    if step.op == "memory":
        return system.memory()
    if step.op == "processes":
        return system.processes(a.get("sort", ""), a.get("name", ""), a.get("limit"))
    if step.op == "system_info":
        return system.system_info(rc.os_name)
    if step.op == "battery":
        return system.battery()
    if step.op == "disk_free":
        return system.disk()
    raise FilesError("not_yet", NOT_YET)


def _tree_size(root) -> int:
    total = 0
    for dirpath, _dirs, files in links.walk(root):
        for n in files:
            try:
                total += os.lstat(os.path.join(dirpath, n)).st_size
            except OSError:
                pass
    return total


def run(o: Outcome, rc: RunCtx, *, stop=None) -> Outcome:
    """Run an expanded command's steps in order; the first failure stops it. `stop()` true: stop before the next."""
    if o.code:
        return o
    for s in o.steps:
        if stop is not None and stop():
            o.code, o.error = "stopped", "Stopped."
            return o
        if s.op == "setting":
            raise ValueError("settings run through act() (recipes): the engine sends them there")
        try:
            out = do(s, rc)
        except FilesError as e:
            o.code, o.error = e.code, e.message
            return o
        o.outs.append(out)
        if s.change and isinstance(out, dict) and out.get("op") not in (None, "none", "empty_trash"):
            o.journal.append(out)
    o.ok = True
    return o
