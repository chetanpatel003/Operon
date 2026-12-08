"""Phase 8: the bundled backend's Files smoke check (`run_server.py --self-check files`): pypdf, Pillow and
psutil each do one real thing in a temp folder; exit 0 and one JSON line."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_self_check_runs_from_source():
    r = subprocess.run([sys.executable, "run_server.py", "--self-check", "files"], cwd=ROOT, capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"files_self_check": {"pdf_merge": True, "image_convert": True, "memory_read": True}}
