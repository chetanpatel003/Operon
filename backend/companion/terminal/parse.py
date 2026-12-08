"""A model reply (or a rules answer) → a Round of typed commands.

The reply holds command lines (in ```bash or ```powershell fences, or bare
lines that start with a command Oculiz knows), oculiz pseudo-commands and
ask("…", ["…", …]), note("…") and done. Everything else is prose: it is
never run, and shown only where a note would be.

The never-run guarantee: this module turns text into data and nothing else.
It imports no process or shell module, and it never evaluates text (ask() and
note() arguments are read by ast.literal_eval, which accepts literals only).
Never-run shapes are checked on the raw line before any tokenising, so a line
that won't tokenise is still refused as tier 4 when it is one.
"""

from __future__ import annotations

import ast
import re

from .. import files_translate as T, script_policy
from . import tiers
from .command import CANT_YET, CHANGE, NEVER, NOT_DEV, NOT_INSIDE, READ, Ask, Command, Filter, Round
from .pack import verb as verb_of
from .split import split_bash, split_ps
from .tiers import BASH, POWERSHELL, Ctx, Never, Unsupported

MAX_CHOICES = 5
ITEM = "__OCULIZ_ITEM__"

# 7.2 op kinds → verbs
_OP_VERB = {"cd": "cd", "list": "list", "find": "find", "size": "size", "make_folder": "make_folder", "move": "move",
            "copy": "copy", "rename": "rename", "trash": "trash", "setting": "setting",
            "empty_trash": "empty_oculiz_trash"}

# Bare (unfenced) lines are commands when their first word is one of these, as written (case kept: prose
# starts with a capital) and the line doesn't end like a sentence.
_BARE_SKIP = {"at", ".", "more", "less", "type", "format", "net", "route", "security", "file", "top", "start", "echo",
              "printf", "find", "head", "tail", "cat", "code", "make", "go", "open"}


def _bare_words() -> set[str]:
    return (set(tiers.BASH_TABLE) | tiers.BASH_72 | set(tiers.NEVER_CMDS) | {"oculiz"}) - _BARE_SKIP


_BARE_OPEN = re.compile(r"^open\s+(https?://\S+|['\"~/].*)$")  # bare "open <url or path>" is common enough to take
_ASK = re.compile(r"^\s*ask\s*\((.*)\)\s*;?\s*$", re.S)
_NOTE = re.compile(r"^\s*note\s*\((.*)\)\s*;?\s*$", re.S)
_DONE = re.compile(r"^\s*done(\s*\(\s*\))?\s*;?\s*$")


def parse(reply: str, *, home: str, dialect: str = BASH, win: bool | None = None, log: bool = True) -> Round:
    """Never raises: a line that can't run is a refused Command."""
    import os

    win = (os.sep == "\\") if win is None else win
    rnd = Round(dialect=dialect)
    try:
        lines, prose, rnd.dialect = _lines(reply or "", dialect)
        rnd.prose = prose
        ctx = tiers.ctx_for(rnd.dialect, home, win)
        raw = []
        for no, text in _join_loops(lines, rnd.dialect):
            if text.startswith(_SCRIPT_MARK):
                code = _scripts(reply or "")[int(text[len(_SCRIPT_MARK):])]
                raw.append(code)
                rnd.commands.append(_script(code, no, rnd.dialect))
                continue
            s = text.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith(("$ ", "PS> ", "> ", "% ")):
                s = s.split(" ", 1)[1].strip()
            if _meta(s, rnd):
                continue
            raw.append(s)
            for c in _line(s, ctx):
                if c.verb == "note":  # echo with nowhere to go: a note, shown only as notes are
                    if c.args.get("text", "").strip():
                        rnd.notes.append(c.args["text"].strip()[:500])
                    continue
                c.line, c.dialect, c.text = no, rnd.dialect, s[:300]
                _tier(c)
                rnd.commands.append(finish(c, ctx))
        rnd.raw = "\n".join(raw)
    except Exception as e:  # noqa: BLE001  (a parser bug must never turn into a run)
        rnd.commands.append(Command("", status="unsupported", reason=CANT_YET, detail=f"parse error: {type(e).__name__}",
                                    tier=NEVER, shape="?"))
    if log:
        from . import unsupported

        unsupported.record(rnd)
    return rnd


