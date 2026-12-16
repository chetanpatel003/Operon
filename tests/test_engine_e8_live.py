"""E8: live talk in the app. A fake upstream, mic and speaker drive a LiveSession: audio in and out, a do_task tool call
run as an ordinary engine request (a dry run here) with its result sent back, barge-in, Esc, "stop", silence, the
worker's end, mute, off by default, and the disclosure shown again. No network, no audio device."""

from __future__ import annotations

import asyncio
import base64
import json

import pytest

from backend import settings
from backend.companion import loop as agent_loop
from backend.companion.engine import config as engine_config, entry, live
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import mail_driver
from tests.test_desktop_driver import Turn

LOUD = (b"\xff\x7f\x01\x80" * 800)  # 1600 samples at full scale
QUIET = b"\x00\x00" * 1600


class Up:
    """The worker's side: messages queued for the session, and what the session sent."""

    def __init__(self, script=()):
        self.q: asyncio.Queue = asyncio.Queue()
        for m in script:
            self.q.put_nowait(m)
        self.sent: list[dict] = []
        self.closed = False

    async def send(self, msg):
        self.sent.append(msg)

    async def recv(self):
        m = await self.q.get()
        return m

    async def close(self):
        self.closed = True


class Mic:
    def __init__(self, chunks=(), hold=True):
        self.chunks, self.hold = list(chunks), hold
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.chunks:
            await asyncio.sleep(0.01)
            return self.chunks.pop(0)
        if self.hold:
            await asyncio.sleep(3600)
        raise StopAsyncIteration

    def close(self):
        self.closed = True


class Spk:
    def __init__(self):
        self.played: list[bytes] = []
        self.stops = 0
        self.playing = False

    def play(self, pcm):
        self.played.append(pcm)
        self.playing = True

    def stop(self):
        self.stops += 1
        self.playing = False


def audio_msg(pcm=b"\x01\x00" * 10):
    return {"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000",
                                                                      "data": base64.b64encode(pcm).decode()}}]}}}


def session(up, mic=None, spk=None, hand=None, muted=lambda: False, silence_s=60.0, on_end=None):
    events: list[dict] = []

    async def no_task(goal):
        return {"outcome": "done", "said": ["ok"]}

    s = live.LiveSession(transport=up, mic=mic or Mic(), speaker=spk or Spk(), hand_task=hand or no_task,
                         publish=events.append, muted=muted, silence_s=silence_s, on_end=on_end)
    return s, events


async def until(cond, timeout=2.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.01)


# -- audio in and out --------------------------------------------------------------------------------------------------

async def test_mic_audio_goes_up_and_the_models_audio_plays_with_captions():
    up = Up([audio_msg(b"\x05\x00" * 4), {"serverContent": {"inputTranscription": {"text": "what's on my screen"},
                                                            "outputTranscription": {"text": "Let me check."}}}])
    spk = Spk()
    s, events = session(up, Mic([QUIET, QUIET]), spk)
    task = asyncio.ensure_future(s.run())
    await until(lambda: len(up.sent) >= 2 and spk.played)
    assert up.sent[0] == {"realtimeInput": {"audio": {"data": base64.b64encode(QUIET).decode(),
                                                      "mimeType": "audio/pcm;rate=16000"}}}
    assert spk.played == [b"\x05\x00" * 4]
    assert {"type": "live_caption", "who": "you", "text": "what's on my screen"} in events
    assert {"type": "live_caption", "who": "oculiz", "text": "Let me check."} in events
    assert events[0] == {"type": "live_state", "on": True, "id": s.id}
    s.stop("stop")
    st = await task
    assert st.outcome == "stop" and up.closed and events[-1]["on"] is False


async def test_mute_plays_nothing_but_keeps_captions():
    up = Up([audio_msg(), {"serverContent": {"outputTranscription": {"text": "Hi"}}}])
    spk = Spk()
    s, events = session(up, spk=spk, muted=lambda: True)
    task = asyncio.ensure_future(s.run())
    await until(lambda: any(e.get("type") == "live_caption" for e in events))
    assert spk.played == []
    s.stop()
    await task


