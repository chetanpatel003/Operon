"""UIX-Z Z2: the profile switch is connected at startup; both Settings rows stay click-only.

"Let Oculiz do tasks on screen" (autopilot_enabled) and "Let Oculiz fill forms from my saved details"
(profile_data's switch) change only through their Settings-window route; a generic settings save drops both keys.
Connecting the switch at startup reads no profile and turns nothing on."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import settings
from backend.companion.autopilot import profile_data, switches


@pytest.fixture
def client():
    from backend.main import app

    switches.connect_profile(None)
    yield TestClient(app)
    switches.connect_profile(None)


def test_the_profile_switch_is_connected_at_startup():
    from backend import main

    assert main._connect_autopilot_profile in main.app.router.on_startup
    switches.connect_profile(None)
    main._connect_autopilot_profile()
    try:
        assert switches.profile_connected() and switches._profile is profile_data
        assert switches.profile_enabled() is False  # connected, still off
        assert not profile_data.path().exists()  # nothing read or written
    finally:
        switches.connect_profile(None)


def test_the_profile_row_works_once_connected(client):
    from backend import main

    main._connect_autopilot_profile()
    r = client.get("/api/companion/autopilot/settings").json()
    assert r["profile"]["available"] is True and r["profile"]["on"] is False
    r = client.post("/api/companion/autopilot/settings", json={"id": "profile", "on": True}).json()
    assert r["ok"] is True and r["profile"]["on"] is True and profile_data.enabled() is True
    r = client.post("/api/companion/autopilot/settings", json={"id": "profile", "on": False}).json()
    assert r["ok"] is True and profile_data.enabled() is False
    assert not profile_data.path().exists()  # the switch is a setting; the profile's values are never touched


def test_a_generic_settings_save_drops_both_keys(client):
    from backend import main

    main._connect_autopilot_profile()
    keys = {settings.AUTOPILOT_KEY: True, profile_data.SWITCH_KEY: True}
    settings.save(dict(keys))
    r = client.post("/api/companion/settings", json=dict(keys))
    assert r.status_code == 200
    assert settings.autopilot_enabled() is False and profile_data.enabled() is False
    assert settings.AUTOPILOT_KEY not in settings._DEFAULTS and profile_data.SWITCH_KEY not in settings._DEFAULTS