# -- python blocks: one script each, run (if at all) in its own fenced process -------------------------------------
_PYTHON = ("python", "py", "python3")
_SCRIPT_MARK = "\x00script:"


def _scripts(reply: str) -> list[str]:
    return [m.group(2).strip("\n") for m in T._FENCE.finditer(reply.replace("\x00", "")) if m.group(1).lower() in _PYTHON]


def _script(code: str, line: int, dialect: str) -> Command:
    from .packs import p11_scripts

    first = code.strip().splitlines()[0][:80] if code.strip() else ""
    c = Command("script", {"code": code}, dialect=dialect, line=line, text=f"python script: {first}")
    if not p11_scripts.allowed():
        # F112: model-written Python is off until a sandbox design is approved; the turn ends with code's line.
        c.status, c.reason, c.detail, c.kind = "unsupported", p11_scripts.LINE, "scripts are off", "scripts"
        c.shape = "script"
        _tier(c)
        return c
    problem = script_policy.check(code)
    if problem:
        c.status, c.reason, c.detail, c.kind = "unsupported", CANT_YET, f"the script: {problem}", "unknown"
        c.shape = "script"
    _tier(c)
    return c


# -- the reply → lines --------------------------------------------------------------------------------------------
def _lines(reply: str, default: str) -> tuple[list[tuple[int, str]], str, str]:
    reply = reply.replace("\x00", "")
    fences = list(T._FENCE.finditer(reply))
    dialect = next((T._TAGS[m.group(1).lower()] for m in fences if m.group(1).lower() in T._TAGS), default)
    out: list[tuple[int, str]] = []
    prose: list[str] = []
    pos = 0
    n = 0
    for m in fences:
        _bare(reply[pos:m.start()], out, prose)
        if m.group(1).lower() in _PYTHON:
            out.append((len(out) + 1, f"{_SCRIPT_MARK}{n}"))
            n += 1
        else:
            for line in m.group(2).splitlines():
                out.append((len(out) + 1, line.replace("\x00", "")))
        pos = m.end()
    _bare(reply[pos:], out, prose)
    return [(i + 1, t) for i, (_, t) in enumerate(out)], "\n".join(p for p in prose if p.strip()).strip(), dialect


def _bare(text: str, out: list, prose: list) -> None:
    known = _bare_words()
    for line in text.splitlines():
        s = line.strip()
        inner = s[1:-1].strip() if len(s) > 2 and s.startswith("`") and s.endswith("`") and s.count("`") == 2 else None
        cand = inner if inner is not None else s
        first = cand.split(None, 1)[0] if cand.split() else ""
        is_cmd = bool(_ASK.match(cand) or _NOTE.match(cand) or _DONE.match(cand)) or (
            inner is not None and bool(first)) or (
            (first in known or re.fullmatch(r"[A-Z][a-z]+-[A-Z][A-Za-z]+", first) is not None
             or bool(_BARE_OPEN.match(cand))) and not re.search(r"[.!?:,]$", cand))
        if is_cmd:
            out.append((0, cand))
        else:
            prose.append(line)


def _join_loops(lines: list[tuple[int, str]], dialect: str) -> list[tuple[int, str]]:
    """A bash for-loop written over several lines becomes one line ("for …; do …; done")."""
    if dialect != BASH:
        return lines
    out, buf, start = [], [], 0
    for no, t in lines:
        s = t.strip()
        if buf:
            buf.append(s)
            if re.match(r"^done\b", s) or re.search(r";\s*done\s*$", s):
                out.append((start, _loop_text(buf)))
                buf = []
            continue
        if re.match(r"^for\s+\w+\s+in\s", s) and not re.search(r"\bdone\s*$", s):
            buf, start = [s], no
            continue
        out.append((no, t))
    if buf:
        out.append((start, _loop_text(buf)))
    return out


def _loop_text(parts: list[str]) -> str:
    s = "; ".join(p.rstrip(";") for p in parts if p)
    return re.sub(r";\s*do\s*;", "; do", s)


def _meta(s: str, rnd: Round) -> bool:
    m = _ASK.match(s)
    if m:
        a = _literal_args(m.group(1))
        if a and isinstance(a[0], str) and a[0].strip() and rnd.ask is None:
            choices = a[1] if len(a) > 1 and isinstance(a[1], (list, tuple)) else []
            choices = [str(c)[:80] for c in choices if isinstance(c, (str, int, float)) and str(c).strip()]
            rnd.ask = Ask(a[0].strip()[:300], choices[:MAX_CHOICES])
        return True
    m = _NOTE.match(s)
    if m:
        a = _literal_args(m.group(1))
        if a and isinstance(a[0], str) and a[0].strip():
            rnd.notes.append(a[0].strip()[:500])
        return True
    if _DONE.match(s):
        rnd.done = True
        return True
    return False


