"""cloud/oauth.py — the OAuth mediation logic (state tracking, PKCE, the
one-shot ref exchange, error paths). Network calls to the actual provider
token endpoint are faked (FakeAsyncClient below) rather than hitting a real
provider — this tests OUR logic, not Google's or Apple's servers.
"""

import json

import pytest

from backend.oauth_registry import OAuthProvider
from cloud import oauth


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeAsyncClient:
    """Stands in for httpx.AsyncClient — records calls, returns whatever
    the test configured via oauth._fake_responses (a simple queue)."""
    responses: list = []

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **kw):
        return FakeAsyncClient.responses.pop(0)

    async def get(self, url, **kw):
        return FakeAsyncClient.responses.pop(0)


@pytest.fixture(autouse=True)
def isolate_oauth_state(monkeypatch):
    """Every test gets an empty pending/results table and its own fake
    credentials file — no state leaks between tests."""
    monkeypatch.setattr(oauth, "_pending", {})
    monkeypatch.setattr(oauth, "_results", {})
    monkeypatch.setattr(oauth, "httpx", __import__("httpx"))
    monkeypatch.setattr(oauth.httpx, "AsyncClient", FakeAsyncClient)
    FakeAsyncClient.responses = []
    yield


FAKE_PROVIDER = OAuthProvider(
    id="test_provider", label="Test Provider", category="productivity",
    authorize_url="https://example.com/authorize", token_url="https://example.com/token",
    scopes=["read"], pkce=True,
)


@pytest.fixture
def with_fake_managed_provider(monkeypatch):
    monkeypatch.setitem(oauth.ALL_PROVIDERS, "test_provider", FAKE_PROVIDER)
    monkeypatch.setattr(oauth, "_credentials_cache",
                         {"test_provider": {"client_id": "fake-client-id", "client_secret": "fake-secret"}})
    yield
    oauth.ALL_PROVIDERS.pop("test_provider", None)


def test_start_rejects_unmanaged_provider(monkeypatch):
    monkeypatch.setattr(oauth, "_credentials_cache", {})
    monkeypatch.setitem(oauth.ALL_PROVIDERS, "test_provider", FAKE_PROVIDER)
    with pytest.raises(oauth.OAuthNotManaged):
        oauth.start("apps", "test_provider", "http://127.0.0.1:7842/callback")
    oauth.ALL_PROVIDERS.pop("test_provider", None)


def test_start_builds_authorize_url_with_pkce_and_state(with_fake_managed_provider):
    url = oauth.start("apps", "test_provider", "http://127.0.0.1:7842/api/apps/test_provider/callback")
    assert url.startswith("https://example.com/authorize?")
    assert "client_id=fake-client-id" in url
    assert "code_challenge=" in url
    assert "code_challenge_method=S256" in url
    assert len(oauth._pending) == 1
    pending = next(iter(oauth._pending.values()))
    assert pending["desktop_redirect"] == "http://127.0.0.1:7842/api/apps/test_provider/callback"
    assert "code_verifier" in pending


async def test_callback_with_unknown_state_is_a_clean_error(with_fake_managed_provider):
    result = await oauth.handle_callback("apps", "test_provider", "somecode", "unknown-state", "")
    assert result.startswith("about:blank#error=") or "error=" in result


async def test_callback_with_provider_error_redirects_with_error(with_fake_managed_provider):
    oauth.start("apps", "test_provider", "http://127.0.0.1:7842/cb")
    state = next(iter(oauth._pending.keys()))
    result = await oauth.handle_callback("apps", "test_provider", "", state, "access_denied")
    assert result.startswith("http://127.0.0.1:7842/cb?error=")


async def test_successful_apps_callback_produces_a_resolvable_ref(with_fake_managed_provider):
    oauth.start("apps", "test_provider", "http://127.0.0.1:7842/api/apps/test_provider/callback")
    state = next(iter(oauth._pending.keys()))

    FakeAsyncClient.responses = [_FakeResponse(200, {
        "access_token": "tok_abc", "refresh_token": "ref_abc", "expires_in": 3600,
    })]

    redirect = await oauth.handle_callback("apps", "test_provider", "auth-code-123", state, "")
    assert redirect.startswith("http://127.0.0.1:7842/api/apps/test_provider/callback?ref=")
    ref = redirect.split("ref=")[1]

    result = oauth.resolve(ref)
    assert result["tokens"]["access_token"] == "tok_abc"
    assert result["tokens"]["refresh_token"] == "ref_abc"
    assert "identity" not in result  # apps scope never resolves an identity


def test_resolve_is_one_shot(with_fake_managed_provider):
    oauth._results["ref_x"] = {"result": {"tokens": {"access_token": "a"}}, "created_at": __import__("time").time()}
    first = oauth.resolve("ref_x")
    assert first["tokens"]["access_token"] == "a"
    with pytest.raises(oauth.OAuthMediationError):
        oauth.resolve("ref_x")


def test_resolve_unknown_ref_raises(with_fake_managed_provider):
    with pytest.raises(oauth.OAuthMediationError):
        oauth.resolve("never-issued")


async def test_token_exchange_failure_redirects_with_error(with_fake_managed_provider):
    oauth.start("apps", "test_provider", "http://127.0.0.1:7842/cb")
    state = next(iter(oauth._pending.keys()))
    FakeAsyncClient.responses = [_FakeResponse(400, text="invalid_grant")]

    redirect = await oauth.handle_callback("apps", "test_provider", "bad-code", state, "")
    assert redirect.startswith("http://127.0.0.1:7842/cb?error=")


def test_credentials_file_tolerates_a_utf8_bom(tmp_path, monkeypatch):
    # Windows Notepad (and PowerShell's `Out-File -Encoding utf8`) commonly
    # write "UTF-8" with a leading BOM — this must not silently break
    # loading a real user's credentials file. Caught by exactly this test
    # failing before the utf-8-sig fix.
    path = tmp_path / "creds.json"
    path.write_bytes(b"\xef\xbb\xbf" + b'{"google": {"client_id": "abc"}}')
    monkeypatch.setattr(oauth, "_CREDENTIALS_PATH", path)
    monkeypatch.setattr(oauth, "_credentials_cache", None)
    monkeypatch.setitem(oauth.ALL_PROVIDERS, "google", oauth.AUTH_PROVIDERS["google"])
    assert "google" in oauth.managed_providers()
    oauth.reload_credentials()


def test_managed_providers_reflects_credentials_file(monkeypatch):
    monkeypatch.setitem(oauth.ALL_PROVIDERS, "test_provider", FAKE_PROVIDER)
    monkeypatch.setattr(oauth, "_credentials_cache", {
        "test_provider": {"client_id": "x"},
        "not_a_real_provider": {"client_id": "y"},  # not in ALL_PROVIDERS — must be excluded
        "google": {},  # present but no client_id — must be excluded
    })
    assert oauth.managed_providers() == ["test_provider"]
    oauth.ALL_PROVIDERS.pop("test_provider", None)
