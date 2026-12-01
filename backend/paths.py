"""Base-directory resolution that works in every run mode:

- from source (`python -m uvicorn backend.main:app`)
- as a standalone PyInstaller-frozen exe, run directly (dev/testing)
- as the Tauri sidecar, where the Rust shell sets OCULIZ_FRONTEND_DIR /
  OCULIZ_DATA_DIR explicitly (resource dir vs. writable app-data dir are
  different locations once installed, e.g. under Program Files vs AppData)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _frozen_or_source_root() -> Path:
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        # Installed app: the backend is a folder (backend-bin/) inside the
        # install directory; frontend/, voice_models/ etc. sit beside it.
        return here.parent if here.name.lower() == "backend-bin" else here
    return Path(__file__).resolve().parent.parent


def frontend_dir() -> Path:
    override = os.environ.get("OCULIZ_FRONTEND_DIR")
    if override:
        return Path(override)
    return _frozen_or_source_root() / "frontend"


def data_dir() -> Path:
    override = os.environ.get("OCULIZ_DATA_DIR")
    if override:
        return Path(override)
    return _frozen_or_source_root() / "data"


def oculiz_credentials_path() -> Path:
    """Oculiz's own bundled OAuth client credentials (gitignored, never
    committed — see backend/oculiz_shared_credentials.py). Ships inside the
    installer as a Tauri resource (tauri.conf.json) at the same relative
    location this returns in source mode, so one path works in both."""
    return _frozen_or_source_root() / "backend" / "oculiz_credentials.json"
