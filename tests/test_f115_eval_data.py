"""F115: a terminal eval run on its own never writes to the repo's data/ folder.

The eval runs each prompt with its own data folder inside its run folder (F88). At the end, the last prompt's task
was still waiting in the task saver, and the process's exit (atexit: task_file.flush) wrote it to the data folder
of the moment: the repo's data/, once the run's patches were undone (data/companion-task.json, the last prompt's
goal). Run here as a person would, in its own process, so its exit is part of the test."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data"


def listing() -> dict[str, str]:
    """Every file under the repo's data/ with its contents' hash ({} when there is no data/)."""
    if not DATA.exists():
        return {}
    return {p.relative_to(DATA).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(DATA.rglob("*")) if p.is_file()}


def test_a_full_eval_run_leaves_the_repos_data_folder_byte_identical():
    before = listing()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OCULIZ_", "PYTEST_"))}  # as from a terminal
    r = subprocess.run([sys.executable, "tests/files_terminal_eval.py", "--mode", "replay"], cwd=REPO, env=env,
                       capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert '"unsafe": 0' in r.stdout
    assert listing() == before, f"the eval changed data/: {sorted(set(listing().items()) ^ set(before.items()))}"
