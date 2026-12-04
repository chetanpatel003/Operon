"""What the companion says when no AI can answer (phase 1 message fixes):
signed out of Oculiz, or nothing connected, and "switch to auto" never
claims it switched when nothing can answer. Offline: an in-memory keychain
and a temporary data dir."""

from __future__ import annotations

import asyncio

import pytest

from backend import oculiz_account as oa
from backend import settings as app_settings
from backend.companion import brain


@pytest.fixture
def account(monkeypatch, tmp_path):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    store: dict = {(oa.SERVICE, oa.TOKEN_NAME): "ocz_test"}
    monkeypatch.setattr(oa.keyring, "get_password", lambda s, n: store.get((s, n)))
    app_settings.save_raw({"oculiz_account": {"email": "demo@example.com", "name": "Demo", "plan": "max"}})
    return store


def test_the_no_ai_message_says_signed_out_when_it_is(account):
    store = account
    assert brain.no_model_message() == brain.NO_AI
    store.clear()
    assert brain.no_model_message() == brain.SIGNED_OUT


def test_switching_with_nothing_connected_doesnt_claim_it_switched(monkeypatch, tmp_path):
    """"switch to auto" with no AI that can answer: say why, not "switched to Oculiz AI"."""
    import backend.companion.session as s
    from companion_replay import Replay

    replay = Replay(monkeypatch, tmp_path)  # isolates the data dir, fakes speech and the screen
    replay._install_blind()

    async def nothing(choice="auto"):
        raise brain.NoModel("no AI")
    monkeypatch.setattr(brain, "resolve", nothing)
    monkeypatch.setattr(oa, "signed_in", lambda: False)

    async def go():
        return [e async for e in s.run_turn(text="switch to auto", voice=False, monitor=None, cursor=None)]
    lines = [e["text"] for e in asyncio.run(go()) if e.get("type") == "line"]
    assert lines == [brain.SIGNED_OUT]
