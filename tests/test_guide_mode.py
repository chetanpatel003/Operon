"""Guide mode: screen-aware typed chat (docs/superpowers/specs/2026-11-05-screen-guided-chat-design.md).

Every message sent while sharing carries one fresh screenshot; answers are
short, screen-grounded steps; nothing about the screen is captured in the
background or written to disk.
"""

import pytest
from fastapi.testclient import TestClient

from backend import capability_registry as registry
from backend import conversations, live, main, router, screen
from backend.main import app
from backend.models import AppContext, QueryRequest
from tests.test_router_openrouter import openrouter_only  # noqa: F401  (fixture)

client = TestClient(app)


# --- capture endpoints -------------------------------------------------------

def test_screen_status_reports_missing_permission(monkeypatch):
    monkeypatch.setattr(screen, "capture_permitted", lambda: False)

    body = client.get("/api/screen/status").json()

    assert body == {"permitted": False, "help": screen.PERMISSION_HELP}


def test_screen_status_when_permitted(monkeypatch):
    monkeypatch.setattr(screen, "capture_permitted", lambda: True)

    assert client.get("/api/screen/status").json() == {"permitted": True, "help": None}


def test_capture_endpoint_returns_image_and_label(monkeypatch):
    monkeypatch.setattr(screen, "capture_permitted", lambda: True)
    monkeypatch.setattr(screen, "capture_for_guide", lambda: ("aGVsbG8=", "Numbers"))

    body = client.post("/api/screen/capture").json()

    assert body == {"ok": True, "image_b64": "aGVsbG8=", "label": "Numbers"}


def test_capture_endpoint_explains_missing_permission(monkeypatch):
    monkeypatch.setattr(screen, "capture_permitted", lambda: False)

    body = client.post("/api/screen/capture").json()

    assert body == {"ok": False, "error": screen.PERMISSION_HELP}


def test_capture_endpoint_reports_a_failed_grab(monkeypatch):
    monkeypatch.setattr(screen, "capture_permitted", lambda: True)
    monkeypatch.setattr(screen, "capture_for_guide", lambda: (None, ""))

    body = client.post("/api/screen/capture").json()

    assert body["ok"] is False
    assert "couldn't capture your screen" in body["error"].lower()


def test_capture_endpoint_never_starts_the_background_loop(monkeypatch):
    def boom():
        raise AssertionError("Guide mode must not start live.session")
    monkeypatch.setattr(live.session, "start", boom)
    monkeypatch.setattr(screen, "capture_permitted", lambda: True)
    monkeypatch.setattr(screen, "capture_for_guide", lambda: ("aGVsbG8=", ""))

    async def fake_route(request, fast=False):
        return main.RouteDecision(tool="openrouter", model="free/vl", reason="test", source="rule_based",
                                  connected_tools=["openrouter"], needs_image=True)
    monkeypatch.setattr(main.router_engine, "route", fake_route)
    monkeypatch.setattr(main.logs, "append", lambda entry: None)

    client.post("/api/screen/capture")
    client.post("/api/query", json={
        "transcript": "how do I add a column?", "guide_mode": True, "dry_run": True,
        "attached_images_b64": ["aGVsbG8="], "image_labels": ["now: Numbers"],
    })

    assert live.session.running is False


# --- prompt ------------------------------------------------------------------

def _guide_request(**overrides):
    fields = dict(
        transcript="how do I make a pivot table?", guide_mode=True,
        attached_images_b64=["aGVsbG8="], image_labels=["now: Excel"],
    )
    fields.update(overrides)
    return QueryRequest(**fields)


def test_guide_prompt_includes_guidance_instructions_and_label():
    prompt = main._compose_prompt(_guide_request())

    assert main.GUIDE_INSTRUCTIONS in prompt
    assert "now: Excel" in prompt
    assert prompt.rstrip().endswith("how do I make a pivot table?")


def test_non_guide_prompt_has_no_guidance_instructions():
    prompt = main._compose_prompt(_guide_request(guide_mode=False))

    assert main.GUIDE_INSTRUCTIONS not in prompt


