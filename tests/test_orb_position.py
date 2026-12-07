"""The orb stays on the display it was dropped on.

The config route read the displays through a module it no longer imported; the
error was swallowed and every saved position came back as "no position".
"""

import pytest
from fastapi.testclient import TestClient

from backend import settings as app_settings
from backend.companion import platform
from backend.main import app

SAVED = {"display": 1, "fx": 0.875, "fy": 0.277}


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    app_settings.save_raw({"orb_position": SAVED})

    def with_displays(count):
        fake = type("P", (), {"displays": lambda self: [object()] * count})()
        monkeypatch.setattr(platform, "get", lambda: fake)
        return TestClient(app).get("/api/companion/config").json()["orb"]["position"]

    return with_displays


def test_a_position_on_the_second_display_is_kept(config):
    assert config(2) == SAVED


def test_a_position_on_an_unplugged_display_is_dropped(config):
    assert config(1) is None
