#!/usr/bin/env python3
"""The engine's naming rule (16 Dec 2026): nothing in this repo names the project the engine's behaviour was matched
against ("the reference").

Scans, case-insensitively:
  - every tracked file's contents and path (git ls-files),
  - every local and remote branch name,
  - every commit message (subject and body) since origin/main (or since --base).

The words searched for are built from halves at run time, so this file never contains them whole.
Exit 0 when nothing is found; 1 with each hit (file:line, branch or commit) otherwise.

    python scripts/check_no_reference_name.py [--base origin/main]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

_HALVES = (("free", "fall"), ("wal" + "id", "boul" + "anouar"), ("e36", "9e3e"))


def patterns() -> list[re.Pattern]:
    out = []
    for a, b in _HALVES:
        out.append(re.compile(re.escape(a) + r"[\s_\-.]?" + re.escape(b), re.IGNORECASE))
    return out


def hits_in(text: str, pats: list[re.Pattern]) -> bool:
    return any(p.search(text) for p in pats)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False).stdout


def scan(root: Path, base: str) -> list[str]:
    pats = patterns()
    found: list[str] = []
    for rel in _git(root, "ls-files", "-z").split("\0"):
        if not rel:
            continue
        if hits_in(rel, pats):
            found.append(f"path: {rel}")
        p = root / rel
        try:
            data = p.read_bytes()
        except OSError:
            continue
        text = data.decode("utf-8", errors="ignore")
        if not hits_in(text, pats):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if hits_in(line, pats):
                found.append(f"{rel}:{n}")
    for ref in _git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes").splitlines():
        if hits_in(ref, pats):
            found.append(f"branch: {ref}")
    log = _git(root, "log", "--format=%H%x00%B%x01", f"{base}..HEAD")
    for entry in log.split("\x01"):
        sha, _, body = entry.strip().partition("\x00")
        if sha and hits_in(body, pats):
            found.append(f"commit: {sha[:9]}")
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    a = ap.parse_args(argv)
    found = scan(Path(a.root), a.base)
    for f in found:
        print(f)
    print("naming check:", "clean" if not found else f"{len(found)} hit(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
