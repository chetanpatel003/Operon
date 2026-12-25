"""A permission Oculiz can't read is never reported as refused (live, 24 Dec: Settings said the microphone wasn't allowed
while macOS allowed it: the framework that reads it was missing from the app, and "couldn't read" was shown as "off")."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend.companion import macos
from backend.companion.engine import doctor

ROOT = Path(__file__).resolve().parent.parent
FRAMEWORKS = ("ApplicationServices", "Quartz", "AVFoundation")


@pytest.mark.mac_only
def test_every_permission_gives_a_real_answer_on_a_mac():
    p = macos.permissions()
    assert isinstance(p["accessibility"], bool) and isinstance(p["screen_recording"], bool)
    assert p["microphone"] in ("allowed", "denied", "undecided")


def test_a_permission_that_cannot_be_read_is_not_off(monkeypatch):
    for name in FRAMEWORKS:
        monkeypatch.setitem(sys.modules, name, None)  # importing it fails, as in a build without it
    assert macos.permissions() == {"accessibility": None, "screen_recording": None, "microphone": "unknown"}


def test_one_that_cannot_be_read_does_not_hide_the_others(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(AXIsProcessTrusted=lambda: False))
    monkeypatch.setitem(sys.modules, "Quartz", None)
    p = macos.permissions()
    assert p["accessibility"] is False and p["screen_recording"] is None


def test_the_mac_build_bundles_every_framework_the_permissions_need():
    build = (ROOT / "Oculiz_MacOS" / "build_mac.sh").read_text(encoding="utf-8")
    reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for name in FRAMEWORKS:
        assert f"--hidden-import {name}" in build and f"pyobjc-framework-{name}>=" in reqs


@pytest.mark.mac_only
def test_the_self_check_fails_when_a_permission_cannot_be_read(monkeypatch, capsys):
    from backend.companion.platform import selfcheck

    monkeypatch.setattr(macos, "permissions", lambda: {"accessibility": False, "microphone": "denied"})
    assert selfcheck.files_check() == 0  # off is an answer
    monkeypatch.setattr(macos, "permissions", lambda: {"accessibility": True, "microphone": "unknown"})
    assert selfcheck.files_check() == 1
    out = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert out["files_self_check"]["permissions_read"] == "failed: microphone"


# -- Settings, run for real in node ----------------------------------------------------------------------------------
HARNESS = """
const el = () => ({ innerHTML: "", hidden: true, querySelector: () => ({ addEventListener() {} }), querySelectorAll: () => [], remove() {} });
let bar = null; const box = el();
global.document = { getElementById: (id) => id === "cmpMacPerm" ? box : id === "macPermBar" ? bar : null,
  createElement: () => (bar = el()), body: { prepend() {} } };
global.window = { addEventListener() {} };
global.sessionStorage = { getItem: () => null, setItem() {} };
global.setTimeout = () => 0;
const p = JSON.parse(process.argv[2]);
global.fetch = async () => ({ json: async () => ({ needed: true, ...p }) });
%s
loadMacPermissions().then(() => console.log(JSON.stringify({ box: box.innerHTML, bar: bar && bar.innerHTML })));
"""


def settings(tmp_path, **p) -> tuple[dict, str, str]:
    """({title: that row's HTML}, the box's heading, the banner's HTML) Settings shows for these permissions."""
    p.setdefault("all_set", doctor.all_set(doctor.permission_rows(p)))  # as GET /api/companion/permissions sends it
    js = (ROOT / "frontend" / "extras.js").read_text(encoding="utf-8")
    part = js[js.index("  // A Mac asks the user to allow"):js.index("  async function loadCompanion()")]
    f = tmp_path / "perm.js"
    f.write_text(HARNESS % part, encoding="utf-8")
    r = subprocess.run(["node", str(f), json.dumps(p)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    rows = {re.search(r"<b>(.*?)</b>", x).group(1): x for x in out["box"].split('<div class="mp-row')[1:]}
    return rows, re.search(r'mp-h">(.*?)</b>', out["box"]).group(1), out["bar"] or ""


node = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")


@node
@pytest.mark.parametrize("key,title", [("accessibility", "Accessibility"), ("screen_recording", "Screen Recording"),
                                       ("microphone", "Microphone")])
def test_settings_shows_an_unread_permission_as_unchecked_never_refused(tmp_path, key, title):
    good = {"accessibility": True, "screen_recording": True, "microphone": "allowed"}
    for value in (None, "unknown"):
        rows, head, bar = settings(tmp_path, **{**good, key: value})
        assert "Couldn't check" in rows[title] and "Open System Settings" not in rows[title]
        assert bar == "" and "all set" not in head
    rows, head, bar = settings(tmp_path, **{**good, key: "denied" if key == "microphone" else False})
    assert "Open System Settings" in rows[title] and f'data-pane="{key}"' in rows[title]
    assert (title in bar) is (key != "microphone")  # the bar is about the screen permissions, as before


@node
def test_settings_when_all_are_allowed_or_the_microphone_was_never_asked(tmp_path):
    rows, head, bar = settings(tmp_path, accessibility=True, screen_recording=True, microphone="allowed")
    assert "all set" in head and bar == "" and all("Allowed" in r for r in rows.values())
    rows, _, _ = settings(tmp_path, accessibility=True, screen_recording=True, microphone="undecided")
    assert "Ask macOS now" in rows["Microphone"]


@node
def test_the_banner_names_only_what_is_off(tmp_path):
    _, _, bar = settings(tmp_path, accessibility=None, screen_recording=False, microphone="unknown")
    assert "Screen Recording" in bar and "see your screen" in bar and "Accessibility" not in bar