def _literal_args(inner: str) -> tuple | None:
    try:
        v = ast.literal_eval("(" + inner + ",)") if inner.strip() else ()
    except (ValueError, SyntaxError, MemoryError, RecursionError, TypeError):
        return None
    return v if isinstance(v, tuple) else None


_PS_REPLACE = re.compile(
    r"""^\(\s*(?:get-content|gc|cat|type)\s+(?:-path\s+)?(?P<src>'[^']+'|"[^"]+"|\S+)\s*\)\s*-c?replace\s+"""
    r"""(?P<q1>["'])(?P<old>.*?)(?P=q1)\s*,\s*(?P<q2>["'])(?P<new>.*?)(?P=q2)\s*\|\s*"""
    r"""(?:set-content|sc)\s+(?:-path\s+)?(?P<dst>'[^']+'|"[^"]+"|\S+)\s*$""", re.I)


def _ps_replace(s: str, ctx: Ctx) -> Command | None:
    """(Get-Content F) -replace "a","b" | Set-Content F: oculiz text replace F a b (plain words only)."""
    if ctx.dialect != POWERSHELL:
        return None
    m = _PS_REPLACE.match(s.strip())
    if not m:
        return None
    src, dst = (_words(m.group(k), ctx) for k in ("src", "dst"))
    if len(src) != 1 or len(dst) != 1 or src[0].text != dst[0].text:
        raise Unsupported("-replace reads and writes the same file")
    if re.search(r"[\\^$.|?*+()\[\]{}]", m.group("old")) or "$" in m.group("new"):
        raise Unsupported("-replace with plain words only (no patterns)")
    return Command("text_replace", {"path": src[0], "old": m.group("old"), "new": m.group("new"), "all": True})


# -- one line → commands -------------------------------------------------------------------------------------------
def _line(s: str, ctx: Ctx) -> list[Command]:
    try:
        _never_shape(s, ctx)
        s = tiers.expand_env(s, ctx)
        loop = _loop(s, ctx)
        if loop is not None:
            return [loop]
        rep = _ps_replace(s, ctx)
        if rep is not None:
            return [rep]
        sp = split_bash(s) if ctx.dialect == BASH else split_ps(s)
        if sp.subst:
            raise Unsupported("commands inside commands ($( ) or backticks) aren't something Oculiz runs")
        if sp.background:
            raise Unsupported("& (run in the background) isn't something Oculiz runs")
        if "||" in sp.ops:
            raise Unsupported("|| isn't something Oculiz runs: one command at a time")
        out, group = [], [sp.segments[0]]
        groups = []
        for op, seg in zip(sp.ops, sp.segments[1:]):
            if op == "|":
                group.append(seg)
            else:
                groups.append(group)
                group = [seg]
        groups.append(group)
        for i, g in enumerate(groups):
            last = i == len(groups) - 1
            redirect = (sp.redirect, sp.redirect_to) if last and sp.redirect else ("", "")
            got = _pipeline([x for x in g if x], redirect, ctx)
            out.extend(got if isinstance(got, list) else [got])
        return [c for c in out if c is not None]
    except Never as e:
        return [_refused(s, "never", str(e), ctx)]
    except tiers.BadValue as e:  # F95: the turn ends with this code line (engine), no rewrite
        return [Command("", status="unsupported", reason=str(e), detail=str(e), tier=NEVER, shape=shape(s, ctx),
                        kind="value")]
    except Unsupported as e:
        return [_refused(s, "unsupported", str(e), ctx)]
    except T.Refuse as e:
        return [_refused(s, "unsupported", str(e), ctx)]


def _refused(s: str, status: str, detail: str, ctx: Ctx) -> Command:
    if status == "never":
        return Command("", status="never", reason=detail, detail=detail, tier=NEVER, shape=shape(s, ctx), kind="never")
    if detail in (NOT_DEV, NOT_INSIDE):
        kind = "dev" if detail == NOT_DEV else "office"
        return Command("", status="unsupported", reason=detail, detail=detail, tier=NEVER, shape=shape(s, ctx),
                       kind=kind)
    return Command("", status="unsupported", reason=CANT_YET, detail=detail, tier=NEVER, shape=shape(s, ctx),
                   kind="unknown")


