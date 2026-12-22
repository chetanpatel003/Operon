"""F28: Settings' note under "Start Oculiz when I sign in" (frontend/login-note.js).

macOS can need the user's OK for a login item (switched off in System
Settings › Login Items); Oculiz never answers that for them, so Settings says
where to give it. The shell reports the state (autostart_status, main window
only: src-tauri/src/capabilities_check.rs)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

FRONT = Path(__file__).resolve().parent.parent / "frontend"

HARNESS = r"""
const N = require(process.argv[2]);
const cases = JSON.parse(process.argv[3]);
console.log(JSON.stringify(cases.map(([status, checked]) => N.text(status, checked))));
"""

CASES = [
    ({"state": "requires_approval", "platform": "macos"}, True),
    ({"state": "unsupported", "platform": "macos"}, True),
    ({"state": "requires_approval", "platform": "macos"}, False),  # the setting is off: nothing to say
    ({"state": "enabled", "platform": "macos"}, True),
    ({"state": "not_registered", "platform": "macos"}, True),
    ({"state": "dev_build", "platform": "macos"}, True),
    ({"state": "unknown", "platform": "windows"}, True),
    ({"state": "unsupported", "platform": "other"}, True),
    (None, True),  # outside the app (a browser on run.sh)
]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_note_says_only_what_the_user_must_do(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(FRONT / "login-note.js"), json.dumps(CASES)],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    got = json.loads(out)
    assert "System Settings › General › Login Items" in got[0] and "turn on Oculiz" in got[0]
    assert got[1] == "Starting at login needs macOS 13 or later."
    assert got[2:] == [""] * (len(CASES) - 2)


def test_settings_shows_the_note_from_the_shell():
    html = (FRONT / "index.html").read_text(encoding="utf-8")
    assert 'id="cmpLoginNote"' in html
    assert html.index("login-note.js") < html.index("extras.js")  # loaded before it is used
    js = (FRONT / "extras.js").read_text(encoding="utf-8")
    assert 'tauriInvoke("autostart_status")' in js
    assert "OculizLoginNote.text(status, cmp.login.checked)" in js
    # Asked again after the switch changes (set_autostart runs first).
    change = js[js.index('cmp.login.addEventListener("change"'):][:400]
    assert change.index("set_autostart") < change.index("showLoginNote()")