# -- do_task: an ordinary engine request ---------------------------------------------------------------------------------

@pytest.mark.engine_routing
async def test_a_tool_call_runs_an_engine_dry_run_and_its_result_goes_back(monkeypatch):
    engine_config.set_disclosure_seen()
    said_aloud = []

    async def say(turn, host, msg, wait_s=30):
        said_aloud.append(msg)

    monkeypatch.setattr(agent_loop, "_say", say)
    d = mail_driver()

    async def driver_factory(turn, mode):
        return d

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: ScriptedPlanner(['step "Write to Sam"\nclick @1\n']))
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    up = Up([{"toolCall": {"functionCalls": [{"id": "c1", "name": "do_task", "args": {"goal": "email Sam"}}]}}])
    published: list[dict] = []

    def overlay(ev):  # the overlay: a "wake" with a command runs as an ordinary request
        published.append(ev)
        if ev.get("type") == "wake" and ev.get("command"):
            t = Turn()
            t.tinfo, t.answer, t.turn_id = {}, "dismiss", "t-live"
            asyncio.ensure_future(entry.run(t, None, ev["command"]))

    s = live.LiveSession(transport=up, mic=Mic(), speaker=Spk(), hand_task=live.overlay_task(overlay),
                         publish=published.append)
    task = asyncio.ensure_future(s.run())
    await until(lambda: any("toolResponse" in m for m in up.sent))
    resp = next(m for m in up.sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]
    assert resp["id"] == "c1" and resp["name"] == "do_task" and resp["response"]["outcome"] == "planned"
    assert any("Here's my plan" in x for x in resp["response"]["said"])
    assert said_aloud == []  # live talk speaks for the engine: no second voice
    wake = next(e for e in published if e.get("type") == "wake")
    assert wake["command"] == "email Sam" and wake["live_task"]
    assert s.stats.tool_calls == 1
    s.stop()
    await task


async def test_only_do_task_with_a_goal_runs():
    up = Up([{"toolCall": {"functionCalls": [{"id": "x", "name": "delete_everything", "args": {}}]}}])
    ran = []

    async def hand(goal):
        ran.append(goal)
        return {"outcome": "done", "said": []}

    s, _ = session(up, hand=hand)
    task = asyncio.ensure_future(s.run())
    await until(lambda: any("toolResponse" in m for m in up.sent))
    assert ran == [] and up.sent[-1]["toolResponse"]["functionResponses"][0]["response"]["outcome"] == "refused"
    s.stop()
    await task


# -- barge-in, Esc, "stop", silence, the worker's end ------------------------------------------------------------------

async def test_the_users_voice_stops_playback_at_once():
    spk = Spk()
    spk.playing = True
    up = Up()
    s, _ = session(up, Mic([LOUD]), spk)
    task = asyncio.ensure_future(s.run())
    await until(lambda: s.stats.barge_ins == 1)
    assert spk.stops >= 1 and spk.playing is False
    s.stop()
    await task


async def test_the_models_interrupted_signal_stops_playback():
    spk = Spk()
    up = Up([audio_msg(), {"serverContent": {"interrupted": True}}])
    s, _ = session(up, spk=spk)
    task = asyncio.ensure_future(s.run())
    await until(lambda: s.stats.barge_ins == 1)
    s.stop()
    await task


async def test_esc_twice_ends_the_session_and_the_engine_task():
    ended = []
    s, events = session(Up(), on_end=lambda: ended.append(1))
    task = asyncio.ensure_future(s.run())
    await asyncio.sleep(0.02)
    assert s.escape(at=5.0) is False and s.escape(at=5.6) is True
    st = await asyncio.wait_for(task, 1)
    assert st.outcome == "escape" and ended == [1] and events[-1]["line"] == live.ENDS["escape"]


async def test_saying_stop_ends_it():
    s, _ = session(Up([{"serverContent": {"inputTranscription": {"text": "Stop."}}}]))
    st = await asyncio.wait_for(s.run(), 1)
    assert st.outcome == "stop"


