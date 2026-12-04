"""Oculiz AI sign-in: a 401 signs this PC out only when a second look at
/ai/status agrees, every automatic sign-out is logged (never the token), and
a profile save can't bring back an account that was signed out meanwhile.
Offline: an in-memory keychain, a temporary data dir, a stand-in server."""

from __future__ import annotations

import asyncio

import pytest

from backend import oculiz_account as oa
from backend import settings as app_settings

TOKEN = "ocz_test_token_never_logged"


@pytest.fixture
def account(monkeypatch, tmp_path):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    store: dict = {}
    monkeypatch.setattr(oa.keyring, "get_password", lambda s, n: store.get((s, n)))
    monkeypatch.setattr(oa.keyring, "set_password", lambda s, n, v: store.__setitem__((s, n), v))
    monkeypatch.setattr(oa.keyring, "delete_password", lambda s, n: store.pop((s, n), None))
    real_sleep = asyncio.sleep
    monkeypatch.setattr(oa.asyncio, "sleep", lambda s: real_sleep(0))
    store[(oa.SERVICE, oa.TOKEN_NAME)] = TOKEN
    app_settings.save_raw({"oculiz_account": {"email": "demo@example.com", "name": "Demo", "plan": "max"}})
    oa._status_cache = None
    return store, tmp_path


async def _yes(*a, **kw):
    return True


def _server(monkeypatch, gone: bool, why: str):
    async def says(token):
        assert token == TOKEN
        return gone, why
    monkeypatch.setattr(oa, "_server_says_signed_out", says)


def test_a_401_the_server_confirms_signs_out_and_is_logged(account, monkeypatch):
    store, tmp = account
    _server(monkeypatch, True, "401 Your Oculiz sign-in expired.")
    assert asyncio.run(oa.on_unauthorized("/ai/v1/chat/completions", "expired")) is True
    assert not oa.signed_in() and (oa.SERVICE, oa.TOKEN_NAME) not in store
    log = (tmp / "account.log").read_text()
    assert "401 from /ai/v1/chat/completions" in log and "signed out on this PC" in log
    assert TOKEN not in log


def test_a_401_the_server_doesnt_confirm_keeps_the_sign_in(account, monkeypatch):
    store, tmp = account
    _server(monkeypatch, False, "200")
    assert asyncio.run(oa.on_unauthorized("/ai/status", "expired")) is False
    assert oa.signed_in() and store[(oa.SERVICE, oa.TOKEN_NAME)] == TOKEN
    assert "kept the sign-in" in (tmp / "account.log").read_text()


def test_network_trouble_on_the_second_look_keeps_the_sign_in(account, monkeypatch):
    _server(monkeypatch, False, "check failed: ConnectError")
    assert asyncio.run(oa.on_unauthorized("/ai/status")) is False and oa.signed_in()


def test_a_new_sign_in_during_the_wait_is_kept(account, monkeypatch):
    store, tmp = account

    async def new_sign_in(_):
        store[(oa.SERVICE, oa.TOKEN_NAME)] = "ocz_newer"
    monkeypatch.setattr(oa.asyncio, "sleep", new_sign_in)
    assert asyncio.run(oa.on_unauthorized("/ai/status")) is False
    assert store[(oa.SERVICE, oa.TOKEN_NAME)] == "ocz_newer"


def test_a_profile_save_doesnt_bring_back_a_signed_out_account(account, monkeypatch):
    async def post_then_signed_out(path, body, **kw):
        oa.sign_out_local()  # a confirmed 401 elsewhere, while this save waited
        raise oa.AccountError("Your Oculiz sign-in expired.", 401)
    monkeypatch.setattr(oa, "_post", post_then_signed_out)
    monkeypatch.setattr(oa, "ensure_guest", _yes)
    asyncio.run(oa.save_profile({"use": "work"}))
    assert not oa._profile()  # still signed out: no email, no plan


def test_another_account_signing_in_during_a_save_never_gets_the_old_profile(account, monkeypatch):
    async def post_then_other_account(path, body, **kw):
        # Someone else signs in on this PC while this save waits on the server.
        app_settings.save_raw({"oculiz_account": {"email": "other@example.com", "name": "Other", "plan": "free",
                                                  "profile": {"use": "study"}}})
        raise oa.AccountError("Your Oculiz sign-in expired.", 401)
    monkeypatch.setattr(oa, "_post", post_then_other_account)
    monkeypatch.setattr(oa, "ensure_guest", _yes)
    asyncio.run(oa.save_profile({"use": "work"}))
    now = oa._profile()
    assert now["email"] == "other@example.com" and now["profile"] == {"use": "study"}


def test_a_profile_save_with_no_account_yet_is_kept(account, monkeypatch):
    app_settings.save_raw({"oculiz_account": None})

    async def ok(path, body, **kw):
        return {"profile": {"use": "work"}}
    monkeypatch.setattr(oa, "_post", ok)
    monkeypatch.setattr(oa, "ensure_guest", _yes)
    asyncio.run(oa.save_profile({"use": "work"}))
    assert oa._profile() == {"profile": {"use": "work"}}


def test_a_profile_save_still_works_when_signed_in(account, monkeypatch):
    async def ok(path, body, **kw):
        return {"profile": {"use": "work"}}
    monkeypatch.setattr(oa, "_post", ok)
    monkeypatch.setattr(oa, "ensure_guest", _yes)
    asyncio.run(oa.save_profile({"use": "work"}))
    assert oa._profile()["plan"] == "max" and oa._profile()["profile"] == {"use": "work"}


def test_a_google_sign_in_refreshes_the_list_of_connected_ais(account, monkeypatch):
    """The sign-in lands on a GET, which main.py's refresh hook doesn't see."""
    from backend import capability_registry

    dropped = []
    monkeypatch.setattr(capability_registry, "invalidate_connected", lambda: dropped.append(True))

    class Resp:
        status_code, content = 200, b"x"

        def json(self):
            return {"token": "ocz_new", "email": "demo@example.com", "name": "Demo", "plan": "max"}

    class Client:
        def __init__(self, **kw): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, json=None): return Resp()
    monkeypatch.setattr(oa.httpx, "AsyncClient", Client)
    asyncio.run(oa.resolve("ref"))
    assert dropped and oa.get_token() == "ocz_new"

