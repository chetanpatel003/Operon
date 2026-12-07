"""Step (g): OCULIZ_TEST_NO_KEYCHAIN=1 keeps a test server's secrets in
memory (the release smoke check), but only with the fake brain on; alone it
is ignored with a warning. No release path ever sets it."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import keyring
import pytest

from backend import keychain_vault as kv

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def restore_keyring():
    before = keyring.get_keyring()
    yield
    keyring.set_keyring(before)


def test_with_the_fake_brain_secrets_stay_in_memory(monkeypatch, restore_keyring):
    monkeypatch.setenv(kv.TEST_SWITCH, "1")
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    kv.install()
    ring = keyring.get_keyring()
    assert isinstance(ring, kv.MemoryKeyring)
    keyring.set_password("oculiz", "k", "v")
    assert keyring.get_password("oculiz", "k") == "v" and ring._data
    kv.install()  # idempotent: the same store
    assert keyring.get_keyring() is ring


@pytest.mark.parametrize("brain", [None, "0"])
def test_without_the_fake_brain_it_is_ignored_with_a_warning(monkeypatch, restore_keyring, caplog, brain):
    monkeypatch.setenv(kv.TEST_SWITCH, "1")
    if brain is None:
        monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    else:
        monkeypatch.setenv("OCULIZ_FAKE_BRAIN", brain)
    sentinel = kv.MemoryKeyring.__new__(type("Real", (kv.MemoryKeyring,), {}))  # stands in for the OS keyring
    sentinel.__init__()
    keyring.set_keyring(sentinel)
    with caplog.at_level(logging.WARNING, logger="oculiz.keychain"):
        assert kv._test_no_keychain() is False
        kv.install()
    assert "ignored, using the keychain" in caplog.text
    assert type(keyring.get_keyring()) is not kv.MemoryKeyring  # the keychain path, as normal


def test_no_release_path_sets_it():
    """Only the vault (which reads it) and tests may name the switch; never
    build_mac.sh, build_exe.ps1, run.sh, run.ps1, the shell, the frontend,
    CI workflows or the PyInstaller spec."""
    out = subprocess.run(["git", "grep", "-l", kv.TEST_SWITCH, "--", ".", ":!tests/", ":!*.md"],
                         cwd=ROOT, capture_output=True, text=True)
    # scripts/idle_cost.py (F30) starts its own test backend with the fake brain: a test tool, not a release path.
    assert set(out.stdout.split()) <= {"backend/keychain_vault.py", "scripts/idle_cost.py"}
    assert "backend/keychain_vault.py" in out.stdout.split()
    for f in ["build_mac.sh", "build_exe.ps1", "run.sh", "run.ps1", "run_server.py", "oculiz-backend.spec"]:
        p = ROOT / f
        if p.exists():
            assert kv.TEST_SWITCH not in p.read_text(encoding="utf-8", errors="ignore"), f
