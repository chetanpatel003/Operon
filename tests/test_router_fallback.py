"""F31: when no word rule can place a request, one light-model call gives a
label (query, look, guide, new_task, aside): 64 output tokens and 2 s at
most. A timeout or junk keeps today's default; the trace records rule
"model:fallback" with the label and latency. Clear cases never call it. The
fallback never sets a model cooldown and never eats into the main call's
first-token window (F20). Offline; the replay isolates the data dir first."""

from __future__ import annotations

import asyncio
import time

import pytest

from backend.companion import brain, router, router_fallback, session
from backend.companion.router import Request
from companion_replay import Replay

SAY = 'say("Okay.")'


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_parse_takes_one_label_and_nothing_else():
    assert router_fallback.parse("look") == "look"
    assert router_fallback.parse("  Guide.\n") == "guide"
    assert router_fallback.parse("new task") == "new_task" and router_fallback.parse("NEW_TASK") == "new_task"
    for junk in ("", "banana", "I think look", "lookup", "{}"):
        assert router_fallback.parse(junk) is None


FIVE = [
    ("why won't it save", "look", "look", True),
    ("is my wifi on", "look", "look", True),
    ("set up two factor on my account", "guide", "guide", True),
    ("the export keeps failing", "query", "query", False),
    ("can you fix the formatting", "guide", "guide", True),
]


@pytest.mark.parametrize("text,label,profile,capture", FIVE)
def test_the_rules_cant_place_these(text, label, profile, capture):
    rt = router.route(Request(text=text))
    assert rt.rule == "no_screen_rule" and router.wants_fallback(Request(text=text), rt) == "default"


@pytest.mark.parametrize("text,label,profile,capture", FIVE)
def test_five_phrasings_route_by_the_fallbacks_label(replay, text, label, profile, capture):
    replay.fallback_label = label
    snap = replay.fixture("finder")
    r = replay.run(snap, text, SAY)
    rt = r.trace["router"]
    assert replay.fallback_calls == [text]
    assert rt["rule"] == "model:fallback" and rt["profile"] == profile and rt["capture"] is capture
    assert rt["fallback"]["label"] == label and rt["fallback"]["outcome"] == "label"
    assert isinstance(rt["fallback"]["latency_ms"], int)
    assert (replay.captures > 0) is capture


@pytest.mark.parametrize("text", ["open youtube", "walk me through dark mode", "hi", "who wrote Hamlet?", "thanks!"])
def test_clear_cases_make_no_fallback_call(replay, monkeypatch, text):
    replay.fallback_label = "look"
    opened = []
    monkeypatch.setattr(session.HOST, "open_url", lambda url: opened.append(url))
    replay.run(replay.fixture("finder"), text, SAY)
    assert replay.fallback_calls == []


def test_junk_keeps_todays_default(replay):
    replay.fallback_label = "Sure! I think the user wants"  # not a label
    r = replay.run(replay.fixture("finder"), "why won't it save", SAY)
    rt = r.trace["router"]
    assert replay.fallback_calls == ["why won't it save"]
    assert rt["rule"] == "no_screen_rule" and rt["profile"] == "query" and rt["fallback"]["outcome"] == "junk"
    assert replay.captures == 0


def _hanging_client(delay: float, chunks=("look",), sink=None):
    class Client:
        async def complete(self, model, messages, system=None, image_b64=None, images_b64=None, max_tokens=None):
            if sink is not None:
                sink.append(max_tokens)
            await asyncio.sleep(delay)
            for c in chunks:
                yield c

    return Client()


@pytest.fixture
def light(monkeypatch):
    """The real classify() with a stand-in light model and client."""
    from backend import clients

    state = {"client": _hanging_client(0)}

    async def light_model():
        return ("openrouter", "light-model")

    monkeypatch.setattr(router_fallback, "_light_model", light_model)
    monkeypatch.setattr(clients, "get_client", lambda tool: state["client"])
    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    return state


def test_a_timeout_keeps_the_default_and_sets_no_cooldown(light, monkeypatch, tmp_path):
    from companion_replay import isolate_data_dir

    isolate_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(router_fallback, "TIMEOUT_S", 0.1)
    light["client"] = _hanging_client(5.0)
    before = dict(brain._cooldown)
    t0 = time.perf_counter()
    res = asyncio.run(router_fallback.classify("why won't it save"))
    assert res["label"] is None and res["outcome"] == "timeout" and time.perf_counter() - t0 < 1.0
    assert brain._cooldown == before and brain._usable("openrouter", "light-model")
    req = Request(text="why won't it save")
    assert router.with_label(req, router.route(req), res["label"], "default").rule == "no_screen_rule"


