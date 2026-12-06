"""Step (g): one version everywhere: the shell (tauri.conf.json), its crate
(Cargo.toml and Cargo.lock) and the backend (backend/version.py, served
as the FastAPI app's version)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from backend.version import VERSION

ROOT = Path(__file__).resolve().parents[1]


def test_the_version_is_the_same_everywhere():
    conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    cargo = (ROOT / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
    lock = (ROOT / "src-tauri" / "Cargo.lock").read_text(encoding="utf-8")
    assert conf["version"] == VERSION
    assert re.search(r'^version = "([^"]+)"', cargo, re.M).group(1) == VERSION
    assert re.search(r'name = "oculiz"\nversion = "([^"]+)"', lock).group(1) == VERSION


def test_the_backend_serves_it():
    from backend.main import app

    assert app.version == VERSION == "0.11.0"


def test_the_bundled_backend_takes_its_port_from_oculiz_port():
    """The frozen backend (run_server.py) listens on OCULIZ_PORT when set (a
    test server, e.g. the release smoke check on 7899), else 7842."""
    src = (ROOT / "run_server.py").read_text(encoding="utf-8")
    assert 'os.environ.get("OCULIZ_PORT", "").strip() or 7842' in src and "port=port" in src
