"""scripts/windows_check.ps1 must be able to run cargo test on a fresh Windows checkout.

tauri.conf.json bundles ../voice_models, and tauri-build stops with "resource path
`..\\voice_models` doesn't exist" when the folder is missing. The folder is gitignored and
only the Mac build script downloads it, so the check script has to create it before cargo.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "windows_check.ps1"


def test_tauri_still_bundles_voice_models():
    conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    resources = conf["bundle"]["resources"]
    assert "../voice_models" in resources, "if this changes, the check script no longer needs the folder"


def test_check_script_makes_voice_models_before_cargo_test():
    text = SCRIPT.read_text(encoding="utf-8")
    cargo = text.index("& cargo test")
    made = text.find('Join-Path $Repo "voice_models"')
    assert made != -1, "windows_check.ps1 must create voice_models before cargo test"
    assert made < cargo
    assert "New-Item -ItemType Directory" in text[made:cargo]


def test_check_script_makes_the_backend_folder_before_cargo_test():
    """F213: tauri-build stops at a missing backend-bin too, so cargo test never ran on a fresh checkout."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert -1 < text.find("backend-bin") < text.index("& cargo test")
