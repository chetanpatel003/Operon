"""Small non-secret app settings (voice choice, speech rate, ...) — plain
JSON under the writable data dir, unlike config.py's API keys which go
through the OS credential store. Nothing sensitive lives here.
"""

from __future__ import annotations

import json
from pathlib import Path

from .paths import data_dir

_DEFAULTS = {
    "voice_id": "",  # "" = OS default voice
    "voice_rate": 185,
}


def _settings_path() -> Path:
    return data_dir() / "settings.json"


def load() -> dict:
    path = _settings_path()
    if not path.exists():
        return dict(_DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return dict(_DEFAULTS)
    merged = dict(_DEFAULTS)
    merged.update(data)
    return merged


def save(partial: dict) -> dict:
    current = load()
    current.update({k: v for k, v in partial.items() if k in _DEFAULTS})
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current
