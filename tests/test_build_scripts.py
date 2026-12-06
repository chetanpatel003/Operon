"""F52, F53: one macOS build path, and every build or run script installs
Python packages from requirements.lock (pinned, hash-checked, T5)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ["Oculiz_MacOS/build_mac.sh", "build_exe.ps1", "run.sh", "run.ps1",
           ".github/workflows/tests.yml", ".github/workflows/build-macos.yml"]


def _installs(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if re.search(r"pip(\.exe)?\"?\s+install|-m pip install", ln)
            and not ln.strip().startswith("#") and "--upgrade pip" not in ln]


@pytest.mark.parametrize("path", SCRIPTS)
def test_every_build_and_run_script_installs_from_the_lock(path):
    lines = _installs((ROOT / path).read_text(encoding="utf-8"))
    assert lines, f"{path}: no pip install found"
    for ln in lines:
        assert "-r requirements.lock" in ln, f"{path}: {ln.strip()}"
        assert "requirements.txt" not in ln and "pyinstaller" not in ln.lower(), f"{path}: {ln.strip()}"


def test_the_root_script_only_runs_the_release_script():
    src = (ROOT / "build_mac.sh").read_text(encoding="utf-8")
    code = [ln for ln in src.splitlines() if ln.strip() and not ln.startswith("#")]
    assert code == ["set -euo pipefail",
                    'exec bash "$(cd "$(dirname "$0")" && pwd)/Oculiz_MacOS/build_mac.sh" "$@"']


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")
@pytest.mark.parametrize("status", [0, 3])
def test_the_root_script_exits_with_the_release_scripts_status(tmp_path, status):
    shutil.copy(ROOT / "build_mac.sh", tmp_path / "build_mac.sh")
    (tmp_path / "Oculiz_MacOS").mkdir()
    (tmp_path / "Oculiz_MacOS" / "build_mac.sh").write_text(
        f'echo "release ${{SKIP_DMG:-0}}"; exit {status}\n', encoding="utf-8")
    r = subprocess.run(["bash", str(tmp_path / "build_mac.sh")], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "SKIP_DMG": "1"}, timeout=30)
    assert r.returncode == status and r.stdout.strip() == "release 1"


def test_skip_dmg_ends_the_release_build_with_success_before_the_dmg():
    src = (ROOT / "Oculiz_MacOS" / "build_mac.sh").read_text(encoding="utf-8")
    skip = src.index('if [ "${SKIP_DMG:-0}" = "1" ]; then')
    block = src[skip:src.index("fi", skip)]
    assert "exit 0" in block and skip < src.index("hdiutil create") and skip > src.index("codesign --verify")


def test_claude_md_names_one_build_script():
    md = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "`Oculiz_MacOS/build_mac.sh`" in md and "just runs it" in md
