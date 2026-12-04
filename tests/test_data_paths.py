"""F6: the app's data paths are resolved when they are used, not fixed when
their module loads, and they are the same files as before the change.

Each module exposes a function per path (hub.act_dir(), logs.log_path(), …).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Each data path, as an expression run inside a fresh interpreter, and the
# file it must be (relative to the data dir) — the same file as before F6.
PATHS = {
    "hub.act_dir()": "activity",
    "hub.lib_dir()": "library",
    "hub.lib_files()": "library/files",
    "hub.lib_index()": "library/index.json",
    "hub.projects_path()": "projects.json",
    "logs.log_path()": "routing_log.jsonl",
    "conversations.conversations_dir()": "conversations",
    "account.db_path()": "account.db",
    "main.debug_log_path()": "click-debug.log",
}

_PROBE = """
import json, sys
from backend import account, conversations, hub, logs, main
print(json.dumps({k: str(eval(k)) for k in json.loads(sys.argv[1])}))
"""


def _probe(env: dict) -> dict:
    out = subprocess.run([sys.executable, "-c", _PROBE, json.dumps(list(PATHS))], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_paths_with_the_data_dir_set_before_import_are_unchanged(tmp_path):
    """The Tauri shell sets OCULIZ_DATA_DIR before the backend starts: every
    path is the file it always was under that folder."""
    env = {**os.environ, "OCULIZ_DATA_DIR": str(tmp_path)}
    got = _probe(env)
    for expr, rel in PATHS.items():
        assert Path(got[expr]) == tmp_path / rel, expr


def test_paths_without_the_variable_stay_in_the_source_data_folder():
    """Run from source with no override: the repo's data/ folder, as before."""
    env = {k: v for k, v in os.environ.items() if k != "OCULIZ_DATA_DIR"}
    got = _probe(env)
    for expr, rel in PATHS.items():
        assert Path(got[expr]) == ROOT / "data" / rel, expr


def test_paths_follow_the_variable_after_import(monkeypatch, tmp_path):
    """Set the variable after the modules are imported: every path follows it
    (this is what lets tests isolate the data dir without patching modules)."""
    from backend import account, conversations, hub, logs, main  # noqa: F401

    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    for expr, rel in PATHS.items():
        assert eval(expr) == tmp_path / rel, expr


def test_writes_land_in_the_data_dir_set_after_import(monkeypatch, tmp_path):
    from backend import hub, logs

    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    hub.log_activity("companion", question="q", tool="t", model="m", status="answered")
    assert (tmp_path / "activity" / "companion.jsonl").exists()
    assert logs.read_recent() == []
