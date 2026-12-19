"""Phase 7.2 (c): the Files model's script, translated into Oculiz's own
actions. Never run: no shell is started, nothing in the text is executed.

The model answers with a short reply and/or one fenced script, bash on
macOS and PowerShell on Windows (a fence's tag says which; untagged means
the platform's). Each line is tokenised here, by rules written for this
(bash: POSIX quoting as shlex does it, keeping which characters were
quoted so a quoted * stays a *; PowerShell: its quotes and parameters), and
mapped to an operation:

    bash                               PowerShell                              operation
    ls [-laShtr1] [path…]              Get-ChildItem / dir / ls [-Path] P       list
    find P [-maxdepth N] [-type f|d]   Get-ChildItem P -Recurse [-Filter G]     find
      [-name|-iname G] [-mtime ±N]       [-File|-Directory] [-Depth N]
      [-size ±N[ckMG]] [-newer F]        [| Where-Object {…}] [| Sort-Object …
                                         | Select-Object -First N]
    find … -delete                     … | Remove-Item                          trash each match
    du -s[h] P…                        (Get-ChildItem P -Recurse |               size
                                         Measure-Object Length -Sum).Sum
    mkdir [-p] D…                      New-Item -ItemType Directory [-Path] D    make_folder
                                       / mkdir / md
    mv S… D                            Move-Item [-Path] S [-Destination] D     move (rename in place)
                                       Rename-Item [-Path] S [-NewName] N       rename
    cp [-r] S… D                       Copy-Item [-Recurse] S D                 copy
    rm [-rf…] P… / rmdir               Remove-Item [-Recurse] [-Force] P…       trash (never permanent)
    cd P                               Set-Location / cd P                      where relative paths start
    oculiz setting NAME VALUE          (the same)                               a settings recipe

Where-Object takes one or two clauses joined by -and, each
`$_.LastWriteTime -gt|-lt|-ge|-le (Get-Date).AddDays(-N)` or
`$_.Length -gt|-lt|-ge|-le N[KB|MB|GB]`. No other pipe is allowed.

Refused, with a reason the model gets back for one rewrite: any other
command (curl, sudo, chmod, open, echo, cat…), pipes (but the PowerShell
forms above), redirects, ;, &&, ||, $( ), backticks, braces, subshells,
variables other than ~, $HOME and $env:USERPROFILE, and line
continuations. Globs (* ? […]) are kept as patterns: files_loop expands
them against the real folder (never a shell), and every path, including
destinations, goes through the approved folders, the never-touch list and
the gate when it runs.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field

BASH, POWERSHELL = "bash", "powershell"
_TAGS = {"bash": BASH, "sh": BASH, "zsh": BASH, "shell": BASH, "console": BASH,
         "powershell": POWERSHELL, "ps1": POWERSHELL, "ps": POWERSHELL, "pwsh": POWERSHELL}
OLD_FORMAT = "Write the commands as a fenced script (```bash or ```powershell), not as function calls."


class Refuse(Exception):
    """A line Oculiz won't run, and why (sent back to the model)."""


@dataclass
class Word:
    text: str                 # the word, with ~ / $HOME / $env:USERPROFILE expanded
    pattern: str | None = None  # a glob pattern (fnmatch) when it has unquoted * ? [ ; else None


@dataclass
class Op:
    kind: str     # cd, list, find, size, make_folder, move, copy, rename, trash, setting
    args: dict
    line: int     # 1-based line in the script
    text: str     # the line as written


@dataclass
class Refusal:
    line: int
    text: str
    reason: str


@dataclass
class Script:
    answer: str = ""          # the reply's words outside the script
    dialect: str = BASH
    raw: str = ""             # the script as written (shown behind "Show script"; never traced)
    ops: list[Op] = field(default_factory=list)
    refused: list[Refusal] = field(default_factory=list)

    @property
    def has_script(self) -> bool:
        return bool(self.raw.strip())


def dialect_for(os_name: str) -> str:
    return POWERSHELL if (os_name or "").lower().startswith("win") else BASH


