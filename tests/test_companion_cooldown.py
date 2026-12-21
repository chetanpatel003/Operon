"""F20: a screen turn gets a longer first-token window than a plain question,
a model that timed out is put aside for at most 30 minutes (quota and daily
limits keep their own lengths), and every cooldown and the time to first
token land in the turn's trace. Offline; nothing is saved (pytest)."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import brain
from companion_replay import Replay


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(brain, "_cooldown", {})
    monkeypatch.setattr(brain, "_strikes", {})


TIMEOUT = brain.ModelTimeout("gemini took too long to answer (503 timeout).")


def test_timeout_cooldowns_stop_at_30_minutes():
    got = [brain.note_busy("gemini", "gemini-flash-latest", TIMEOUT) for _ in range(5)]
    assert [g["seconds"] for g in got] == [600, 1800, 1800, 1800, 1800]
    assert [g["strikes"] for g in got] == [1, 2, 3, 4, 5] and {g["reason"] for g in got} == {"timeout"}


@pytest.mark.parametrize("error,seconds,reason", [
    ("429 You exceeded your current quota. Please retry in 11h0m0s.", 11 * 3600, "quota"),
    ("429 Quota exceeded for GenerateRequestsPerDayPerProjectPerModel-FreeTier", 3600, "daily"),
    ("429 Too Many Requests", 60, "rate_limit"),
    ("503 The model is overloaded", 120, "overloaded"),
])
def test_other_cooldowns_keep_their_lengths(error, seconds, reason):
    got = brain.note_busy("gemini", "gemini-pro-latest", RuntimeError(error))
    assert (got["seconds"], got["reason"]) == (seconds, reason)
    assert not brain._usable("gemini", "gemini-pro-latest")


class SlowClient:
    """Says its first word after `delay` seconds."""

    answered_by, credits_used, usage = "", None, None

    def __init__(self, delay):
        self.delay = delay

    async def complete(self, **kw):
        await asyncio.sleep(self.delay)
        yield "say(\"hi\")\n"


def _run(image, delay, monkeypatch):
    monkeypatch.setattr(brain, "FIRST_TOKEN_TIMEOUT_S", 0.05)
    monkeypatch.setattr(brain, "SCREEN_FIRST_TOKEN_TIMEOUT_S", 0.5)
    monkeypatch.setattr(brain, "get_client", lambda tool: SlowClient(delay))
    meter: dict = {}

    async def go():
        return [c async for c in brain.stream("gemini", "gemini-flash-latest", "sys", [{"role": "user", "content": "q"}],
                                             image, meter=meter)]
    return asyncio.run(go()), meter


def test_a_screen_turn_gets_the_longer_first_token_window(monkeypatch):
    chunks, meter = _run("aW1n", 0.15, monkeypatch)
    assert chunks and meter["first_token_limit_s"] == 0.5 and meter["first_token_ms"] >= 100


def test_a_plain_question_keeps_the_short_window(monkeypatch):
    with pytest.raises(brain.ModelTimeout) as e:
        _run(None, 0.15, monkeypatch)
    assert e.value.first_token and e.value.waited_s == 0.05


def test_the_real_values():
    assert (brain.FIRST_TOKEN_TIMEOUT_S, brain.SCREEN_FIRST_TOKEN_TIMEOUT_S, brain.TIMEOUT_COOLDOWN_CAP_S) == (15, 20, 1800)


def test_the_trace_records_each_cooldown_and_the_time_to_first_token(monkeypatch, tmp_path):
    replay = Replay(monkeypatch, tmp_path)
    calls = []

    async def alternatives(tool, model):
        return [("scripted", "backup-model")]
    monkeypatch.setattr(brain, "alternatives", alternatives)

    # Replay installs its scripted model when run() starts: wrap it there, so
    # the first model hangs (no first token) and the backup answers.
    orig_setattr = replay.mp.setattr

    def wrap(target, name, value=None, *a, **kw):
        if target is brain and name == "stream":
            scripted = value

            async def first_hangs(tool, model, system, messages, image_b64, meter=None, kind=""):
                calls.append(model)
                if len(calls) == 1:
                    raise brain.ModelTimeout("scripted took too long to answer (503 timeout).", waited_s=6)
                if meter is not None:
                    meter["first_token_ms"], meter["first_token_limit_s"] = 1234, 6
                async for c in scripted(tool, model, system, messages, image_b64, meter=meter):
                    yield c
            value = first_hangs
        return orig_setattr(target, name, value, *a, **kw)
    monkeypatch.setattr(replay.mp, "setattr", wrap)

    r = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    assert calls == ["replay-model", "backup-model"]
    assert r.trace["cooldowns"] == [{"tool": "scripted", "model": "replay-model", "seconds": 600,
                                     "reason": "timeout", "strikes": 1}]
    assert r.trace["attempts"][0]["waited_ms"] == 6000
    assert r.trace["first_token_ms"] == 1234 and r.trace["first_token_limit_s"] == 6
