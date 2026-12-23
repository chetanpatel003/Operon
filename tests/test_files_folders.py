"""Phase 7 (a): the folders Files may work in.

Nothing is approved by default; the first time a task needs a folder, a card
asks (Allow once / Always / Don't allow). Paths are normalised (~, ..,
symlinks); a symlink out of an approved folder is refused; the never-touch
list is refused everywhere; some folders can't be approved at all; a macOS
privacy refusal gives a plain message. Temp folder trees only."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from backend import settings
from backend.companion import act, folders, intent

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parents[1]


class _Tr:
    def __init__(self):
        self.steps = []

    def step(self, cmd, args=None, result="", **_):
        self.steps.append((cmd, result))


class _Task:
    id = "t1"


class Turn:
    def __init__(self, task_id="t1"):
        self.events, self.tr, self.cancel = [], _Tr(), asyncio.Event()
        self.task = _Task()
        self.task.id = task_id

    def emit(self, ev):
        self.events.append(ev)


def _answer_with(monkeypatch, answer):
    real = act.Confirms.open.__get__(act.CONFIRMS)  # the real one, never an earlier stub

    def open_(answers=act.ANSWERS):
        cid, fut = real(answers)
        if answer is not None:
            asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, answer)
        return cid, fut

    monkeypatch.setattr(act.CONFIRMS, "open", open_)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    (root / "Downloads" / "a.pdf").write_text("x")
    (root / "Elsewhere").mkdir()
    (root / "Elsewhere" / "secret.txt").write_text("s")
    yield root
    folders._ONCE.clear()


def test_nothing_is_approved_by_default(tree):
    assert settings._DEFAULTS[folders.SETTING] == [] and folders.approved() == []
    v = folders.check(tree / "Downloads" / "a.pdf")
    assert not v.ok and v.reason == "not_approved" and Path(v.folder) == folders.normalise(tree / "Downloads")


def test_an_unapproved_folder_asks_and_dont_allow_refuses(tree, monkeypatch):
    _answer_with(monkeypatch, "deny")
    turn = Turn()
    v = asyncio.run(folders.ensure(turn, tree / "Downloads"))
    card = next(e for e in turn.events if e["type"] == "confirm")
    assert card["kind"] == "folder" and card["summary"] == "Let Oculiz work in Downloads?"
    assert [c["label"] for c in card["choices"]] == ["Allow once", "Always", "Don't allow"]
    assert not v.ok and v.reason == "deny" and folders.saved() == []


def test_always_is_saved_and_allow_once_lasts_for_the_task(tree, monkeypatch):
    _answer_with(monkeypatch, "allow_once")
    assert asyncio.run(folders.ensure(Turn("t1"), tree / "Downloads")).ok
    assert folders.saved() == [] and folders.check(tree / "Downloads" / "a.pdf", "t1").ok
    assert not folders.check(tree / "Downloads" / "a.pdf", "t2").ok  # another task asks again
    _answer_with(monkeypatch, "always")
    assert asyncio.run(folders.ensure(Turn("t2"), tree / "Downloads")).ok
    assert folders.saved() == [str(folders.normalise(tree / "Downloads"))]
    turn = Turn("t3")
    assert asyncio.run(folders.ensure(turn, tree / "Downloads")).ok and turn.events == []  # no card now


def test_no_answer_in_time_is_dont_allow(tree, monkeypatch):
    monkeypatch.setattr(act, "CONFIRM_TIMEOUT_S", 0.2)
    _answer_with(monkeypatch, None)
    v = asyncio.run(folders.ensure(Turn(), tree / "Downloads"))
    assert not v.ok and v.reason == "timeout" and folders.saved() == []


def test_paths_are_normalised(tree):
    folders.allow(tree / "Downloads", always=True)
    assert folders.check(str(tree / "Downloads" / "sub" / ".." / "a.pdf")).ok
    v = folders.check(str(tree / "Downloads" / ".." / "Elsewhere" / "secret.txt"))
    assert not v.ok and v.reason == "not_approved"


@pytest.mark.needs_symlinks
def test_a_symlink_out_of_an_approved_folder_is_refused(tree):
    folders.allow(tree / "Downloads", always=True)
    os.symlink(tree / "Elsewhere" / "secret.txt", tree / "Downloads" / "link.txt")
    os.symlink(tree / "Elsewhere", tree / "Downloads" / "linkdir")
    for p in (tree / "Downloads" / "link.txt", tree / "Downloads" / "linkdir" / "secret.txt"):
        v = folders.check(p)
        assert not v.ok and v.reason == "outside"


@pytest.mark.needs_symlinks
def test_a_symlink_that_stays_inside_is_fine(tree):
    folders.allow(tree / "Downloads", always=True)
    os.symlink(tree / "Downloads" / "a.pdf", tree / "Downloads" / "alias.pdf")
    assert folders.check(tree / "Downloads" / "alias.pdf").ok


NEVER = [".ssh/id_rsa", ".gnupg/pubring.kbx", "Library/Keychains/login.keychain-db", ".env", ".env.local",
         "prod.env", "server.pem", "private.key", "vault.kdbx", "1Password/data.sqlite", "Bitwarden/data.json",
         "KeePassXC/x.ini", "LastPass/x", "cert.p12", "id_ed25519", "backup.gpg",
         "Library/Application Support/Google/Chrome/Default/Cookies", "Library/Safari/History.db",
         "Library/Application Support/Firefox/Profiles/x/key4.db", "Library/Containers/com.apple.Safari/x",
         "AppData/Local/Google/Chrome/User Data/Default/Login Data",
         "AppData/Local/Microsoft/Edge/User Data/Default/Login Data",
         "AppData/Roaming/Mozilla/Firefox/Profiles/x/logins.json",
         "AppData/Roaming/Microsoft/Credentials/ABC", "AppData/Local/Microsoft/Credentials/ABC",
         "AppData/Roaming/Microsoft/Protect/S-1-5/x", "AppData/Local/Microsoft/Vault/x"]


@pytest.mark.parametrize("rel", NEVER)
def test_each_never_touch_pattern_is_refused_even_inside_an_approved_folder(tree, rel):
    folders.allow(tree / "Downloads", always=True)
    p = tree / "Downloads" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")
    v = folders.check(p)
    assert not v.ok and v.reason == "never"


def test_oculiz_s_own_data_folder_is_never_touched(tree):
    from backend.paths import data_dir

    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    assert folders.never(d / "settings.json") and not folders.allow(d, always=True)


HOME = "/Users/demo"


@pytest.mark.parametrize("folder", ["/", HOME, HOME + "/Library", "/Users", "/System", "/System/Library",
                                    "/Applications", "/Applications/Safari.app", "/usr", "/usr/local/bin",
                                    "/Library", "/Volumes", "/bin", "/etc", "/private"])
def test_mac_folders_that_cant_be_approved(folder):
    assert folders.unapprovable(folder, home=HOME, windows=False)


@pytest.mark.parametrize("folder", [HOME + "/Downloads", HOME + "/Desktop/Project",
                                    HOME + "/Library/Mobile Documents/com~apple~CloudDocs", "/Volumes/USB/Photos"])
def test_mac_folders_inside_can_be(folder):
    assert not folders.unapprovable(folder, home=HOME, windows=False)


WHOME = "C:\\Users\\demo"


@pytest.mark.parametrize("folder", ["C:\\", "D:\\", WHOME, "C:\\Users", WHOME + "\\AppData", WHOME + "\\AppData\\Local",
                                    WHOME + "\\AppData\\Roaming\\Bitwarden", "C:\\Windows", "C:\\Windows\\System32",
                                    "C:\\Program Files", "C:\\Program Files\\App", "C:\\Program Files (x86)",
                                    "C:\\ProgramData\\x"])
def test_windows_folders_that_cant_be_approved(folder):
    assert folders.unapprovable(folder, home=WHOME, windows=True)


@pytest.mark.parametrize("folder", [WHOME + "\\Downloads", WHOME + "\\Documents\\Invoices", "D:\\Photos"])
def test_windows_folders_inside_can_be(folder):
    assert not folders.unapprovable(folder, home=WHOME, windows=True)


def test_an_unapprovable_folder_offers_a_folder_inside_without_a_card(monkeypatch):
    turn = Turn()
    v = asyncio.run(folders.ensure(turn, os.path.expanduser("~")))
    assert not v.ok and v.reason == "unapprovable" and turn.events == []
    assert "Name a folder inside it" in folders.unapprovable_line(os.path.expanduser("~"))
    assert not folders.allow(os.path.expanduser("~"), always=True) and folders.saved() == []


@pytest.mark.parametrize("err", [PermissionError(errno.EPERM, "Operation not permitted"),
                                 PermissionError(errno.EACCES, "Permission denied")])
def test_a_macos_refusal_gives_the_plain_message(err):
    assert folders.is_os_denial(err) and not folders.is_os_denial(FileNotFoundError())
    assert folders.denied_line("/Users/demo/Downloads") == (
        "macOS didn't allow access to Downloads; you can allow it in System Settings → Privacy & Security.")


@pytest.mark.parametrize("said,want", [("allow", "allow_once"), ("yes", "allow_once"), ("just this once", "allow_once"),
                                       ("always", "always"), ("yes always", "always"), ("no", "deny"),
                                       ("don't allow", "deny"), ("hmm", "unclear"), ("", "unclear")])
def test_spoken_answers(said, want):
    assert intent.folder_answer(said) == want


def test_unclear_twice_is_dont_allow():
    async def go():
        cid, _ = act.CONFIRMS.open(act.FOLDER_ANSWERS)
        assert act.CONFIRMS.kind(cid) == "folder"
        assert act.CONFIRMS.voice_folder(cid, "unclear") == "again"
        assert act.CONFIRMS.voice_folder(cid, "unclear") == "deny"

    asyncio.run(go())


NODE = r"""
const card = require(process.argv[2]);
function el(tag) {
  return { tag, children: [], listeners: {}, _text: "", attrs: {},
    appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { this.listeners[k] = f; },
    set textContent(v) { this._text = String(v); }, get textContent() { return this._text; },
    set innerHTML(v) { throw new Error("innerHTML"); } };
}
const said = [];
const c = card.build({ createElement: el }, JSON.parse(process.argv[3]), { confirm() {}, cancel() {}, answer(a) { said.push(a); } });
const row = c.el.children[c.el.children.length - 1];
row.children.forEach((b) => b.listeners.click({}));
console.log(JSON.stringify({ labels: row.children.map((b) => b._text), said,
  enter: card.keyAnswer("Enter", "folder"), esc: card.keyAnswer("Escape", "folder") }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_card_has_three_choices_enter_allows_once_esc_refuses(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    ev = {"id": "f1", "kind": "folder", "summary": "Let Oculiz work in Downloads?", "choices": folders.CHOICES}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["labels"] == ["Allow once", "Always", "Don't allow"] and got["said"] == ["allow_once", "always", "deny"]
    assert (got["enter"], got["esc"]) == ("allow_once", "deny")
