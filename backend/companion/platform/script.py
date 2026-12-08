"""The app's side of a Files script: set up the fence's job, run it in its own
process (script_child.py), and turn what it did into Undo records."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .. import folders, script_policy
from . import files as F
from .files import FilesError

TIMEOUT_S = 45.0
_ENV_KEEP = ("SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATH", "PATHEXT", "LANG", "LC_ALL", "LC_CTYPE",
             "NUMBER_OF_PROCESSORS", "PROGRAMDATA")  # never the app's own settings, tokens or keys


def command(job: str) -> list[str]:
    """This backend again, as a script runner: the packaged executable, or Python on run_server.py."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-script", job]
    return [sys.executable, str(Path(__file__).resolve().parents[3] / "run_server.py"), "--run-script", job]


def _start(argv: list[str], env: dict) -> subprocess.Popen:
    """The one process a script gets (tests may replace it). An argument list, never a shell."""
    from . import proc

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return proc.spawn(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                      creationflags=flags)


def run(code: str, task_id: str, home: str, cwd: str = "", cancel=None) -> dict:
    """{"op": "batch" | "none", "items": [...], "ok", "output", "error", "made", "changed"}."""
    from ..terminal.packs import p11_scripts

    if not p11_scripts.allowed():  # F112: no process starts until a sandbox design is approved
        raise FilesError("refused", p11_scripts.LINE)
    problem = script_policy.check(code)
    if problem:
        raise FilesError("refused", f"I didn't run that script: {problem}.")
    root = F.trash_root(task_id or "no-task")
    stamp = uuid.uuid4().hex[:10]
    work = root.parent.parent / "scripts" / stamp
    tmp = work / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    job = {"code": code, "tmp": str(tmp), "result": str(work / "result.json"),
           "backups": str(root / f"script-{stamp}"), "write": [str(p) for p in folders.approved(task_id)],
           "cwd": cwd if cwd and os.path.isdir(cwd) else home}
    job["read"] = [job["cwd"]] if folders.check(job["cwd"], task_id).ok else []
    (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update(HOME=home, USERPROFILE=home, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    from . import office

    released = []
    for named in script_policy.paths_named(code):
        full = os.path.expanduser(str(getattr(named, "text", named)))
        if str(getattr(named, "text", named)).startswith("~"):
            full = home + str(getattr(named, "text", named))[1:]
        if not os.path.isabs(full):
            full = os.path.join(job["cwd"], full)
        if office.kind_of(full) and os.path.isfile(full):
            name = office.release(os.path.normpath(full))  # open in Excel or Word: saved, closed, reopened after
            if name:
                released.append(name)
    try:
        p = _start(command(str(work / "job.json")), env)
        start = time.monotonic()
        while True:
            try:
                p.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                stop = cancel is not None and cancel.is_set()
                if stop or time.monotonic() - start > TIMEOUT_S:
                    p.kill()
                    p.communicate()
                    if stop:
                        raise FilesError("stopped", "Stopped the script.")
                    break
        try:
            res = json.loads((work / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            took = time.monotonic() - start > TIMEOUT_S
            res = {"ok": False, "output": "", "journal": [],
                   "error": f"it ran longer than {int(TIMEOUT_S)} seconds" if took else "it stopped without a result"}
    except OSError as e:
        raise FilesError("failed", "I couldn't start the script.") from e
    finally:
        shutil.rmtree(work, ignore_errors=True)
        for name in released:
            office.restore(name)
    items = []
    for j in res.get("journal") or []:
        path = j.get("to") or j.get("path")
        if j["op"] == "make_folder":
            if os.path.isdir(path):
                items.append({"op": "make_folder", "path": path})
        elif os.path.isfile(path):
            items.append({**j, "after": F.sig(path)})
    if any(i["op"] == "write" for i in items):
        from ..terminal import trash

        trash.stamp(root)  # the backups age out with the rest of Oculiz's trash
    return {"op": "batch" if items else "none", "items": items, "ok": bool(res.get("ok")),
            "output": res.get("output", ""), "error": res.get("error", ""),
            "made": [i["to"] for i in items if i["op"] == "create"],
            "changed": [i["path"] for i in items if i["op"] == "write"]}
