"""The router (router.py, rules in router_rules.py): one lead profile per
request, and whether the screen is captured. Pure functions, offline; the
end-to-end tests use the Replay fixture, which isolates the data dir first."""

from __future__ import annotations

import math

import pytest

from backend.companion import router
from companion_replay import Replay

R = router.Request

# Ten example requests and the lead profile each should get (and whether it looks).
EXAMPLES = [
    (R(text="who wrote Hamlet?"), "query", False),
    (R(text="what's the capital of Australia?"), "query", False),
    (R(text="what's on my screen?"), "look", True),
    (R(text="explain this chart"), "look", True),
    (R(text="walk me through switching to dark mode"), "guide", True),
    (R(text="how do I make a new folder here"), "guide", True),
    (R(text="summarise this page", present=True), "look", True),            # Present: Look, never Guide
    (R(text="walk me through this form", present=True), "look", True),
    (R(text="", continue_guide=True, guide_active=True), "guide", True),   # the user clicked a step
    (R(text="Run my skill: Close without saving", skill_start=True, skill=True), "guide", True),
    (R(text="and the other one?", has_history=True, since_look_s=30), "look", True),   # follow-up after a look
    (R(text="and the other one?", has_history=True, since_look_s=600), "query", False),
    (R(text="what's the weather like", look=True), "look", True),          # "Look at my screen" pressed
]


@pytest.mark.parametrize("req,profile,capture", EXAMPLES, ids=[e[0].text or "continue" for e in EXAMPLES])
def test_each_request_gets_its_lead_profile(req, profile, capture):
    r = router.route(req)
    assert (r.profile, r.capture) == (profile, capture), r
    assert r.rule and not r.ask


def test_a_finished_skill_stays_guide_but_doesnt_look():
    r = router.route(R(text="", continue_guide=True, skill=True, skill_finished=True))
    assert (r.profile, r.capture, r.capture_rule) == ("guide", False, "none:skill_finished")


def test_a_vague_request_with_nothing_to_go_on_asks_one_question():
    r = router.route(R(text="do it for me"))
    assert r.profile == "none" and not r.capture and r.rule == "ask:vague"
    assert "your screen" in r.ask
    # The same words with a conversation or a walkthrough going on don't ask.
    assert router.route(R(text="do it for me", has_history=True)).profile == "query"
    assert router.route(R(text="do it for me", guide_active=True)).profile == "guide"


def test_yes_answers_the_question_and_looks_at_the_earlier_request():
    r = router.route(R(text="yes", pending_look="do it for me"))
    assert (r.profile, r.capture, r.capture_rule, r.text) == ("look", True, "yes_to_look", "do it for me")
    # Without a pending question, "yes" is an ordinary (Query) request.
    assert router.route(R(text="yes")).profile == "query"


@pytest.mark.parametrize("text,voice,name", [
    ("switch to Claude", False, "model_switch"),
    ("okay thanks", True, "bye"),
    ("watch me do this", False, "teach"),
    ("run my invoice skill", False, "skill"),
])
def test_shortcuts_are_routed_around(text, voice, name):
    assert router.shortcut(R(text=text, voice=voice)).name == name


def test_shortcuts_keep_todays_guards():
    assert router.shortcut(R(text="okay thanks", voice=False)) is None        # bye is voice only
    assert router.shortcut(R(text="watch me", present=True)) is None          # no teaching in Present
    assert router.shortcut(R(text="switch to Claude", continue_guide=True)) is None
    # After a model switch, its remaining words are checked against the shortcuts after it.
    assert router.shortcut(R(text="okay thanks", voice=True), after="model_switch").name == "bye"
    sc = router.shortcut(R(text="switch to Claude", voice=True), after="model_switch")
    assert sc is None  # the model switch itself isn't matched twice
    sc = router.shortcut(R(text="okay thanks", voice=True), after="bye")
    assert sc is None


# -- end to end: the trace records stage 1 --------------------------------------------
@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_the_trace_records_the_routers_choice(replay):
    q = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    assert q.trace["router"] == {"stage": 1, "profile": "query", "capture": False, "rule": "no_screen_rule",
                                 "capture_rule": "none"}
    snap = replay.fixture("browser-form")
    r = replay.run(snap, "walk me through filling in this form", 'say("Start with the email box.")')
    assert r.trace["router"] == {"stage": 1, "profile": "guide", "capture": True, "rule": "words:wants_guide",
                                 "capture_rule": "words:needs_screen"}


def test_asking_then_yes_looks_at_the_first_request(replay):
    snap = replay.fixture("dialog")
    asked = replay.run(snap, "do it for me", 'say("never said")')
    assert not asked.calls and replay.captures == 0
    assert asked.trace["path"] == "ask" and asked.trace["router"]["rule"] == "ask:vague"
    assert "your screen" in asked.first("line")["text"]
    yes = replay.run(snap, "yes", lambda prompt: 'say("Looking.")')
    assert replay.captures == 1 and yes.calls[0]["messages"][-1]["content"].endswith("User: do it for me")
    assert yes.trace["router"]["capture_rule"] == "yes_to_look" and yes.trace["profile"] == "look"


def test_a_shortcut_is_traced_as_one(replay):
    r = replay.run(None, "switch to Oculiz", 'say("never said")')
    assert not r.calls and r.trace["path"] == "model_switch"
    assert r.trace["router"]["rule"] == "shortcut:model_switch"


def test_the_turn_route_goes_through_handle(monkeypatch, tmp_path):
    """POST /api/companion/turn builds one TurnInput and hands it to session.handle."""
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.companion import routes, session

    got = []

    async def fake_handle(inp):
        got.append(inp)
        yield {"type": "end"}

    monkeypatch.setattr(session, "handle", fake_handle)
    app = FastAPI()
    app.include_router(routes.router)
    r = TestClient(app).post("/api/companion/turn", json={"continue_guide": True, "do_it": True, "scrolled": True})
    assert r.status_code == 200 and '"end"' in r.text
    assert len(got) == 1 and isinstance(got[0], session.TurnInput)
    assert got[0].do_it and got[0].continue_guide and got[0].clicked == {"scrolled": True}
