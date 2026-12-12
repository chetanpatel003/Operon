"""UIX-A step 6: the router's autopilot rule (only while the setting is on), and the two click-only Settings rows."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import settings
from backend.companion import profiles, router
from backend.companion.autopilot import switches
from backend.companion.autopilot import types as t


def R(text, **kw):
    return router.Request(text=text, **kw)


# (request, the route with the setting ON: "autopilot" or "ask" or the profile the old rules choose)
CLEAR = [
    "find flights from Delhi to Mumbai on the 20th",
    "book a table for two on opentable.com",
    "order a pizza on dominos.com",
    "add the cheapest USB cable to my cart on amazon.in",
    "search amazon for headphones under 2000 and sort by price",
    "reserve a hotel in Goa on booking.com",
    "fill out the application form on example.com",
    "book train tickets from Pune to Delhi",
    "find the cheapest flights to Goa next Friday",
    "Delhi se Mumbai ki flight dhoondo",
    "compare hotel prices in Jaipur on booking.com",
]
ASKS = ["fill in this form with my details", "fill out this form", "submit the form on this page"]
UNCHANGED = [  # Files, Apps, Guide, Look, Query and shortcuts: the same route on or off
    "open youtube", "tidy my downloads", "find the PDF from last week", "open the calculator",
    "how do I fill in this form", "walk me through booking a flight", "how do I book a flight on makemytrip.com",
    "summarise this page", "what is the capital of France", "send an email to Priya", "what's on my screen",
    "undo that", "switch to claude", "rename these screenshots by date", "move my invoices into a folder",
    "where is the search button", "tell me a joke",
]


@pytest.mark.parametrize("text", CLEAR)
def test_clear_web_tasks_route_to_autopilot_when_the_setting_is_on(text):
    r = router.route(R(text, autopilot=True))
    assert r.profile == "autopilot" and r.rule.startswith("words:autopilot") and r.capture is False and not r.ask


@pytest.mark.parametrize("text", ASKS)
def test_an_unclear_one_asks_one_short_question(text):
    r = router.route(R(text, autopilot=True))
    assert r.profile == "none" and r.ask and r.rule == "ask:autopilot_where" and len(r.ask) < 80


@pytest.mark.parametrize("text", CLEAR + ASKS + UNCHANGED)
def test_setting_off_means_nothing_routes_to_autopilot(text):
    off = router.route(R(text))
    assert off.profile != "autopilot"
    # UIX-R R10 (F262): what would be an Autopilot task gets the code's "Autopilot is off" line; the rest as before
    if text in UNCHANGED:
        assert "autopilot" not in off.rule and not off.line
    else:
        assert off.rule == "words:autopilot_off" and off.line == "Autopilot is off. You can turn it on in Settings."
    assert router.route(R(text, autopilot=False)) == off


@pytest.mark.parametrize("text", UNCHANGED)
def test_other_routes_are_unchanged_with_the_setting_on(text):
    assert router.route(R(text, autopilot=True)) == router.route(R(text))


def test_a_request_during_a_walkthrough_or_with_a_look_button_is_never_autopilot():
    for kw in ({"guide_active": True, "guide_goal": "x"}, {"look": True}, {"present": True}, {"continue_guide": True}):
        assert router.route(R("find flights from Delhi to Mumbai", autopilot=True, **kw)).profile != "autopilot"


def test_the_fallback_label_can_never_choose_autopilot():
    from backend.companion import router_fallback
    assert "autopilot" not in router_fallback.LABELS
    assert "autopilot" not in profiles.PROFILES


def test_autopilot_routes_are_at_least_ten_and_all_pass():
    assert len(CLEAR) >= 10 and len(UNCHANGED) >= 10


# -- settings: click-only --------------------------------------------------------------------------------------------
def test_the_generic_settings_save_cannot_set_either_flag():
    assert t.SETTING_KEY == settings.AUTOPILOT_KEY and t.SETTING_KEY not in settings._DEFAULTS
    settings.save({t.SETTING_KEY: True, "autopilot_profile_enabled": True})
    assert settings.autopilot_enabled() is False
    assert settings.load().get("autopilot_profile_enabled") is not True


def test_the_dedicated_setter_can_and_ships_off():
    assert settings.autopilot_enabled() is False
    assert settings.set_autopilot_enabled(True) is True and settings.autopilot_enabled() is True
    assert settings.set_autopilot_enabled(False) is False


def test_only_the_literal_true_turns_it_on(monkeypatch):
    for v in ("true", 1, "yes", [True]):
        settings.save_raw({t.SETTING_KEY: v})
        assert settings.autopilot_enabled() is False


class FakeProfile:
    def __init__(self):
        self.on, self.calls = False, []

    def enabled(self):
        return self.on

    def set_enabled(self, on):
        self.calls.append(on)
        self.on = on


@pytest.fixture
def client():
    from backend.main import app

    c = TestClient(app)  # the suite's conftest adds the fixed launch token
    yield c
    switches.connect_profile(None)


def test_the_routes_set_each_switch(client):
    fake = FakeProfile()
    switches.connect_profile(fake)
    r = client.get("/api/companion/autopilot/settings").json()
    assert r["autopilot"]["on"] is False and r["profile"]["on"] is False and r["profile"]["available"] is True
    r = client.post("/api/companion/autopilot/settings", json={"id": "autopilot", "on": True}).json()
    assert r["ok"] is True and r["autopilot"]["on"] is True and settings.autopilot_enabled()
    r = client.post("/api/companion/autopilot/settings", json={"id": "profile", "on": True}).json()
    assert r["ok"] is True and fake.calls == [True] and r["profile"]["on"] is True


def test_the_profile_row_does_nothing_until_uix_c_is_connected(client):
    switches.connect_profile(None)
    r = client.post("/api/companion/autopilot/settings", json={"id": "profile", "on": True}).json()
    assert r["ok"] is False and r["profile"]["available"] is False


def test_an_unknown_switch_changes_nothing(client):
    r = client.post("/api/companion/autopilot/settings", json={"id": "files", "on": True})
    assert r.status_code == 422 or r.json().get("ok") is False
    assert settings.autopilot_enabled() is False


def test_the_settings_routes_need_the_settings_window_key(client, monkeypatch):
    from backend import security
    monkeypatch.setattr(security, "settings_key", lambda: "k" * 32)
    assert client.get("/api/companion/autopilot/settings").status_code == 403
    assert client.post("/api/companion/autopilot/settings", json={"id": "autopilot", "on": True}).status_code == 403
    assert settings.autopilot_enabled() is False
    ok = client.post("/api/companion/autopilot/settings", json={"id": "autopilot", "on": True},
                     headers={security.SETTINGS_KEY_HEADER: "k" * 32})
    assert ok.status_code == 200 and settings.autopilot_enabled() is True


def test_every_other_route_that_could_write_settings_cannot_set_the_flag(client):
    r = client.post("/api/companion/settings", json={t.SETTING_KEY: True, "autopilot_profile_enabled": True})
    assert r.status_code == 200
    assert "autopilot" not in str(r.json()).lower()
    assert settings.autopilot_enabled() is False


def test_the_settings_page_has_both_rows_and_no_inline_script():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "frontend"
    assert 'id="cmpAutopilot"' in (root / "index.html").read_text(encoding="utf-8")
    js = (root / "app.js").read_text(encoding="utf-8")
    assert "loadAutopilot();" in js and "/api/companion/autopilot/settings" in js and "autopilot_enabled" not in js