# -- the reply ------------------------------------------------------------------------------------
_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[^\n]*\n(.*?)(?:```|\Z)", re.S)
_OLD_CALL = re.compile(r"^\s*(?:[-*]\s+|\d+[.)]\s+)?`?\s*(say|done|list|stat|search|read_text|move|rename|copy|"
                       r"make_folder|write_text|trash|empty_trash)\s*\(", re.M)


_BARE_SETTING = re.compile(r"^[ \t]*`?(oculiz[ \t]+setting[ \t]+[A-Za-z_]+[ \t]+[^`\n]+?)`?[ \t]*$", re.M)


def split_reply(reply: str, default: str = BASH) -> tuple[str, str, str]:
    """(answer, script, dialect): the words, the fenced script(s), and the
    dialect the fence names (else the platform's)."""
    text = reply or ""
    fences = list(_FENCE.finditer(text))
    if not fences:
        # F77: a bare `oculiz setting NAME VALUE` line (the live model often leaves the fence
        # off a one-line answer) is that setting; nothing else unfenced is ever a script.
        bare = [m.group(1) for m in _BARE_SETTING.finditer(text)]
        if bare:
            return _BARE_SETTING.sub("", text).strip(), "\n".join(bare), default
        return text.strip(), "", default
    dialect = next((_TAGS[m.group(1).lower()] for m in fences if m.group(1).lower() in _TAGS), default)
    script = "\n".join(m.group(2).rstrip("\n") for m in fences)
    answer = _FENCE.sub("", text).strip()
    return answer, script, dialect


def translate(reply: str, *, home: str, default: str = BASH, windows_paths: bool | None = None) -> Script:
    """The reply, translated. Never raises: a line that can't be run is a Refusal."""
    answer, script, dialect = split_reply(reply, default)
    out = Script(answer=answer, dialect=dialect, raw=script)
    if not script and _OLD_CALL.search(reply or ""):
        # The old call format (list("."), move("a", "b")…): one clean refusal, no partial actions.
        out.answer = ""
        out.refused.append(Refusal(0, "", OLD_FORMAT))
        return out
    win = (os.sep == "\\") if windows_paths is None else windows_paths
    for i, line in enumerate(script.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("$ ") or s.startswith("PS> ") or s.startswith("> "):
            s = s.split(" ", 1)[1].strip()  # a prompt sign copied in front
        try:
            ops = (_bash_line if dialect == BASH else _ps_line)(s, home, win)
        except Refuse as e:
            out.refused.append(Refusal(i, s[:200], str(e)))
            continue
        out.ops += [Op(k, a, i, s[:200]) for k, a in ops]
    return out


# -- shared ----------------------------------------------------------------------------------------
_GLOB_CHARS = "*?["


def _lit(ch: str) -> str:
    """One literal character, as an fnmatch pattern."""
    return f"[{ch}]" if ch in "*?[]" else ch


def has_glob(w: Word) -> bool:
    return w.pattern is not None


def matches(name: str, pattern: str) -> bool:
    """A glob, case-insensitively (platform/files.match_name: the same rule the folder is matched with)."""
    from .platform.files import match_name

    return match_name(name, pattern)


def _num(s: str, what: str) -> float:
    try:
        return float(s)
    except ValueError:
        raise Refuse(f"{what} needs a number, not {s!r}") from None


_UNIT = {"c": 1, "": 512, "b": 512, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
_PS_UNIT = {"": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4}


def _setting(words: list[Word]) -> list[tuple[str, dict]]:
    """oculiz setting NAME VALUE (a settings recipe), or oculiz empty-trash
    (Oculiz's own trash only; the gate always asks)."""
    if len(words) == 2 and words[1].text.lower() in ("empty-trash", "empty_trash"):
        return [("empty_trash", {})]
    if len(words) < 3 or words[1].text.lower() != "setting":
        raise Refuse("write a setting as: oculiz setting NAME VALUE")
    return [("setting", {"name": words[2].text.lower(), "value": " ".join(w.text for w in words[3:])})]


# -- bash ------------------------------------------------------------------------------------------
_VAR = re.compile(r"\$(\{HOME\}|HOME\b)")


def _bash_words(line: str, home: str) -> list[Word]:
    words: list[Word] = []
    cur, pat, started, globbed = [], [], False, False
    i, n = 0, len(line)

    def end():
        nonlocal cur, pat, started, globbed
        if started:
            words.append(Word("".join(cur), "".join(pat) if globbed else None))
        cur, pat, started, globbed = [], [], False, False

    def lit(s: str):
        nonlocal started
        started = True
        cur.append(s)
        pat.extend(_lit(c) for c in s)

    def var(j: int) -> int:
        """$… at line[j]: $HOME or ${HOME} → home; anything else refused."""
        if line.startswith("$(", j):
            raise Refuse("$( ) isn't allowed: write the command on its own line")
        m = _VAR.match(line, j)
        if m:
            lit(home)
            return m.end()
        m = re.match(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", line[j:])
        if m:
            raise Refuse(f"variables aren't allowed (${m.group(1)}); only ~ and $HOME")
        lit("$")
        return j + 1

    while i < n:
        c = line[i]
        if c in " \t":
            end()
            i += 1
        elif c == "#" and not started:
            break
        elif c == "'":
            j = line.find("'", i + 1)
            if j < 0:
                raise Refuse("a quote isn't closed")
            lit(line[i + 1:j])
            started = True
            i = j + 1
        elif c == '"':
            i += 1
            started = True
            while True:
                if i >= n:
                    raise Refuse("a quote isn't closed")
                d = line[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < n and line[i + 1] in '$`"\\':
                    lit(line[i + 1])
                    i += 2
                elif d == "`":
                    raise Refuse("backticks aren't allowed")
                elif d == "$":
                    i = var(i)
                else:
                    lit(d)
                    i += 1
        elif c == "\\":
            if i + 1 >= n:
                raise Refuse("one command per line: no line continuations")
            lit(line[i + 1])
            i += 2
        elif c == "$":
            i = var(i)
        elif c == "`":
            raise Refuse("backticks aren't allowed")
        elif c == "|":
            raise Refuse("pipes aren't allowed: one command per line" if not line.startswith("||", i)
                         else "|| isn't allowed: one command per line")
        elif c == ";":
            raise Refuse("; isn't allowed: one command per line")
        elif c == "&":
            raise Refuse("&& and & aren't allowed: one command per line")
        elif c in "<>":
            raise Refuse("redirects (> <) aren't allowed")
        elif c in "{}":
            raise Refuse("braces aren't allowed: write each name out")
        elif c in "()":
            raise Refuse("subshells and ( ) aren't allowed")
        elif c == "~" and not started and (i + 1 == n or line[i + 1] in "/ \t"):
            lit(home)
            i += 1
        elif c in _GLOB_CHARS or c == "]":
            started, globbed = True, globbed or c != "]"
            cur.append(c)
            pat.append(c)  # unquoted: a glob character (] closes a [ class)
            i += 1
        else:
            lit(c)
            i += 1
    end()
    return words


def _flags(words: list[Word], allowed: str, cmd: str) -> tuple[set[str], list[Word]]:
    """Short flags (-rf, -p…) and the rest; "--" ends the flags."""
    flags, rest, done = set(), [], False
    for w in words:
        if not done and w.text == "--":
            done = True
        elif not done and w.text.startswith("-") and len(w.text) > 1 and w.pattern is None:
            for ch in w.text[1:]:
                if ch not in allowed:
                    raise Refuse(f"{cmd} -{ch} isn't supported")
                flags.add(ch)
        else:
            rest.append(w)
    return flags, rest


def _bash_line(line: str, home: str, win: bool) -> list[tuple[str, dict]]:
    words = _bash_words(line, home)
    if not words:
        return []
    cmd, args = words[0].text, words[1:]
    if cmd == "oculiz":
        return _setting(words)
    if cmd == "cd":
        return [("cd", {"path": args[0] if args else Word(home)})]
    if cmd == "ls":
        flags, paths = _flags(args, "laAhSthrR1GFd", "ls")
        sort = "size" if "S" in flags else "modified" if "t" in flags else ""
        if "R" in flags:  # ls -lSR: every file below, biggest first (the 10 biggest files)
            return [("find", {"path": p, "type": "f", "recursive": True, "then": "", "sort": sort,
                              "reverse": "r" in flags}) for p in (paths or [Word(".")])]
        hidden = bool(flags & {"a", "A"})
        # Step 12: `ls -l` of a folder prints "total N" first; filters.apply counts it (ls -lS | head -n 2 = 1 file)
        long = "l" in flags and "d" not in flags
        return [("list", {"path": p, "sort": sort, "reverse": "r" in flags, "hidden": hidden,
                          **({"long": True} if long else {})})
                for p in (paths or [Word(".")])]
    if cmd == "find":
        return _bash_find(args)
    if cmd == "du":
        flags, paths = _flags(args, "shckma", "du")
        return [("size", {"path": p}) for p in (paths or [Word(".")])]
    if cmd == "mkdir":
        flags, paths = _flags(args, "pv", "mkdir")
        if not paths:
            raise Refuse("mkdir needs a folder name")
        return [("make_folder", {"path": p}) for p in paths]
    if cmd in ("mv", "cp"):
        flags, rest = _flags(args, "fivnrRpav" if cmd == "cp" else "finv", cmd)
        if len(rest) < 2:
            raise Refuse(f"{cmd} needs what to {'move' if cmd == 'mv' else 'copy'} and where to")
        kind = "move" if cmd == "mv" else "copy"
        return [(kind, {"srcs": rest[:-1], "dst": rest[-1]})]
    if cmd in ("rm", "rmdir"):
        flags, paths = _flags(args, "rRfivdP" if cmd == "rm" else "pv", cmd)
        if not paths:
            raise Refuse(f"{cmd} needs what to remove")
        return [("trash", {"paths": paths})]
    raise Refuse(f"{cmd} isn't one of the commands Oculiz runs (ls, find, du, mkdir, mv, cp, rm, cd)")


def _bash_find(args: list[Word]) -> list[tuple[str, dict]]:
    """find P… [tests]: one search per folder named (phase 8: `find ~/Desktop ~/Documents -iname '*x*'`)."""
    i, paths = 0, []
    while i < len(args) and not args[i].text.startswith("-") and args[i].text not in ("!", "("):
        paths.append(args[i])
        i += 1
    if len(paths) > MAX_FOLDERS:
        raise Refuse(f"find takes at most {MAX_FOLDERS} folders at a time")
    tests = [w for w in args[i:] if w.text not in ("(", ")", "\\(", "\\)")]
    # find A -iname '*x*' -o -iname '*y*': each alternative is its own search (T11; -o is how models look for
    # several names). Never with -delete or -exec: an "or" there is too easy to get wrong.
    alts, cur = [], []
    for w in tests:
        if w.text in ("-o", "-or"):
            alts.append(cur)
            cur = []
        else:
            cur.append(w)
    alts.append(cur)
    if len(alts) > 1 and any(w.text in ("-delete", "-exec", "-execdir", "-ok") for w in tests):
        raise Refuse("find -o can't be used with -delete: one find per kind of file")
    if len(alts) * max(1, len(paths)) > 2 * MAX_FOLDERS:
        raise Refuse("that find has too many parts: split it")
    out = []
    for alt in alts:
        kind, q = _bash_find_one(paths[0] if paths else Word("."), alt)
        out += [(kind, {**q, "path": p}) for p in (paths or [Word(".")])]
    return out


MAX_FOLDERS = 5  # folders one find / Get-ChildItem line may name


def _bash_find_one(path: Word, args: list[Word]) -> tuple[str, dict]:
    i = 0
    q: dict = {"path": path, "type": "", "recursive": True}  # like find itself: files and folders, unless -type
    delete = False

    def val() -> Word:
        nonlocal i
        i += 1
        if i >= len(args):
            raise Refuse(f"find {args[i - 1].text} needs a value")
        return args[i]

    while i < len(args):
        t = args[i].text
        if t in ("-name", "-iname"):
            w = val()
            q["name"] = w.pattern if w.pattern is not None else w.text  # find matches the glob itself, quoted or not
        elif t == "-type":
            v = val().text
            if v not in ("f", "d"):
                raise Refuse("find -type takes f or d")
            q["type"] = v
        elif t == "-maxdepth":
            q["max_depth"] = int(_num(val().text, "-maxdepth"))
        elif t == "-mindepth":
            raise Refuse("find -mindepth isn't supported")
        elif t in ("-mtime", "-atime"):
            v = val().text
            n = _num(v.lstrip("+-"), t)
            if t == "-atime":  # last opened (access time)
                q["time_of"] = "accessed"
            if v.startswith("+"):
                q["older_days"] = n + 1
            elif v.startswith("-"):
                q["newer_days"] = n
            else:
                q["older_days"], q["newer_days"] = n, n + 1
        elif t == "-size":
            v = val().text
            m = re.fullmatch(r"([+-]?)(\d+(?:\.\d+)?)([ckMGb]?)", v)
            if not m:
                raise Refuse(f"find -size {v} isn't a size (like +10M or -100k)")
            n = float(m.group(2)) * _UNIT[m.group(3).lower()]
            if m.group(1) == "+":
                q["min_size"] = int(n) + 1
            elif m.group(1) == "-":
                q["max_size"] = max(0, int(n) - 1)
            else:
                q["min_size"], q["max_size"] = int(n), int(n)
        elif t == "-newer":
            q["newer_than"] = val()
        elif t == "-delete":
            delete = True
        elif t == "-print":
            pass
        elif t in ("-exec", "-execdir", "-ok"):
            raise Refuse("find -exec isn't allowed: use find … -delete, or rm")
        else:
            raise Refuse(f"find {t} isn't supported (use -name, -iname, -type, -maxdepth, -mtime, -atime, -size, -newer, "
                         "-delete)")
        i += 1
    if delete and not q["type"]:
        q["type"] = "f"  # find … -delete trashes files only, unless -type says otherwise
    return ("find", {**q, "then": "trash" if delete else ""})


# -- PowerShell ------------------------------------------------------------------------------------
_PS_HOME = re.compile(r"\$(?:\{env:USERPROFILE\}|env:USERPROFILE\b|env:HOME\b|HOME\b|\{HOME\})", re.I)
_PS_OK_VARS = re.compile(r"\$(true|false|null)\b", re.I)
_ALIASES = {
    "get-childitem": "gci", "gci": "gci", "dir": "gci", "ls": "gci",
    "new-item": "new-item", "ni": "new-item", "mkdir": "mkdir", "md": "mkdir",
    "move-item": "move", "mv": "move", "move": "move", "mi": "move",
    "copy-item": "copy", "cp": "copy", "copy": "copy", "cpi": "copy",
    "remove-item": "remove", "rm": "remove", "del": "remove", "erase": "remove", "ri": "remove",
    "rmdir": "remove", "rd": "remove",
    "rename-item": "rename", "ren": "rename", "rni": "rename",
    "set-location": "cd", "cd": "cd", "sl": "cd", "chdir": "cd",
    "oculiz": "oculiz",
}
# cmdlet -> (parameters taking a value, switches); prefixes of these are accepted, as PowerShell does
_PARAMS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "gci": (("path", "literalpath", "filter", "depth", "include", "exclude"),
            ("recurse", "file", "directory", "force", "name", "hidden")),
    "new-item": (("path", "name", "itemtype", "type"), ("force",)),
    "mkdir": (("path", "name"), ("force",)),
    "move": (("path", "literalpath", "destination"), ("force", "passthru")),
    "copy": (("path", "literalpath", "destination"), ("recurse", "force", "container", "passthru")),
    "remove": (("path", "literalpath"), ("recurse", "force")),
    "rename": (("path", "literalpath", "newname"), ("force", "passthru")),
    "cd": (("path", "literalpath"), ()),
}
_COMMON_SWITCHES = ("confirm", "whatif", "verbose", "erroraction")


def _ps_split_pipeline(line: str) -> list[str]:
    segs, cur, q, depth = [], [], "", 0
    for c in line:
        if q:
            cur.append(c)
            if c == q:
                q = ""
            continue
        if c in "'\"":
            q = c
        elif c in "{(":
            depth += 1
        elif c in "})":
            depth -= 1
        elif c == "|" and depth == 0:
            segs.append("".join(cur).strip())
            cur = []
            continue
        cur.append(c)
    if q:
        raise Refuse("a quote isn't closed")
    segs.append("".join(cur).strip())
    if any(not s for s in segs):
        raise Refuse("|| and empty pipes aren't allowed")
    return segs


def _ps_words(seg: str, home: str, win: bool) -> list[Word]:
    posix_home = home.startswith("/")  # a Mac home (the eval runs PowerShell against one too): \ becomes /
    words: list[Word] = []
    cur, pat, started, globbed, literal = [], [], False, False, False
    i, n = 0, len(seg)

    def end():
        nonlocal cur, pat, started, globbed
        if started:
            t = "".join(cur)
            p = "".join(pat) if globbed else None
            if not win:
                t = t.replace("\\", "/")
                p = p.replace("\\", "/") if p else p
            words.append(Word(t, p))
        cur, pat, started, globbed = [], [], False, False

    def lit(s: str):
        nonlocal started
        started = True
        cur.append(s)
        pat.extend(_lit(c) for c in s)

    def glob_or_lit(c: str):
        nonlocal started, globbed
        started = True
        if c == "\\" and posix_home:
            c = "/"  # PowerShell's \ is a path separator (its escape is `), also against a Mac home (step 10c)
        if c in _GLOB_CHARS or c == "]":
            globbed = globbed or c != "]"
            cur.append(c)
            pat.append(c)
        else:
            lit(c)

    def var(j: int) -> int:
        if seg.startswith("$(", j):
            raise Refuse("$( ) isn't allowed: write the command on its own line")
        m = _PS_HOME.match(seg, j)
        if m:
            lit(home)
            return m.end()
        m = _PS_OK_VARS.match(seg, j)
        if m:
            lit(m.group(0))
            return m.end()
        m = re.match(r"\$\{?([A-Za-z_:][A-Za-z0-9_:]*)", seg[j:])
        if m:
            raise Refuse(f"variables aren't allowed (${m.group(1)}); only ~, $HOME and $env:USERPROFILE")
        lit("$")
        return j + 1

    while i < n:
        c = seg[i]
        if c in " \t":
            end()
            i += 1
        elif c == "#" and not started:
            break
        elif c == "'":
            started = True
            i += 1
            while True:
                if i >= n:
                    raise Refuse("a quote isn't closed")
                if seg[i] == "'":
                    if seg.startswith("''", i):
                        glob_or_lit("'")
                        i += 2
                        continue
                    i += 1
                    break
                glob_or_lit(seg[i])  # PowerShell's -Path expands wildcards even when quoted
                i += 1
        elif c == '"':
            started = True
            i += 1
            while True:
                if i >= n:
                    raise Refuse("a quote isn't closed")
                d = seg[i]
                if d == '"':
                    i += 1
                    break
                if d == "`":
                    raise Refuse("backticks aren't allowed")
                if d == "$":
                    i = var(i)
                    continue
                glob_or_lit(d)
                i += 1
        elif c == "`":
            raise Refuse("backticks aren't allowed")
        elif c == "$":
            i = var(i)
        elif c == ";":
            raise Refuse("; isn't allowed: one command per line")
        elif c == "&":
            raise Refuse("&& and & aren't allowed: one command per line")
        elif c in "<>":
            raise Refuse("redirects (> <) aren't allowed")
        elif c in "{}()":
            raise Refuse("( ) and { } aren't allowed here")
        elif c == "~" and not started and (i + 1 == n or seg[i + 1] in "/\\ \t"):
            lit(home)
            i += 1
        elif c == ",":
            end()  # an array of paths: a, b
            i += 1
        else:
            glob_or_lit(c)
            i += 1
    end()
    return words


def _ps_params(cmd: str, words: list[Word]) -> tuple[dict[str, Word], set[str], list[Word]]:
    takes, switches = _PARAMS[cmd]
    named: dict[str, Word] = {}
    on: set[str] = set()
    pos: list[Word] = []
    i = 0
    while i < len(words):
        w = words[i]
        t = w.text
        if t.startswith("-") and len(t) > 1 and w.pattern is None and not re.fullmatch(r"-\d+(\.\d+)?", t):
            name, _, inline = t[1:].partition(":")
            low = name.lower()
            full = [p for p in takes + switches + _COMMON_SWITCHES if p.startswith(low)]
            exact = [p for p in full if p == low]
            full = exact or full
            if len(full) != 1:
                raise Refuse(f"-{name} isn't a parameter Oculiz takes here")
            p = full[0]
            if p in takes:
                if inline:
                    named.setdefault(p, Word(inline))
                else:
                    i += 1
                    if i >= len(words):
                        raise Refuse(f"-{name} needs a value")
                    if p in named and p in ("path", "literalpath"):
                        pos.append(words[i])
                    else:
                        named[p] = words[i]
                    if p == "filter":
                        has_folder = bool(pos) or "path" in named or "literalpath" in named
                        while i + 1 < len(words) and _more_of_the_name(words[i + 1].text, has_folder):
                            i += 1  # live, 19 Dec: "-Filter *cafe budget*.xls*" unquoted: one name, not a 4th folder
                            named[p] = Word(f"{named[p].text} {words[i].text}", f"{named[p].pattern or named[p].text} {words[i].pattern or words[i].text}")
            else:
                on.add(p)
        else:
            pos.append(w)
        i += 1
    return named, on, pos


def _more_of_the_name(t: str, has_folder: bool = False) -> bool:
    """A bare word right after a -Filter value that carries on the name the AI meant (it left out the quotes around a
    name with a space). Get-ChildItem takes loose words only as its folder(s) and its filter. Once a folder came
    before -Filter, a loose word after the filter has no place at all (PowerShell itself refuses the line), so it is
    the rest of the name, wildcard or not (live, 19 Dec: "-Filter *EV deck test*" searched a folder named "deck").
    With no folder yet, PowerShell would take it as the folder: only a word with a wildcard is clearly the name's. A
    path (a slash, ~ or .) or a parameter is never taken."""
    if not t or t.startswith(("-", "~", ".")) or any(c in t for c in "/\\:"):
        return False
    return has_folder or any(c in t for c in "*?")


def _literal_word(w: Word) -> Word:
    return Word(w.text, None)


def _ps_paths(named: dict, pos: list[Word]) -> list[Word]:
    out = []
    if "literalpath" in named:
        out.append(_literal_word(named["literalpath"]))
    if "path" in named:
        out.append(named["path"])
    return out + pos


def _ps_gci_one(p: Word, named: dict, on: set) -> list[tuple[str, dict]]:
    typ = "d" if "directory" in on else "f" if "file" in on else ""
    filt = named.get("filter")
    recurse = "recurse" in on or "depth" in named
    if p.pattern is not None:  # Get-ChildItem *.pdf: the pattern is the filter, in its folder
        filt = Word(os.path.basename(p.text), os.path.basename(p.pattern))
        p = Word(os.path.dirname(p.text) or ".")
    if not recurse and filt is None and not typ:
        return [("list", {"path": p, "sort": "", "reverse": False, "hidden": "force" in on})]
    q: dict = {"path": p, "type": typ or "f", "recursive": recurse, "then": ""}
    if not typ:
        q["type"] = ""
    if filt is not None:
        q["name"] = filt.pattern if filt.pattern is not None else "".join(_lit(c) for c in filt.text)
    if "depth" in named:
        q["max_depth"] = int(_num(named["depth"].text, "-Depth")) + 1
    return [("find", q)]


def _ps_line(line: str, home: str, win: bool) -> list[tuple[str, dict]]:
    m = re.fullmatch(r"\(\s*(.+?)\s*\|\s*Measure-Object\s+(?:-Property\s+)?Length\s+-Sum\s*\)\s*\.\s*Sum", line, re.I) \
        or re.fullmatch(r"(.+?)\s*\|\s*Measure-Object\s+(?:-Property\s+)?Length\s+-Sum(?:\s*\|\s*Select-Object\s+"
                        r"(?:-ExpandProperty\s+)?Sum)?", line, re.I)
    if m:
        base = _ps_cmd(_ps_split_pipeline(m.group(1))[0], home, win)
        if not base or any(b[0] not in ("list", "find") for b in base):
            raise Refuse("Measure-Object goes after Get-ChildItem only")
        return [("size", {"path": b[1]["path"]}) for b in base]
    segs = _ps_split_pipeline(line)
    first = _ps_cmd(segs[0], home, win)
    if len(segs) == 1:
        return first
    if not first or any(f[0] not in ("list", "find") for f in first):
        raise Refuse("pipes aren't allowed, except Get-ChildItem | Where-Object / Sort-Object / Select-Object / Remove-Item")
    return [op for kind, q in first for op in _ps_stages(kind, q, segs[1:], home, win)]


def _ps_stages(kind: str, q: dict, stages: list[str], home: str, win: bool) -> list[tuple[str, dict]]:
    """The stages after Get-ChildItem's pipe, applied to one folder's search."""
    q = {**q, "type": q.get("type", "f"), "recursive": q.get("recursive", False), "then": ""}
    if kind == "list":
        q.setdefault("name", None)
    for seg in stages:
        if _OPEN_STAGE.fullmatch(seg.strip()):
            # Get-ChildItem … | Sort-Object … | Select-Object -First 1 | Invoke-Item: a find; the engine opens what it
            # found by code (one open a request, the picker when several), never this stage itself (T11).
            q["then_open"] = True
            continue
        simple = _WHERE_SIMPLE.fullmatch(seg.strip())
        if simple and "{" not in seg:  # Where-Object Length -gt 1GB: the same as { $_.Length -gt 1GB }
            seg = "Where-Object { $_.%s %s %s }" % (simple.group(1), simple.group(2), simple.group(3).strip())
        low = seg.lower()
        w = re.fullmatch(r"(?:where-object|where|\?)\s*(?:-filterscript\s*)?\{(.*)\}", seg.strip(), re.I | re.S)
        if w:
            _ps_where(w.group(1), q)
            continue
        s = re.fullmatch(r"sort-object\s+(?:-property\s+)?(length|lastwritetime|name)(\s+-desc(?:ending)?)?", seg.strip(), re.I)
        if s:
            prop = s.group(1).lower()
            if prop == "name":
                q["sort"], q["reverse"] = "", bool(s.group(2))
            else:
                q["sort"] = "size" if prop == "length" else "modified"
                q["reverse"] = not s.group(2)  # list/search sort biggest/newest first; ascending flips it
            continue
        s = re.fullmatch(r"select-object\s+-first\s+(\d+)", seg.strip(), re.I)
        if s:
            q["limit"] = int(s.group(1))
            continue
        if re.match(r"(remove-item|rm|del|ri|erase)\b", low):
            rest = _ps_words(seg, home, win)[1:]
            named, on, pos = _ps_params("remove", rest)
            if pos or named:
                raise Refuse("after a pipe, Remove-Item takes no path")
            q["then"] = "trash"
            continue
        raise Refuse("that pipe isn't allowed: only Where-Object, Sort-Object, Select-Object -First or Remove-Item "
                     "after Get-ChildItem")
    return [("find", q)]


_CLAUSE_AGE = re.compile(r"\$_\.Last(Write|Access)Time\s+-(gt|lt|ge|le)\s+\(\s*Get-Date\s*\)\.Add(Days|Months|Years)"
                         r"\(\s*(-?\d+(?:\.\d+)?)\s*\)", re.I)
_AGE_UNIT = {"days": 1, "months": 30, "years": 365}
_OPEN_STAGE = re.compile(r"(?:invoke-item|ii|start-process|start)(?:\s+\$_(?:\.FullName)?)?|"
                         r"(?:foreach-object|foreach|%)\s*\{\s*(?:invoke-item|ii|start-process|start)\s+"
                         r"\$_(?:\.FullName)?\s*\}", re.I)
_WHERE_SIMPLE = re.compile(r"(?:where-object|where|\?)\s+(?:-property\s+)?(Length|LastWriteTime|LastAccessTime)\s+"
                           r"(-(?:gt|lt|ge|le))\s+(?:-value\s+)?(.+)", re.I | re.S)
_CLAUSE_LEN = re.compile(r"\$_\.Length\s+-(gt|lt|ge|le)\s+(\d+(?:\.\d+)?)\s*(KB|MB|GB|TB)?", re.I)


def _ps_where(body: str, q: dict) -> None:
    clauses = [c.strip() for c in re.split(r"\s-and\s", body.strip(), flags=re.I)]
    if not 1 <= len(clauses) <= 2:
        raise Refuse("Where-Object takes one or two clauses joined by -and")
    for c in clauses:
        m = _CLAUSE_AGE.fullmatch(c)
        if m:
            days = abs(float(m.group(4))) * _AGE_UNIT[m.group(3).lower()]
            if m.group(1).lower() == "access":  # last opened (phase 8: "what haven't I opened in a year")
                q["time_of"] = "accessed"
            if m.group(2).lower() in ("gt", "ge"):
                q["newer_days"] = days
            else:
                q["older_days"] = days
            continue
        m = _CLAUSE_LEN.fullmatch(c)
        if m:
            n = float(m.group(2)) * _PS_UNIT[(m.group(3) or "").lower()]
            if m.group(1).lower() in ("gt", "ge"):
                q["min_size"] = int(n) + (1 if m.group(1).lower() == "gt" else 0)
            else:
                q["max_size"] = int(n) - (1 if m.group(1).lower() == "lt" else 0)
            continue
        raise Refuse("Where-Object takes only $_.LastWriteTime (or LastAccessTime) -gt/-lt (Get-Date).AddDays(-N) "
                     "or $_.Length -gt/-lt N[KB|MB|GB]")


def _ps_cmd(seg: str, home: str, win: bool) -> list[tuple[str, dict]]:
    words = _ps_words(seg, home, win)
    if not words:
        return []
    name = words[0].text.lower()
    cmd = _ALIASES.get(name)
    if cmd is None:
        raise Refuse(f"{words[0].text} isn't one of the commands Oculiz runs (Get-ChildItem, New-Item, Move-Item, "
                     f"Copy-Item, Rename-Item, Remove-Item, Set-Location)")
    if cmd == "oculiz":
        return _setting(words)
    named, on, pos = _ps_params(cmd, words[1:])
    if cmd == "cd":
        p = _ps_paths(named, pos)
        return [("cd", {"path": p[0] if p else Word(home)})]
    if cmd == "gci":
        paths = _ps_paths(named, pos) or [Word(".")]
        if len(paths) > MAX_FOLDERS:
            raise Refuse(f"Get-ChildItem takes at most {MAX_FOLDERS} folders at a time")
        if "include" in named or "exclude" in named:
            raise Refuse("use -Filter instead of -Include / -Exclude")
        return [op for p in paths for op in _ps_gci_one(p, named, on)]
    if cmd in ("new-item", "mkdir"):
        if cmd == "new-item":
            t = (named.get("itemtype") or named.get("type") or Word("")).text.lower()
            if t not in ("directory", "dir", "folder"):
                raise Refuse("New-Item makes folders only (-ItemType Directory)")
        paths = _ps_paths(named, pos)
        if "name" in named:
            base = paths[0].text if paths else "."
            return [("make_folder", {"path": Word(os.path.join(base, named["name"].text))})]
        if not paths:
            raise Refuse("New-Item needs a folder path")
        return [("make_folder", {"path": _literal_word(p)}) for p in paths]
    if cmd in ("move", "copy"):
        paths = _ps_paths(named, pos)
        if "destination" in named:
            srcs, dst = paths, named["destination"]
        else:
            srcs, dst = paths[:-1], (paths[-1] if paths else None)
        if not srcs or dst is None:
            raise Refuse(f"{'Move' if cmd == 'move' else 'Copy'}-Item needs -Path and -Destination")
        return [(cmd, {"srcs": srcs, "dst": _literal_word(dst)})]
    if cmd == "rename":
        paths = _ps_paths(named, pos)
        if "newname" in named:
            src, new = (paths[0] if paths else None), named["newname"]
        else:
            src, new = (paths[0] if paths else None), (paths[1] if len(paths) > 1 else None)
        if src is None or new is None:
            raise Refuse("Rename-Item needs -Path and -NewName")
        if any(c in new.text for c in "/\\"):
            raise Refuse("-NewName is a name, not a path")
        return [("rename", {"src": src, "new_name": new.text})]
    if cmd == "remove":
        paths = _ps_paths(named, pos)
        if not paths:
            raise Refuse("Remove-Item needs a path")
        return [("trash", {"paths": paths})]
    raise Refuse(f"{words[0].text} isn't supported")