def shape(s: str, ctx: Ctx) -> str:
    """The command words and flags of a line, no arguments: what the unsupported log keeps."""
    sp = split_bash(s) if ctx.dialect == BASH else split_ps(s)
    out = []
    for seg, op in zip(sp.segments, sp.ops + [""]):
        toks = seg.split()
        if not toks:
            continue
        name = tiers.cmd_name(toks[0].strip("'\"`"))
        if not re.fullmatch(r"[a-z0-9_.+-]{1,40}", name):
            name = "?"
        flags = [t.split("=", 1)[0].split(":", 1)[0] for t in toks[1:]
                 if re.fullmatch(r"--?[A-Za-z][A-Za-z0-9-]{0,30}(=.*|:.*)?", t)]
        sub = [toks[1].lower()] if len(toks) > 1 and name in ("brew", "winget", "oculiz", "git", "npm", "pip", "defaults",
                                                                "pmset") and re.fullmatch(r"[a-z-]{1,20}",
                                                                                          toks[1].lower()) else []
        out.append(" ".join([name] + sub + flags))
        if op:
            out.append(op)
    if sp.redirect:
        out.append(sp.redirect)
    return " ".join(out)[:200]


def _first(seg: str) -> str:
    m = re.match(r"[\s(]*['\"]?([^\s'\"|;&<>(){}]+)", seg)
    return tiers.cmd_name(m.group(1)) if m else ""


