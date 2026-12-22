"""The companion's turn trace (backend/companion/trace.py) and snapshot
recording (backend/companion/snapshot.py), on a small made-up snapshot so
they run without recorded fixtures. Offline; no API key."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from backend.companion import brain, session, snapshot, trace
from companion_replay import SCREENSHOT_B64, Replay


# A made-up "Save changes?" dialog in front of a text editor.
SNAP = {
    "format": 1,
    "monitor": {"index": 0, "x": 0, "y": 0, "w": 1440, "h": 900, "scale": 1.0, "primary": True},
    "cursor": [745, 535],
    "window": {"title": "Notes draft", "process": "textedit", "rect": [400, 200, 600, 400], "hwnd": 11},
    "under": {"title": "Notes draft", "process": "textedit", "rect": [400, 200, 600, 400], "hwnd": 11},
    "app_windows": [{"title": "Notes draft", "process": "textedit", "rect": [400, 200, 600, 400], "hwnd": 11}],
    "popup_windows": [],
    "elements": {"11": [[
        {"kind": "statictext", "name": "Do you want to keep the changes?", "rect": [450, 300, 400, 20], "enabled": True},
        {"kind": "edit", "name": "Save As", "rect": [500, 360, 300, 24], "enabled": True},
        {"kind": "button", "name": "Cancel", "rect": [700, 520, 90, 30], "enabled": True},
        {"kind": "button", "name": "Save", "rect": [800, 520, 90, 30], "enabled": True},
    ]]},
    "shot": {"w": 1280, "h": 800},
}

QUESTION = "what does this button do here? it is for my secret project plan"


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def _look_reply(p):
    return 'say("That button throws away what you typed, careful.")\nring(#3, "Cancel")\nnext(["What about Save?"])'


def test_one_turn_writes_one_redacted_line(replay):
    r = replay.run(SNAP, QUESTION, _look_reply)
    lines = trace.log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    t = json.loads(lines[0])
    assert t["request_id"] and t["path"] == "look" and t["profile"] == "look"
    assert t["tool"] == "scripted" and t["model"] == "replay-model"
    assert t["saw_screen"] is True and t["outcome"] == "answered" and t["latency_ms"] >= 0
    assert [s["cmd"] for s in t["steps"]] == ["say", "ring", "next"]
    say, ring, nxt = t["steps"]
    assert say["args"] == {"text_chars": len("That button throws away what you typed, careful.")}
    assert say["control"] == {"id": 3, "role": "button"}  # the control its mark points at
    assert ring["control"] == {"id": 3, "role": "button"} and ring["result"] == "snapped"
    assert nxt["args"] == {"items_count": 1}
    # Nothing the user or the model wrote, and no screenshot: the model got
    # the stand-in screenshot, and none of its data reached the trace line.
    raw = lines[0].lower()
    for secret in ("secret project", "throws away", "what about save", "cancel"):
        assert secret not in raw, secret
    assert r.calls[0]["image"] == SCREENSHOT_B64
    assert SCREENSHOT_B64[:24] not in lines[0] and SCREENSHOT_B64[-24:] not in lines[0]
    assert r.first("end") is not None


def test_a_line_naming_a_control_records_it(replay):
    replay.run(SNAP, QUESTION, 'say("Press Save to keep it.")')
    say = replay_trace()["steps"][0]
    assert say["control"] == {"id": 4, "role": "button"}  # auto-ringed from the spoken name


def replay_trace() -> dict:
    return json.loads(trace.log_path().read_text(encoding="utf-8").splitlines()[-1])


def test_cancelled_turn_writes_exactly_one_line(replay):
    """The user presses Stop mid-answer: one line, outcome "cancelled"."""
    reply = "\n".join(['say("One.")', 'say("Two.")', 'say("Three.")', 'say("Four.")'])
    r = replay.run(SNAP, QUESTION, reply, stop_after=2)
    lines = trace.log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    t = json.loads(lines[0])
    assert t["outcome"] == "cancelled"
    assert len([s for s in t["steps"] if s["cmd"] == "say"]) < 4
    assert r.of("end")


def test_turn_closed_by_the_overlay_writes_one_cancelled_line(replay, monkeypatch):
    """The SSE stream closes mid-turn (task cancelled): still one line."""
    replay._install(SNAP)

    async def fake_resolve(choice="auto"):
        return "scripted", "replay-model"

    async def slow_stream(*a, **k):
        yield 'say("Hello.")\n'
        await asyncio.sleep(10)
        yield 'say("never")\n'

    monkeypatch.setattr(brain, "resolve", fake_resolve)
    monkeypatch.setattr(brain, "stream", slow_stream)

    async def go():
        agen = session.run_turn(text=QUESTION, voice=False, monitor=None, cursor=None)
        async for ev in agen:
            if ev.get("type") == "line":
                break
        await agen.aclose()
        await asyncio.sleep(0.05)

    asyncio.run(go())
    assert trace.flush()
    lines = trace.log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["outcome"] == "cancelled"


def test_failed_turn_writes_one_error_line(replay, monkeypatch):
    replay._install(SNAP)

    async def fake_resolve(choice="auto"):
        return "scripted", "replay-model"

    async def broken(*a, **k):
        raise RuntimeError("401 invalid api key")
        yield ""  # pragma: no cover

    monkeypatch.setattr(brain, "resolve", fake_resolve)
    monkeypatch.setattr(brain, "stream", broken)

    async def go():
        return [ev async for ev in session.run_turn(text=QUESTION, voice=False, monitor=None, cursor=None)]

    evs = asyncio.run(go())
    assert trace.flush()
    lines = trace.log_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    t = json.loads(lines[0])
    assert t["outcome"] == "error" and "rejected" in t["error"]
    assert any(e["type"] == "error" for e in evs)


def test_early_return_paths_still_trace(replay):
    replay._install_blind()

    async def go(text):
        return [ev async for ev in session.run_turn(text=text, voice=False, monitor=None, cursor=None)]

    asyncio.run(go("go back to oculiz"))
    assert trace.flush()
    t = replay_trace()
    assert t["path"] == "model_switch" and t["profile"] == "none" and t["outcome"] == "answered"
    assert t["tokens"] is None and t["tokens_source"] is None and t["cost"] is None  # no model was called


def test_tokens_reported_or_estimated(replay):
    replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")', usage={"input": 812, "output": 9})
    t = replay_trace()
    assert t["tokens"] == {"input": 812, "output": 9} and t["tokens_source"] == "reported"
    replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    t = replay_trace()
    tok = t["tokens"]
    assert t["tokens_source"] == "estimated" and tok["input"] > 100 and tok["output"] == round(len('say("Shakespeare.")\n') / 4)


def test_cost_from_credits_or_the_price_table():
    assert trace.cost_of("oculiz_ai", "gemini-flash", None, 2.0) == {"amount": 2.0, "unit": "credits"}
    assert trace.cost_of("oculiz_ai", "gemini-flash", None, None) is None
    c = trace.cost_of("gpt4o", "gpt-4o-mini", {"input": 1_000_000, "output": 1_000_000}, None)
    assert c == {"amount": 0.75, "unit": "usd", "estimated": False}
    assert trace.cost_of("ollama", "llava:13b", {"input": 5, "output": 5}, None)["amount"] == 0
    assert trace.cost_of("openrouter", "meta/llama:free", {"input": 5, "output": 5}, None)["amount"] == 0
    assert trace.cost_of("openrouter", "some/unknown-model", {"input": 5, "output": 5}, None) is None


def test_submit_never_waits_on_the_disk(monkeypatch, tmp_path):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    real = trace.write_line
    monkeypatch.setattr(trace, "write_line", lambda rec: (time.sleep(0.5), real(rec)))
    tr = trace.Trace("abc", "companion", False)
    tr.finish("answered")
    t0 = time.perf_counter()
    tr.submit()
    tr.submit()  # twice is still one line
    assert time.perf_counter() - t0 < 0.05
    assert trace.flush(3)
    assert len(trace.log_path().read_text(encoding="utf-8").splitlines()) == 1


def test_redact_args():
    out = trace.redact_args("target", {"x": 1.234, "y": 2, "w": 3, "h": 4, "label": "Pay now", "control": 7,
                                       "snapped": True, "b64": "AAAA", "screen": [1.0, 2.0, 3.0, 4.0]})
    assert out == {"x": 1.2, "y": 2, "w": 3, "h": 4, "label_chars": 7, "control": 7, "snapped": True,
                   "screen": [1.0, 2.0, 3.0, 4.0]}
    assert trace.redact_args("open_url", {"url": "https://example.com/a?token=x"}) == {"host": "example.com"}
    assert trace.redact_args("copy", {"text": "hunter2"}) == {"text_chars": 7}
    assert trace.redact_args("card", {"title": "T", "lines": ["a", "b"]}) == {"title_chars": 1, "lines_count": 2}


def test_brain_stream_fills_the_meter(monkeypatch):
    class FakeClient:
        answered_by = ""
        credits_used = 0.0
        usage = None

        async def complete(self, **kw):
            self.answered_by, self.credits_used = "gemini-flash", 2.0
            yield "say(\"hi\")\n"
            self.usage = {"input": 10, "output": 3}

    monkeypatch.setattr(brain, "get_client", lambda tool: FakeClient())

    async def go():
        meter = {}
        out = [c async for c in brain.stream("oculiz_ai", "oculiz-ai", "sys", [{"role": "user", "content": "x"}],
                                             None, meter=meter)]
        return out, meter

    out, meter = asyncio.run(go())
    assert out == ['say("hi")\n']
    assert meter.pop("first_token_limit_s") == brain.FIRST_TOKEN_TIMEOUT_S and meter.pop("first_token_ms") >= 0
    assert meter == {"answered_by": "gemini-flash", "model_version": "", "credits": 2.0, "credits_base": None,  # F82: none reported here
                     "usage": {"input": 10, "output": 3}}


def test_oculiz_ai_client_keeps_credits_model_and_usage(monkeypatch):
    """The worker's x-oculiz-credits / x-oculiz-model-key headers and the
    usage chunk it relays, read by OculizAIClient (no network)."""
    import openai

    from backend import oculiz_account
    from backend.clients.oculiz_ai_client import OculizAIClient

    sent = {}

    class Chunk:
        def __init__(self, text=None, usage=None):
            self.choices = [type("C", (), {"delta": type("D", (), {"content": text})()})()] if text else []
            self.usage = usage

    class Raw:
        headers = {"x-oculiz-model-key": "gemini-flash-lite", "x-oculiz-credits": "1.5"}

        def parse(self):
            async def gen():
                yield Chunk("say(\"hi\")")
                yield Chunk(usage={"prompt_tokens": 1200, "completion_tokens": 14})
            return gen()

    class FakeOpenAI:
        def __init__(self, **kw):
            async def create(**kw2):
                sent.update(kw2)
                return Raw()
            self.chat = type("Chat", (), {"completions": type("Co", (), {
                "with_raw_response": type("W", (), {"create": staticmethod(create)})()})()})()

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    monkeypatch.setattr(oculiz_account, "server_url", lambda: "http://localhost")

    client = OculizAIClient()

    async def go():
        return [c async for c in client.complete(model="oculiz-ai", messages=[{"role": "user", "content": "x"}])]

    assert asyncio.run(go()) == ['say("hi")']
    assert sent["stream_options"] == {"include_usage": True}
    assert client.answered_by == "gemini-flash-lite" and client.credits_used == 1.5
    assert client.usage == {"input": 1200, "output": 14}


# -- snapshots ----------------------------------------------------------------
def test_scrub_replaces_home_and_user_and_drops_values():
    snap = {"window": {"title": "/Users/jdoe/Projects — jdoe", "process": "finder"},
            "elements": {"1": [[{"kind": "edit", "name": "Name", "value": "my password", "rect": [0, 0, 1, 1]},
                                {"kind": "row", "name": "JDoe's notes.txt", "rect": [0, 0, 1, 1]}]]},
            "/Users/jdoe/key": 1}
    out = snapshot.scrub(snap, home="/Users/jdoe", user="jdoe")
    assert out["window"]["title"] == "/Users/demo/Projects — demo"
    assert "value" not in out["elements"]["1"][0][0]
    assert out["elements"]["1"][0][1]["name"] == "demo's notes.txt"
    assert "/Users/demo/key" in out
    assert snapshot.is_clean(out, home="/Users/jdoe", user="jdoe")
    assert not snapshot.is_clean(snap, home="/Users/jdoe", user="jdoe")


@pytest.mark.parametrize("home,demo", [("/Users/jdoe", "/Users/demo"), ("/Users/jdoe/", "/Users/demo"),
                                       ("C:\\Users\\jdoe", "C:\\Users\\demo")])
def test_the_demo_home_keeps_the_home_paths_own_style(home, demo):
    """Same answer on every system: CI scrubs Mac paths on Windows too."""
    assert snapshot._demo_home(home) == demo


def test_scrub_hides_titles_of_other_apps_windows():
    win = lambda app, title, rect, hwnd: {"title": title, "app": app, "process": app.lower(), "rect": rect, "hwnd": hwnd}
    snap = {"window": win("Finder", "Downloads", [1, 1, 5, 5], 3),
            "under": win("Safari", "Event sign-up", [0, 0, 9, 9], 1),
            "app_windows": [win("Safari", "Event sign-up", [0, 0, 9, 9], 1),
                            win("Mail", "Inbox — 3 unread", [2, 2, 4, 4], 2),
                            win("Finder", "Downloads", [1, 1, 5, 5], 3)],
            "popup_windows": [win("Slack", "Huddle", [7, 7, 1, 1], 4)],
            "elements": {}}
    out = snapshot.scrub(snap, home="/Users/jdoe", user="jdoe")
    assert [w["title"] for w in out["app_windows"]] == ["Event sign-up", "Other window", "Other window"]
    assert [w["rect"] for w in out["app_windows"]] == [[0, 0, 9, 9], [2, 2, 4, 4], [1, 1, 5, 5]]
    assert [w["hwnd"] for w in out["app_windows"]] == [1, 2, 3]
    assert out["popup_windows"][0]["title"] == "Other window"
    assert out["window"]["title"] == "Other window" and out["under"]["title"] == "Event sign-up"


def test_recording_then_replaying_a_turn(replay, monkeypatch, tmp_path):
    """OCULIZ_RECORD_SNAPSHOTS=1 saves what the turn read; replaying that
    snapshot gives the model the same CONTROLS list."""
    folder = tmp_path / "snaps"
    monkeypatch.setenv(snapshot.ENV_FLAG, "1")
    monkeypatch.setenv("OCULIZ_SNAPSHOT_DIR", str(folder))
    first = replay.run(SNAP, QUESTION, _look_reply)

    deadline = time.time() + 3
    while time.time() < deadline and not list(folder.glob("*.json")):
        time.sleep(0.02)
    saved = list(folder.glob("*.json"))
    assert len(saved) == 1 and saved[0].name.startswith("textedit-")
    rec = snapshot.load(saved[0])
    assert rec["path"] == "look" and rec["shot"] == {"w": 1280, "h": 800}
    assert "value" not in json.dumps(rec)
    assert snapshot.reply_for(saved[0]).startswith('say("That button')

    monkeypatch.delenv(snapshot.ENV_FLAG)
    again = replay.run(rec, QUESTION, _look_reply)
    controls = lambda r: [ln for ln in r.prompt.splitlines() if ln.startswith("[")]  # noqa: E731
    assert controls(again) == controls(first) and len(controls(first)) == 4


def test_latency_is_time_to_first_line_and_speak_ms_the_speaking(replay, monkeypatch):
    """latency_ms ends at the first spoken line; speak_ms is the voice after it."""
    from companion_replay import _Speaker

    class SlowSpeaker(_Speaker):
        def wait(self, timeout=None):
            time.sleep(0.3)  # the voice takes 300 ms to finish
            return True

    monkeypatch.setattr(session.speech, "LineSpeaker", SlowSpeaker)
    replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    t = replay_trace()
    assert t["latency_ms"] is not None and t["latency_ms"] < 300
    assert t["latency_ms"] == pytest.approx(t["timings"]["first_line"], abs=5)
    assert t["speak_ms"] >= 300
    assert t["speak_ms"] == pytest.approx(t["timings"]["spoken"] - t["latency_ms"], abs=1)


def test_a_turn_that_says_nothing_has_no_latency(replay, monkeypatch):
    replay._install(SNAP)

    async def fake_resolve(choice="auto"):
        return "scripted", "replay-model"

    async def broken(*a, **k):
        raise RuntimeError("401 invalid api key")
        yield ""  # pragma: no cover

    monkeypatch.setattr(brain, "resolve", fake_resolve)
    monkeypatch.setattr(brain, "stream", broken)

    async def go():
        return [ev async for ev in session.run_turn(text=QUESTION, voice=False, monitor=None, cursor=None)]

    asyncio.run(go())
    assert trace.flush()
    t = replay_trace()
    assert t["outcome"] == "error" and t["latency_ms"] is None and t["speak_ms"] is None