async def test_a_minute_of_quiet_ends_it():
    s, events = session(Up(), silence_s=0.1)
    st = await asyncio.wait_for(s.run(), 2)
    assert st.outcome == "silence" and events[-1]["line"] == live.ENDS["silence"]


@pytest.mark.parametrize("reason", ["credits", "daily_limit", "session_max", "busy"])
async def test_the_workers_end_closes_the_session_with_a_plain_line(reason):
    up = Up([{"oculizLive": {"minute": 1, "credits": 5}}, {"oculizLive": {"end": reason}}])
    s, events = session(up)
    st = await asyncio.wait_for(s.run(), 1)
    assert st.outcome == reason and st.minutes == 1 and st.credits == 5
    assert events[-1]["line"] == live.ENDS[reason]


async def test_the_trace_keeps_counts_never_audio_or_words():
    up = Up([audio_msg(b"\x09\x00" * 8), {"serverContent": {"inputTranscription": {"text": "my secret words"}}},
             {"oculizLive": {"minute": 1, "credits": 5}}])
    s, _ = session(up, Mic([LOUD]), Spk())
    task = asyncio.ensure_future(s.run())
    await until(lambda: s.stats.minutes == 1)
    s.stop()
    await task
    text = s.trace.path.read_text()
    assert "my secret words" not in text and base64.b64encode(b"\x09\x00" * 8).decode() not in text
    end = [json.loads(x) for x in text.splitlines()][-1]
    assert end["event"] == "live_end" and end["minutes"] == 1 and end["credits"] == 5 and end["barge_ins"] >= 0


# -- off by default, and the disclosure again ---------------------------------------------------------------------------

async def test_off_by_default_and_only_its_row_turns_it_on():
    assert live.enabled() is False and live.SETTING_KEY not in settings._DEFAULTS
    settings.save({live.SETTING_KEY: True})
    assert live.enabled() is False
    assert (await live.start())["line"] == live.OFF_LINE


async def test_turning_it_on_shows_the_disclosure_again_before_the_first_session():
    engine_config.set_disclosure_seen()
    assert engine_config.disclosure_seen() is True
    live.set_enabled(True)
    assert engine_config.disclosure_seen() is False  # version 2 names the audio stream
    assert (await live.start())["line"] == live.DISCLOSURE_LINE
    from backend.companion.engine import disclosure

    text = json.dumps(disclosure.as_dict())
    assert "Your voice, while Live talk is on" in text and "Nothing is recorded or kept by Oculiz" in text
    engine_config.set_disclosure_seen()
    assert engine_config.disclosure_seen() is True
    assert (await live.start())["line"] == live.SIGNED_OUT_LINE  # next: sign-in (the test keychain is empty)


def test_the_settings_and_talk_routes(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app
    from tests.conftest import TEST_TOKEN

    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k")
    c = TestClient(app, base_url="http://127.0.0.1:7842")
    h = {"X-Oculiz-Token": TEST_TOKEN}
    assert c.post("/api/companion/engine/settings", headers=h, json={"id": "live_talk", "on": True}).status_code == 403
    r = c.post("/api/companion/engine/settings", headers={**h, "X-Oculiz-Settings-Key": "k"},
               json={"id": "live_talk", "on": True}).json()
    assert r["live_talk"] is True and r["disclosure_seen"] is False
    assert c.post("/api/companion/engine/talk/start", headers=h).json()["line"] == live.DISCLOSURE_LINE
    assert c.post("/api/companion/engine/talk/stop", headers=h).json() == {"stopped": False}
    assert c.post("/api/companion/engine/talk/mute", headers=h, json={"on": True}).json() == {"muted": True}
    live.set_muted(False)


def test_frontend_wiring():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "frontend"
    comp = (root / "companion.js").read_text(encoding="utf-8")
    assert 'ev.type === "live_state" || ev.type === "live_caption"' in comp and "live-chip" in comp
    assert '"/api/companion/engine/talk/stop"' in comp and '"/api/companion/engine/talk/mute"' in comp
    assert '"/api/companion/engine/talk/start"' in (root / "app.js").read_text(encoding="utf-8")
