"""F74 (phase 7.3): in a v1 build (Oculiz AI only) the answer card holds no
model names and no "Route to" text: no model picker, the label is "Oculiz
AI", and follow-up chips are only about the content. Offline."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend import edition
from backend.companion import routes
from companion_replay import Replay

ROOT = Path(__file__).resolve().parents[1]
MODEL_NAMES = re.compile(r"gemini|claude|gpt|llama|mistral|openrouter|flash|route to", re.I)
CHIPS = 'say("Here it is.")\nnext(["Route to the best model", "Export as PDF", "Switch to dark mode"])'


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def card(events):
    """What the overlay gets: each event through the route's boundary."""
    return [routes._out(e) for e in events]


def test_a_v1_answer_card_holds_no_model_names_and_no_route_to(replay, monkeypatch):
    monkeypatch.setattr(edition, "OWN_AI_KEYS", False)
    r = replay.run(None, "what is a PDF", CHIPS)
    got = card(r.events)
    [nxt] = [e for e in got if e.get("type") == "next"]
    assert nxt["items"] == ["Export as PDF", "Switch to dark mode"]  # content follow-ups only
    for e in got:
        if e.get("type") in ("model", "status", "next"):
            assert not MODEL_NAMES.search(json.dumps(e)), e
    assert all(e["label"] == "Oculiz AI" for e in got if e.get("type") == "model")


def test_with_own_keys_the_chips_and_model_are_as_before(replay, monkeypatch):
    monkeypatch.setattr(edition, "OWN_AI_KEYS", True)
    r = replay.run(None, "what is a PDF", CHIPS)
    [nxt] = [e for e in card(r.events) if e.get("type") == "next"]
    assert len(nxt["items"]) == 3


@pytest.mark.parametrize("text,offers", [
    ("Route to the best model", True), ("Use a smarter AI", True), ("Ask Gemini instead", True),
    ("Which AI is best?", True), ("Connect your AI", True),
    ("Export as PDF", False), ("Switch to dark mode", False), ("What does Share do?", False),
])
def test_what_counts_as_a_model_choice(text, offers):
    assert edition.offers_a_model_choice(text) is offers


def test_the_overlay_shows_no_model_picker_in_v1():
    html = (ROOT / "frontend" / "companion.html").read_text(encoding="utf-8")
    assert 'class="bact bmodel hidden" data-bact="model"' in html  # hidden until a build with own keys says so
    assert 'class="pmodel hidden" data-pact="model"' in html
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert "let v1Build = true;" in js
    assert 'if (v1Build) { text = "Oculiz AI"; tool = ""; model = ""; }' in js
    assert "if (v1Build) return; // F74: no model picker in v1" in js
    assert "loadEdition();\n  refreshModelLabel();" in js