def test_guide_instructions_say_oculiz_never_acts():
    text = main.GUIDE_INSTRUCTIONS.lower()
    assert "cannot click" in text or "can't click" in text
    assert "1-3" in text or "1–3" in text


def test_guide_without_a_screenshot_still_gets_instructions():
    prompt = main._compose_prompt(_guide_request(attached_images_b64=None, image_labels=None))

    assert main.GUIDE_INSTRUCTIONS in prompt


# --- routing -----------------------------------------------------------------

async def test_guide_mode_prefers_openrouter_free_vision_model(openrouter_only, monkeypatch):  # noqa: F811
    from tests.test_openrouter_first import _with_free_vl
    _with_free_vl(monkeypatch)

    async def connected():
        return ["claude", "openrouter"]
    monkeypatch.setattr(registry, "connected_tools", connected)

    decision = await router.route(_guide_request())

    assert decision.tool == "openrouter"
    assert decision.model == "free/vl:free"
    assert decision.needs_image is True


async def test_guide_mode_respects_manual_override(openrouter_only, monkeypatch):  # noqa: F811
    async def connected():
        return ["claude", "openrouter"]
    monkeypatch.setattr(registry, "connected_tools", connected)

    decision = await router.route(_guide_request(user_override_tool="claude"))

    assert decision.tool == "claude"
    assert decision.source == "manual_override"


# --- storage -----------------------------------------------------------------

def test_saved_conversation_keeps_marker_but_never_image_data(tmp_path, monkeypatch):
    monkeypatch.setattr(conversations, "CONVERSATIONS_DIR", tmp_path)

    client.put("/api/conversations/abc123", json={"messages": [
        {"role": "user", "text": "is this right?", "screen_attached": True, "image": "data:image/jpeg;base64,AAAA"},
        {"role": "assistant", "text": "Yes, now click Insert."},
    ]})

    saved = conversations.get("abc123")
    assert saved["messages"][0]["screen_attached"] is True
    assert "image" not in saved["messages"][0]
    assert "AAAA" not in (tmp_path / "abc123.json").read_text()


def test_routing_log_context_types_mark_an_attached_screen():
    req = _guide_request(context=AppContext(app="Excel"))

    assert main._context_types(req) == ["app", "screen"]
    assert main._context_types(QueryRequest(transcript="hi")) == []


def test_guide_message_warns_when_no_connected_tool_can_see(monkeypatch):
    """Only text-only tools connected: the screenshot can't be used, and the
    user must be told so rather than get a confident answer about a screen
    the model never saw."""
    async def fake_route(request, fast=False):
        return main.RouteDecision(tool="perplexity", model="sonar", reason="test", source="rule_based",
                                  connected_tools=["perplexity"])
    monkeypatch.setattr(main.router_engine, "route", fake_route)
    monkeypatch.setattr(main.logs, "append", lambda entry: None)

    class FakeClient:
        async def complete(self, model, messages, images_b64=None):
            assert images_b64 is None
            yield "answer"
    monkeypatch.setattr(main, "get_client", lambda tool: FakeClient())

    body = client.post("/api/query", json={
        "transcript": "is this right?", "guide_mode": True,
        "attached_images_b64": ["aGVsbG8="], "image_labels": ["now: Excel"],
    }).text

    assert "event: notice" in body
    assert "can see images" in body
    assert "OpenRouter" in body


def test_status_asks_macos_for_permission_when_it_is_missing(monkeypatch):
    """Preflight alone never adds the app to System Settings' Screen
    Recording list — only a request does. After the bundle-ID change the app
    had never requested, so the user could only toggle the old entry and
    Oculiz stayed "not permitted" forever."""
    asked = []
    monkeypatch.setattr(screen, "capture_permitted", lambda: False)
    monkeypatch.setattr(screen, "request_permission", lambda: asked.append(True) or False)

    client.get("/api/screen/status")

    assert asked == [True]


def test_status_does_not_ask_when_already_permitted(monkeypatch):
    asked = []
    monkeypatch.setattr(screen, "capture_permitted", lambda: True)
    monkeypatch.setattr(screen, "request_permission", lambda: asked.append(True) or True)

    client.get("/api/screen/status")

    assert asked == []