def test_an_error_sets_no_cooldown(light, monkeypatch, tmp_path):
    from companion_replay import isolate_data_dir

    isolate_data_dir(monkeypatch, tmp_path)

    class Broken:
        async def complete(self, *a, **k):
            raise RuntimeError("503 overloaded")
            yield ""  # pragma: no cover

    light["client"] = Broken()
    before = dict(brain._cooldown)
    res = asyncio.run(router_fallback.classify("why won't it save"))
    assert res["outcome"] == "error" and res["label"] is None and brain._cooldown == before


def test_a_timeout_in_a_real_turn_keeps_the_default(replay, monkeypatch):
    async def slow(text, walkthrough):
        await asyncio.sleep(5)

    monkeypatch.setattr(router_fallback, "_ask", slow)
    monkeypatch.setattr(router_fallback, "TIMEOUT_S", 0.05)
    replay.fallback_label = "look"
    r = replay.run(replay.fixture("finder"), "why won't it save", SAY)
    rt = r.trace["router"]
    assert rt["rule"] == "no_screen_rule" and rt["profile"] == "query"
    assert rt["fallback"]["outcome"] == "timeout" and rt["fallback"]["label"] is None
    assert replay.captures == 0 and r.trace["cooldowns"] == []


def test_at_most_64_output_tokens(light):
    sink = []
    light["client"] = _hanging_client(0, chunks=("guide",), sink=sink)
    assert asyncio.run(router_fallback.classify("why won't it save"))["label"] == "guide"
    assert sink == [64]

    class NoLimit:  # a client without max_tokens: reading stops at about 64 tokens
        read = 0

        async def complete(self, model, messages, system=None, image_b64=None, images_b64=None):
            for _ in range(1000):
                NoLimit.read += 1
                yield "word "

    light["client"] = NoLimit()
    assert asyncio.run(router_fallback.classify("why won't it save"))["outcome"] == "junk"
    assert NoLimit.read <= 64 * 4 // 5 + 1


def test_the_main_call_keeps_its_whole_first_token_window(light, monkeypatch):
    """F20: the fallback's 2 s are its own. A main call whose first token comes
    after the fallback timed out still gets its full window."""
    monkeypatch.setattr(router_fallback, "TIMEOUT_S", 0.15)
    monkeypatch.setattr(brain, "FIRST_TOKEN_TIMEOUT_S", 0.3)
    light["client"] = _hanging_client(5.0)

    class Main:
        async def complete(self, model, messages, system=None, images_b64=None, **kw):
            await asyncio.sleep(0.25)  # within its own 0.3 s, but not within 0.3 s of the fallback starting
            yield 'say("hi")\n'

    async def go():
        res = await router_fallback.classify("why won't it save")
        assert res["outcome"] == "timeout"
        monkeypatch.setattr(brain, "get_client", lambda tool: Main())
        meter: dict = {}
        out = [c async for c in brain.stream("openrouter", "main-model", "sys", [{"role": "user", "content": "x"}],
                                              None, meter=meter)]
        return out, meter

    out, meter = asyncio.run(go())
    assert out and meter["first_token_limit_s"] == 0.3 and meter["first_token_ms"] < 300
    assert brain._usable("openrouter", "main-model")


def test_during_a_walkthrough_an_unplaceable_request_asks_the_model():
    req = Request(text="my cat is hungry", guide_active=True, guide_goal="switch to dark mode")
    rt = router.route(req)
    assert rt.rule == "ask:new_task" and router.wants_fallback(req, rt) == "walkthrough"
    aside = router.with_label(req, rt, "aside", "walkthrough")
    assert aside.profile == "guide" and aside.capture and not aside.ask and aside.rule == "model:fallback"
    new = router.with_label(req, rt, "new_task", "walkthrough")
    assert new.ask and new.rule == "model:fallback"
    assert router.with_label(req, rt, None, "walkthrough") == rt  # timeout: ask, as today
    clear = Request(text="what does this toggle do", guide_active=True, guide_goal="x")
    assert router.wants_fallback(clear, router.route(clear)) == ""
