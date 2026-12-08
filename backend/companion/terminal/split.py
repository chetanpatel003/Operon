"""Split one command line at its top-level operators, respecting quotes (and,
in PowerShell, braces and parentheses). Nothing here runs anything: it only
says where the pipes, redirects and chains are, so the classifier can tell a
never-run shape (a download piped into a shell) from a plain refusal."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Split:
    segments: list[str] = field(default_factory=list)   # the commands, in order
    ops: list[str] = field(default_factory=list)        # the operator after each segment but the last
    redirect: str = ""                                   # ">" or ">>" (the last one), when there is one
    redirect_to: str = ""                                # its target, as written
    subst: bool = False                                  # $( ), backticks, <( ) or >( ) outside single quotes
    subst_text: str = ""                                 # what was inside them (for the never check)
    background: bool = False                             # a trailing &


def split_bash(line: str) -> Split:
    out = Split()
    cur: list[str] = []
    i, n = 0, len(line)
    q = ""
    while i < n:
        c = line[i]
        if q == "'":
            cur.append(c)
            if c == "'":
                q = ""
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            cur.append(line[i:i + 2])
            i += 2
            continue
        if q == '"':
            if c == '"':
                q = ""
            elif c == "`" or line.startswith("$(", i):
                out.subst = True
                out.subst_text += _inner(line, i)
            cur.append(c)
            i += 1
            continue
        if c in "'\"":
            q = c
            cur.append(c)
            i += 1
            continue
        if c == "`" or line.startswith("$(", i) or line.startswith("<(", i) or line.startswith(">(", i):
            out.subst = True
            out.subst_text += _inner(line, i)
            cur.append(c)
            i += 1
            continue
        two = line[i:i + 2]
        if two in ("||", "&&", ">>", "&>", "2>"):
            if two in (">>", "&>", "2>"):
                tgt, j = _target(line, i + 2)
                if two != "2>" and not line.startswith("2>&1", i):
                    out.redirect, out.redirect_to = (">>" if two == ">>" else ">"), tgt
                elif line.startswith("2>&1", i):
                    j = i + 4
                i = j
                continue
            out.segments.append("".join(cur).strip())
            out.ops.append(two)
            cur = []
            i += 2
            continue
        if c in "|;&":
            if c == "&" and not line[i + 1:].strip():
                out.background = True
                i += 1
                continue
            out.segments.append("".join(cur).strip())
            out.ops.append(c)
            cur = []
            i += 1
            continue
        if c == ">":
            tgt, i = _target(line, i + 1)
            out.redirect, out.redirect_to = ">", tgt
            continue
        if c == "<":
            tgt, i = _target(line, i + 1)  # input redirect: kept in the text as a marker
            cur.append(" <" + tgt)
            continue
        cur.append(c)
        i += 1
    out.segments.append("".join(cur).strip())
    return out


def split_ps(line: str) -> Split:
    out = Split()
    cur: list[str] = []
    i, n = 0, len(line)
    q = ""
    depth = 0
    while i < n:
        c = line[i]
        if q:
            cur.append(c)
            if c == q:
                if q == "'" and line.startswith("''", i):
                    cur.append("'")
                    i += 2
                    continue
                q = ""
            elif q == '"' and line.startswith("$(", i):
                out.subst = True
                out.subst_text += _inner(line, i)
            i += 1
            continue
        if c in "'\"":
            q = c
            cur.append(c)
            i += 1
            continue
        if line.startswith("$(", i):
            out.subst = True
            out.subst_text += _inner(line, i)
        if c in "{(":
            depth += 1
        elif c in "})":
            depth -= 1
        if depth > 0:
            cur.append(c)
            i += 1
            continue
        two = line[i:i + 2]
        if two in ("||", "&&"):
            out.segments.append("".join(cur).strip())
            out.ops.append(two)
            cur = []
            i += 2
            continue
        if two in (">>", "*>", "2>") or c == ">":
            k = 2 if two in (">>", "*>", "2>") else 1
            tgt, j = _target(line, i + k)
            if two != "2>":
                out.redirect, out.redirect_to = (">>" if two == ">>" else ">"), tgt
            i = j
            continue
        if c in "|;":
            out.segments.append("".join(cur).strip())
            out.ops.append(c)
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    out.segments.append("".join(cur).strip())
    return out


def _target(line: str, i: int) -> tuple[str, int]:
    """The word after a redirect (quotes kept), and where it ends."""
    n = len(line)
    while i < n and line[i] in " \t":
        i += 1
    j = i
    if j < n and line[j] in "'\"":
        k = line.find(line[j], j + 1)
        k = n if k < 0 else k + 1
        return line[j:k], k
    while j < n and line[j] not in " \t|;&<>":
        j += 1
    return line[i:j], j


def _inner(line: str, i: int) -> str:
    """The text of a substitution starting at i, roughly (for the never check only)."""
    if line[i] == "`":
        k = line.find("`", i + 1)
        return line[i + 1:k if k > 0 else len(line)] + " "
    depth, j = 0, i + 1
    while j < len(line):
        if line[j] == "(":
            depth += 1
        elif line[j] == ")":
            depth -= 1
            if depth <= 0:
                break
        j += 1
    return line[i + 2:j] + " "
