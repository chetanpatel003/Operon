"""Base-directory resolution that works in every run mode:

- from source (`python -m uvicorn backend.main:app`)
- as a standalone PyInstaller-frozen exe, run directly (dev/testing)
- as the Tauri sidecar, where the Rust shell sets OPERON_FRONTEND_DIR /
  OPERON_DATA_DIR explicitly (resource dir vs. writable app-data dir are
  different locations once installed, e.g. under Program Files vs AppData)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _frozen_or_source_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def frontend_dir() -> Path:
    override = os.environ.get("OPERON_FRONTEND_DIR")
    if override:
        return Path(override)
    return _frozen_or_source_root() / "frontend"


def data_dir() -> Path:
    override = os.environ.get("OPERON_DATA_DIR")
    if override:
        return Path(override)
    return _frozen_or_source_root() / "data"