_DL_PIPE = re.compile(r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b", re.I)


def _never_shape(s: str, ctx: Ctx) -> None:
    """Tier 4 shapes, checked on the raw line: elevation, running text or downloads as code, never-commands
    anywhere in a chain or pipe, encoded PowerShell."""
    sp = split_bash(s) if ctx.dialect == BASH else split_ps(s)
    firsts = [_first(x) for x in sp.segments]
    low = s.lower()
    if _DL_PIPE.search(sp.subst_text) and re.search(r"\b(sh|bash|zsh|source|eval|iex|invoke-expression|python3?)\b",
                                                    low):
        raise Never("Oculiz never runs downloaded code.")
    for i, f in enumerate(firsts):
        if f in tiers.DOWNLOADERS and i + 1 < len(firsts) and sp.ops[i] == "|" and firsts[i + 1] in tiers.SHELLS:
            raise Never("Oculiz never runs downloaded code.")
        if f in tiers.SHELLS and i > 0 and sp.ops[i - 1] == "|":
            raise Never("Oculiz never runs text as a command.")
    inner = [tiers.cmd_name(m.group(1)) for m in re.finditer(r"[{(;]\s*([A-Za-z][\w.-]*)", s)] \
        if ctx.dialect == POWERSHELL else []
    for f in firsts + inner:
        for name in (f, f.split(".")[0]):
            if name in tiers.NEVER_CMDS:
                raise Never(tiers.NEVER_CMDS[name])
    if any(f in tiers.DOWNLOADERS for f in firsts) and re.search(
            r"(^|\s)(-(body|infile|form)\b|-method\s+['\"]?(post|put|patch|delete)\b|-T\b|-F\b|--data|--upload-file"
            r"|--form|-d\s|--json)", s, re.I if ctx.dialect == POWERSHELL else 0):
        raise Never("Oculiz never sends files or data to a website.")
    if re.search(r"(^|\s)-(e|ec|enc|encodedcommand)\s", low) and any(f in ("powershell", "pwsh") for f in firsts):
        raise Never("Oculiz never runs text as a command.")
    if re.search(r"\[(system\.)?(diagnostics\.process|io\.file|reflection\.assembly|scriptblock|convert)\]", low) or \
            re.search(r"\[scriptblock\]::create|\.invoke\(|frombase64string", low):
        raise Never("Oculiz never runs text as a command.")
    if re.search(r"(^|[;&|]\s*)\w+=\S*\s+\w", s) and ctx.dialect == BASH:
        raise Unsupported("variables aren't something Oculiz sets")
    if "<(" in s and ctx.dialect == BASH and _DL_PIPE.search(s):
        raise Never("Oculiz never runs downloaded code.")


def _words(seg: str, ctx: Ctx) -> list[T.Word]:
    return tiers.words(seg, ctx)


def _pipeline(segs: list[str], redirect: tuple[str, str], ctx: Ctx) -> Command | None:
    if not segs:
        return None
    first = segs[0]
    name = _first(first)
    if ctx.dialect == POWERSHELL and name in ("get-childitem", "gci", "dir", "ls") and \
            any(_first(s) in ("select-string", "sls") for s in segs[1:]):
        return _ps_select_string(segs, redirect, ctx)
    if ctx.dialect == POWERSHELL and name in tiers.PS_72:
        try:  # the 7.2 PowerShell translator takes its own pipes (Get-ChildItem | Where-Object | Remove-Item …)
            ops = T._ps_line(" | ".join(segs), ctx.home, ctx.win)
            if not redirect[0] and len(ops) == 1:
                return _from_op(ops[0])
            if not redirect[0] and len(ops) > 1:
                if _same_kind(ops) and (len(segs) == 1 or {k for k, _ in ops} <= _READ_OPS):
                    return [_from_op(o) for o in ops]  # New-Item -Path Q1, Q2; Get-ChildItem A, B | Where-Object …
                raise Unsupported("one command a line")
        except T.Refuse:
            pass
    cmd = _single(first, ctx)
    rest = segs[1:]
    if isinstance(cmd, list):
        quiet = redirect[0] and redirect[1] in ("/dev/null", "$null", "nul", "NUL")
        if (redirect[0] and not quiet) or (rest and not all(c.verb in tiers.READS for c in cmd)):
            raise Unsupported("one command a line")
        for seg in rest:  # find A B -iname x | head -20: the stages apply to each folder's read (T11)
            for c in cmd:
                c.filters.append(tiers.bash_filter(seg, ctx) if ctx.dialect == BASH else tiers.ps_filter(seg, ctx))
        return cmd
    # text into a file: echo "x" > f, echo x | tee f, Write-Output "x" | Out-File f, "x" | Set-Content f
    if cmd.verb == "say":
        if rest:
            if len(rest) != 1:
                raise Unsupported("one pipe after echo")
            target = _single(rest[0], ctx)
            if target.verb == "tee":
                return _write(target.args["path"], cmd.args["text"], target.args.get("append"))
            if target.verb in ("text_create", "text_append"):
                return target
            raise Unsupported("echo pipes only into a file")
        if redirect[0]:
            return _write(T.Word(_redirect_path(redirect[1], ctx)), cmd.args["text"], redirect[0] == ">>")
        return Command("note", {"text": cmd.args["text"]})
    if redirect[0]:
        if redirect[1] in ("/dev/null", "$null", "nul", "NUL"):
            pass
        else:
            raise Unsupported("saving a command's output into a file isn't something Oculiz does yet")
    if cmd.verb == "tee":
        raise Unsupported("tee needs text piped into it")
    for seg in rest:
        if cmd.verb not in tiers.READS:
            raise Unsupported("pipes go after a command that reads (ls, find, ps …)")
        if _first(seg) in ("tee", "set-content", "out-file", "add-content"):
            raise Unsupported("saving a command's output into a file isn't something Oculiz does yet")
        if ctx.dialect == POWERSHELL and _first(seg) in ("select-string", "sls"):
            m = re.match(r"\s*\S+\s+(?:-pattern\s+)?(['\"]?)(.+?)\1\s*$", seg, re.I)
            if not m:
                raise Unsupported("Select-String needs a pattern")
            cmd.filters.append(Filter("grep", {"needle": m.group(2), "invert": False, "ignore_case": True}))
            continue
        if ctx.dialect == POWERSHELL and _first(seg) in ("remove-item", "rm", "del", "ri", "erase", "move-item",
                                                          "copy-item", "foreach-object", "%", "foreach"):
            raise Unsupported("that pipe isn't something Oculiz runs")
        cmd.filters.append(tiers.bash_filter(seg, ctx) if ctx.dialect == BASH else tiers.ps_filter(seg, ctx))
    return cmd


_SS_RESULT = re.compile(r"(?:select-object|select)\s+(?:-expandproperty\s+|-property\s+)?(?:path|filename)"
                        r"(?:\s+-unique)?|(?:select-object|select)\s+-unique|sort-object(?:\s+-unique)?", re.I)


def _ps_select_string(segs: list[str], redirect: tuple[str, str], ctx: Ctx) -> Command:
    """Step 12: `Get-ChildItem A, B -Recurse -File | Select-String -Pattern X [| Select-Object -ExpandProperty Path
    -Unique]` searches the files' text, as `grep -rl X A B` does: the same search_text command (read-only, approved
    folders, the same caps). Only the result-shaping stages may follow; anything between them isn't run."""
    if redirect[0] and redirect[1] not in ("/dev/null", "$null", "nul", "NUL"):
        raise Unsupported("saving a command's output into a file isn't something Oculiz does yet")
    if _first(segs[1]) not in ("select-string", "sls"):
        raise Unsupported("Select-String goes straight after Get-ChildItem")
    try:
        ops = T._ps_line(segs[0], ctx.home, ctx.win)
    except T.Refuse as e:
        raise Unsupported(str(e)) from None
    folders = [q["path"] for k, q in ops if k in ("list", "find") and q.get("path") is not None]
    if not folders or len(folders) != len(ops):
        raise Unsupported("Select-String goes after Get-ChildItem of folders")
    ss = tiers.p_select_string(_words(segs[1], ctx), ctx)
    if ss.args.get("paths"):
        raise Unsupported("Select-String takes its files from Get-ChildItem, or a -Path, not both")
    for seg in segs[2:]:
        if not _SS_RESULT.fullmatch(seg.strip()):
            raise Unsupported("after Select-String, only Select-Object -ExpandProperty Path (and -Unique)")
    recursive = bool(re.search(r"(^|\s)-recurse\b", segs[0], re.I)) or any(q.get("recursive") for _, q in ops)
    return Command("search_text", {"needle": ss.args["needle"], "paths": folders, "ignore_case": ss.args["ignore_case"],
                                   "recursive": recursive, "names_only": True})


def _redirect_path(t: str, ctx: Ctx) -> str:
    ws = _words(t, ctx)
    if len(ws) != 1:
        raise Unsupported("a redirect needs one file name")
    return ws[0].text


def _write(path: T.Word, text: str, append: bool | None) -> Command:
    if append:
        return Command("text_append", {"path": path, "text": text})
    return Command("text_create", {"path": path, "text": text, "overwrite": True})


def _single(seg: str, ctx: Ctx) -> Command | list[Command]:
    name = _first(seg)
    if not name:
        raise Unsupported("an empty command")
    if ctx.dialect == BASH:
        if name in tiers.BASH_72:
            ops = T._bash_line(seg, ctx.home, ctx.win)
            if len(ops) > 1 and _same_kind(ops):
                return [_from_op(o) for o in ops]  # mkdir Q1 Q2 Q3: one folder each
            if len(ops) != 1:
                raise Unsupported("one folder at a time")
            return _from_op(ops[0])
        fn = tiers.BASH_TABLE.get(name)
    else:
        if name in tiers.PS_72:
            if name in ("new-item", "ni"):
                ws = _words(seg, ctx)
                c = tiers.p_new_item(ws, ctx)
                if c is not None:
                    return c
            ops = T._ps_line(seg, ctx.home, ctx.win)
            if len(ops) > 1 and _same_kind(ops):
                return [_from_op(o) for o in ops]
            if len(ops) != 1:
                raise Unsupported("one folder at a time")
            return _from_op(ops[0])
        if name in ("curl", "curl.exe") and not re.search(r"-(uri|outfile)\b", seg, re.I):
            fn = tiers.b_curl
        else:
            fn = tiers.PS_TABLE.get(name)
    if fn is None:
        if re.search(r"[\\/]", seg.split()[0]) or tiers.ext_of(seg.split()[0].strip("'\"")) in (".sh", ".ps1", ".py",
                                                                                                ".command", ".bat"):
            raise Unsupported(NOT_DEV)
        raise Unsupported(f"{name} isn't a command Oculiz knows")
    ws = _words(seg, ctx)
    return fn(ws, ctx)


_MULTI_OK = frozenset({"make_folder", "move", "copy", "trash", "list", "find", "size"})  # reads: one per folder


_READ_OPS = frozenset({"list", "find", "size"})


def _same_kind(ops) -> bool:
    """Several of one simple change from one line (mkdir a b c; rm a b): one command each, each counted. Reads too
    (find A B -iname x; du -sh A B): one per folder."""
    kinds = {k for k, _ in ops}
    return len(kinds) == 1 and kinds <= _MULTI_OK and len(ops) <= 50


def _from_op(op: tuple[str, dict]) -> Command:
    kind, args = op
    v = _OP_VERB.get(kind)
    if v is None:
        raise Unsupported(f"{kind} isn't supported")
    return Command(v, dict(args))


# -- loops: the two forms only --------------------------------------------------------------------------------------
_BASH_LOOP = re.compile(r"^for\s+([A-Za-z_]\w*)\s+in\s+(.+?)\s*;\s*do\s+(.+?)\s*;?\s*done\s*;?$", re.S)
_PS_LOOP = re.compile(r"^(.+?)\|\s*(?:foreach-object|foreach|%)\s*(?:-process\s*)?\{\s*(.+?)\s*\}\s*$", re.I | re.S)
_LOOP_BODY = "a loop's body is one mv, cp, rm or rename (Move-Item, Copy-Item, Remove-Item, Rename-Item)"


def _loop(s: str, ctx: Ctx) -> Command | None:
    if ctx.dialect == BASH:
        if not re.match(r"^for\s", s):
            if re.match(r"^(while|until|select)\s", s):
                raise Unsupported("Oculiz takes one loop form: for f in PATTERN; do mv \"$f\" FOLDER; done")
            return None
        m = _BASH_LOOP.match(s)
        if not m:
            raise Unsupported("Oculiz takes one loop form: for f in PATTERN; do mv \"$f\" FOLDER; done")
        var, items, body = m.groups()
        if re.search(r"\b(for|while|do|done)\b|;|\||&", body):
            raise Unsupported(_LOOP_BODY + ", no nested loops")
        globs = tiers.words(items, ctx)
        if not globs:
            raise Unsupported("the loop has nothing to go over")
        body = re.sub(r'"\$\{?' + var + r'\}?"|\$\{?' + var + r'\}?\b', ITEM, body)
        ws = tiers.words(body, ctx)
        name = tiers.cmd_name(ws[0].text) if ws else ""
        args = [w for w in ws[1:] if not (w.text.startswith("-") and w.pattern is None)]
        return _loop_cmd(name, args, {"srcs": globs}, ctx)
    m = _PS_LOOP.match(s)
    if not m:
        if re.match(r"^\s*(foreach|for|while|do)\s*\(", s, re.I):
            raise Unsupported("Oculiz takes one loop form: Get-ChildItem … | ForEach-Object { Move-Item $_ FOLDER }")
        return None
    src, body = m.groups()
    if re.fullmatch(r"(?:invoke-item|ii|start-process|start)\s+(?:\$_|\$psitem)(?:\.fullname)?", body.strip(), re.I):
        # `… | ForEach-Object { Invoke-Item $_.FullName }` isn't a loop: it's a find opened by code, one open a request
        # or the picker (files_translate._OPEN_STAGE). Step 10c: this check came after the loop rule, which refused it.
        return None
    if re.search(r"\b(foreach-object|foreach|for|while)\b|;|\|", body, re.I):
        raise Unsupported(_LOOP_BODY + ", no nested loops")
    ops = T._ps_line(src.strip(), ctx.home, ctx.win)
    if len(ops) != 1 or ops[0][0] not in ("list", "find"):
        raise Unsupported("a loop goes over Get-ChildItem only")
    kind, q = ops[0]
    q = {**q, "type": q.get("type", "f") or "f"}
    prefix = None
    nm = re.search(r"-newname\s+(?:\(|\{)\s*(['\"])(.*?)\1\s*\+\s*\$_\.name\s*(?:\)|\})", body, re.I)
    if nm:
        prefix = nm.group(2)
        body = body[:nm.start()] + body[nm.end():]
    body = re.sub(r"\$_\.fullname\b|\$psitem\.fullname\b|\$_\b|\$psitem\b", ITEM, body, flags=re.I)
    ws = tiers.words(body, ctx)
    name = tiers.cmd_name(ws[0].text) if ws else ""
    named, on, pos = tiers._ps_named(ws[1:], ("path", "literalpath", "destination", "newname"),
                                     ("force", "recurse", "passthru"))
    args = [named[k] for k in ("literalpath", "path") if k in named] + pos + \
        ([named["destination"]] if "destination" in named else [])
    if prefix is not None:
        args.append(T.Word(prefix + ITEM))
    ps_names = {"move-item": "mv", "mv": "mv", "move": "mv", "mi": "mv", "copy-item": "cp", "cp": "cp", "copy": "cp",
                "cpi": "cp", "remove-item": "rm", "rm": "rm", "del": "rm", "ri": "rm", "erase": "rm",
                "rename-item": "rename", "ren": "rename", "rni": "rename"}
    if name not in ps_names:
        raise Unsupported(_LOOP_BODY)
    return _loop_cmd(ps_names[name], args, {"each": q}, ctx)


def _loop_cmd(name: str, args: list[T.Word], over: dict, ctx: Ctx) -> Command:
    if not args or args[0].text != ITEM:
        raise Unsupported(_LOOP_BODY + ", with the item first")
    rest = args[1:]
    if name in ("rm", "trash"):
        if rest:
            raise Unsupported(_LOOP_BODY)
        c = Command("trash", {"paths": over["srcs"]} if "srcs" in over else {"each": over["each"]})
    elif name in ("mv", "cp", "rename") and len(rest) == 1:
        dst = rest[0].text
        if ITEM in dst:
            pre, _, post = dst.partition(ITEM)
            if post or "/" in pre or "\\" in pre or not pre:
                raise Unsupported("a renaming loop adds a prefix only (new-$f)")
            c = Command("rename", {**({"srcs": over["srcs"]} if "srcs" in over else {"each": over["each"]}),
                                   "prefix": pre})
        elif name == "rename":
            raise Unsupported("a renaming loop adds a prefix only")
        else:
            c = Command("move" if name == "mv" else "copy",
                        {**({"srcs": over["srcs"]} if "srcs" in over else {"each": over["each"]}), "dst": rest[0]})
    else:
        raise Unsupported(_LOOP_BODY)
    c.args["loop"] = True
    return c


# -- tiers ----------------------------------------------------------------------------------------------------------
_EDITS = ("text_replace", "text_append", "text_create", "tee")


def _as_document(c: Command) -> None:
    """A model writes a Word document the way it writes a text file (Set-Content, echo >, New-Item, touch):
    it means a document with those words, which Oculiz can make."""
    p = c.args.get("path")
    if c.verb == "touch":
        ps = c.args.get("paths") or []
        p = ps[0] if len(ps) == 1 else None
    if not isinstance(p, T.Word) or tiers.ext_of(p.text) != ".docx":
        return
    if c.verb in ("text_create", "touch"):
        c.verb, c.args = "doc_create", {"path": p, "texts": [c.args["text"]] if c.args.get("text") else []}
    elif c.verb == "text_append":
        c.verb, c.args = "doc_append", {"path": p, "texts": [c.args.get("text", "")]}


def _tier(c: Command) -> None:
    if c.status != "ok":
        c.tier = NEVER
        return
    if c.verb == "note":
        c.tier = READ
        return
    if c.verb == "open_many":
        c.status, c.reason, c.detail, c.tier, c.kind = "unsupported", "I open one thing at a time.", \
            "open one thing a request", NEVER, "unknown"
        c.shape = "open (many)"
        return
    _as_document(c)
    if c.verb in _EDITS:
        p = c.args.get("path")
        e = tiers.ext_of(p.text) if isinstance(p, T.Word) else ""
        if e in tiers.OFFICE_EXT or (e and e not in tiers.TEXT_EXT):
            c.status, c.reason, c.detail, c.tier, c.kind = "unsupported", NOT_INSIDE, NOT_INSIDE, NEVER, "office"
            c.shape = c.verb + " " + (e or "")
            return
    v = verb_of(c.verb)
    if v is None:
        c.status, c.reason, c.detail, c.tier, c.kind = "unsupported", CANT_YET, f"no verb {c.verb}", NEVER, "unknown"
        c.shape = c.verb
        return
    c.pack, c.tier = v.pack, v.tier
    if c.verb == "find" and c.args.get("then") == "trash":
        c.tier = CHANGE


def finish(c: Command, ctx: Ctx) -> Command:
    """refine() by where the command points, keeping line and text."""
    if c.status != "ok":
        return c
    try:
        r = tiers.refine(c, ctx)
    except Never as e:
        c.status, c.reason, c.detail, c.tier, c.kind = "never", str(e), str(e), NEVER, "never"
        return c
    if r is not c:
        r.line, r.dialect, r.text, r.filters = c.line, c.dialect, c.text, c.filters
        _tier(r)
    return r
