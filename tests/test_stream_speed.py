"""Speed and the 15 Dec run (Chetan: "borrow the ideas that make it fast"): act on an answer as soon as it is whole,
not when the stream closes; Decide gets 15 s to start and one retry; the tab a play turn just opened is waited for,
never opened twice; a page still loading is looked at again; the debug log keeps each piece's arrival time.
Fakes only."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from backend.companion import brain, platform
from backend.companion.autopilot import decide
from backend.companion.autopilot.decide import DecideError, DecideReply, DecideRequest
from backend.companion.autopilot.types import Lane, Observation
from backend.companion.intent_call import json_complete


def _slow_tail(pieces, tail_s=30.0):
    """A stream that sends its pieces at once, then stays open (the model's stream that ends late)."""
    async def stream(*a, **k):
        for p in pieces:
            yield p
        await asyncio.sleep(tail_s)
        yield ""
    return stream


# -- the intent call stops when its JSON closes ---------------------------------------------------------------------------
@pytest.mark.parametrize("text,whole", [('{"lane": "answer"}', True), ('{"lane": "an', False),
                                        ('{"a": "}"', False), ('{"a": {"b": 1}}', True), ('{"a": "x\\"}"}', True)])
def test_json_complete(text, whole):
    assert json_complete(text) is whole


async def test_the_intent_call_acts_when_its_json_closes(monkeypatch):
    from backend.companion import intent_call

    monkeypatch.setattr(intent_call, "SCRIPT", None)
    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)

    async def connected():
        return True
    monkeypatch.setattr(intent_call, "_connected", connected)
    monkeypatch.setattr(brain, "stream", _slow_tail(['{"task": "new", "lane": "files", ', '"goal": "play lofi on YouTube", "play": {"what": "lofi", "on": "youtube"}}']))
    t0 = time.monotonic()
    res = await intent_call.call("play lofi on youtube")
    assert time.monotonic() - t0 < 2 and res.outcome == "label" and res.lane == "files"


# -- Decide stops reading once the command is whole -----------------------------------------------------------------------
async def _decide(monkeypatch, pieces, tail_s=30.0):
    async def pick():
        return "oculiz_ai", ""
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "stream", _slow_tail(pieces, tail_s))
    t0 = time.monotonic()
    r = await decide.BrainDecider().decide(DecideRequest("g", Observation(Lane.WEB, ())))
    return r.text, time.monotonic() - t0


async def test_decide_acts_when_the_command_is_whole(monkeypatch):
    text, took = await _decide(monkeypatch, ["click @", "22\n"])
    assert text == "click @22\n" and took < decide.IDLE_STOP_S + 1
    text, took = await _decide(monkeypatch, ['key "Enter"'])  # no newline, but nothing it can become: the longer quiet
    assert text == 'key "Enter"' and decide.IDLE_UNENDED_S <= took < decide.IDLE_UNENDED_S + 1


async def test_a_number_still_coming_is_waited_for(monkeypatch):
    """Review (#72): "click @2", a 0.5 s pause, then "2\n": the command is click @22, never click @2."""
    async def stream(*a, **k):
        yield "click @2"
        await asyncio.sleep(0.5)
        yield "2\n"
        await asyncio.sleep(30)
        yield ""

    async def pick():
        return "oculiz_ai", ""
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "stream", stream)
    r = await decide.BrainDecider().decide(DecideRequest("g", Observation(Lane.WEB, ())))
    from backend.companion.autopilot import translator

    assert translator.translate_many(r.text)[0].command.ref == 22


async def test_decide_waits_while_a_command_is_half_written(monkeypatch):
    async def stream(*a, **k):
        yield 'type @3 "lo'
        await asyncio.sleep(decide.IDLE_STOP_S + 0.3)  # a pause mid-command: keep reading
        yield 'fi"'
    async def pick():
        return "oculiz_ai", ""
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "stream", stream)
    r = await decide.BrainDecider().decide(DecideRequest("g", Observation(Lane.WEB, ())))
    assert r.text == 'type @3 "lofi"'


async def test_decide_stops_at_three_whole_lines(monkeypatch):
    text, took = await _decide(monkeypatch, ['type @1 "a"\n', 'type @2 "b"\n', 'key "Enter"\n', "scroll down"])
    assert text.count("\n") == 3 and took < 1


def test_decide_gets_15_seconds_to_start_and_a_screenshot_20():
    assert brain.DECIDE_FIRST_TOKEN_TIMEOUT_S == 15 and brain.SCREEN_FIRST_TOKEN_TIMEOUT_S == 20
    assert brain.FIRST_TOKEN_TIMEOUT_S == 15  # 21 Dec: set from Haiku's measured first word (p90 9.6 s x 1.5)


async def test_a_failed_decide_is_asked_once_more():
    from tests.ui_executor.uix_loop_helpers import form_driver, make

    class Flaky:
        calls = 0

        async def decide(self, request):
            self.calls += 1
            if self.calls == 1:
                raise DecideError("no first word")
            return DecideReply(text='done "ok"', tokens=None, cost=None)

    dec = Flaky()
    ap, host, trace, did, clock = make(form_driver(), dec)
    res = await ap.run()
    assert res.state == "done" and dec.calls == 2


async def test_two_failures_still_end_the_task_with_the_line():
    from backend.companion.autopilot import loop as L
    from tests.ui_executor.uix_loop_helpers import form_driver, make

    class Down:
        calls = 0

        async def decide(self, request):
            self.calls += 1
            raise DecideError("busy")

    dec = Down()
    ap, host, trace, did, clock = make(form_driver(), dec)
    res = await ap.run()
    assert dec.calls == 2 and res.reason == L.DECIDE_FAILED and L.DECIDE_FAILED_LINE in host.said


# -- the tab a play turn just opened is waited for, never opened twice ----------------------------------------------------
async def test_the_tab_this_turn_opened_is_waited_for_not_opened_again():
    from backend.companion.autopilot import turn as ap_turn
    from backend.companion.autopilot.browser.driver import BrowserDriver
    from tests.test_h1_your_screen import OpenHost, _turn
    from tests.test_uix_own_browser import FakeBrowser

    p = FakeBrowser()
    results = "https://www.youtube.com/results?search_query=lofi"
    p.page = dict(p.page, url="https://mail.example.com/")  # the new tab isn't readable yet
    prev = platform.install(p)
    try:
        t = _turn("play lofi on youtube")
        t.done = [SimpleNamespace(verb="open_url", result="ok", target=results)]
        host = OpenHost()
        looks = {"n": 0}

        async def sleep(s):
            looks["n"] += 1
            if looks["n"] == 3:
                p.page.update(url=results)  # a moment later the tab is in front and readable
        d = await ap_turn._own_browser_driver(t, host, sleep=sleep, wait_s=2.0)
        assert isinstance(d, BrowserDriver) and host.opened == []  # bound to it; no second open
        await d.close()
        t2 = _turn("play lofi on youtube")
        t2.done = [SimpleNamespace(verb="open_url", result="ok", target=results)]
        p.page.update(url="https://mail.example.com/")

        async def nap(s):
            return None
        assert await ap_turn._own_browser_driver(t2, host, sleep=nap, wait_s=0.5) is None and host.opened == []
    finally:
        platform.install(prev)


# -- a page still loading is looked at again --------------------------------------------------------------------------------
async def test_the_first_look_waits_while_the_page_is_still_loading(monkeypatch):
    from backend.companion.autopilot.browser import driver as bd
    from tests.test_h1_your_screen import CHROME, _turn
    from tests.test_uix_own_browser import FakeBrowser

    p = FakeBrowser()
    few = [{"kind": "button", "name": f"b{i}", "rect": [100 + i, 300, 60, 24], "state": []} for i in range(3)]
    many = [{"kind": "link", "name": f"video {i}", "rect": [100, 200 + 30 * i, 300, 24], "state": []} for i in range(20)]
    p.controls = few
    prev = platform.install(p)
    monkeypatch.setattr(bd, "SETTLE_POLL_S", 0.01)
    real_snapshot = p.snapshot
    calls = {"n": 0}

    def snapshot(*a, **k):
        calls["n"] += 1
        if calls["n"] >= 2:
            p.controls = many  # loaded
        return real_snapshot(*a, **k)
    p.snapshot = snapshot
    try:
        d = bd.BrowserDriver(_turn("play the first video"), dict(CHROME), bundle="com.google.Chrome")
        obs = await d.observe()
        assert len(obs.controls) >= 12 and not d.pause_requested()
        n = calls["n"]
        await d.observe()
        assert calls["n"] == n + 1  # only the first look of a task waits
        await d.close()
    finally:
        platform.install(prev)


# -- the debug log keeps when each piece came ------------------------------------------------------------------------------
async def test_the_debug_log_keeps_each_pieces_arrival(monkeypatch):
    import json

    from backend.clients.base import ModelClient
    from backend.companion import debug_trace as D
    from backend.companion import trace

    monkeypatch.setattr(D, "TESTING_ALLOWED", True)
    D._reset_for_tests()
    D.set_enabled(True)  # it ships off (Chetan, 16 Dec 2026): the Settings row's click

    class C(ModelClient):
        async def complete(self, model, messages, system=None, image_b64=None, images_b64=None):
            yield "click "
            await asyncio.sleep(0.05)
            yield "@22"
    async for _ in C().complete("m", [{"role": "user", "content": "x"}]):
        pass
    trace.flush()
    line = json.loads(D.log_path().read_text().splitlines()[-1])
    assert [c[1] for c in line["chunks"]] == [6, 3] and line["chunks"][1][0] >= line["chunks"][0][0] + 40
    D._reset_for_tests()


async def test_the_retry_is_once_per_step_and_traced():
    from backend.companion.autopilot import loop as L
    from tests.ui_executor.uix_loop_helpers import form_driver, make

    class FailFirstOfEachStep:
        calls = 0

        async def decide(self, request):
            self.calls += 1
            if self.calls in (1, 3):
                raise DecideError("no first word")
            return DecideReply(text='type @1 "Delhi"' if self.calls == 2 else 'done "ok"', tokens=None, cost=None)

    dec = FailFirstOfEachStep()
    ap, host, trace, did, clock = make(form_driver(), dec, goal='type "Delhi" in From')
    res = await ap.run()
    assert res.state == "done" and dec.calls == 4  # two steps, each retried once
    assert sum(1 for r in trace.rows if (r.get("phases") or {}).get("decide_retry")) == 2


async def test_a_call_cut_off_before_the_server_answers_carries_no_old_credits(monkeypatch):
    from backend.clients.base import ModelClient

    class C(ModelClient):
        n = 0

        async def complete(self, model, messages, system=None, image_b64=None, images_b64=None):
            C.n += 1
            if C.n == 1:
                self.credits_used, self.answered_by = 2.0, "gemini-x"
                yield "ok"
            else:
                raise TimeoutError
    c = C()
    async for _ in c.complete("m", []):
        pass
    with pytest.raises(TimeoutError):
        async for _ in c.complete("m", []):
            pass
    assert c.credits_used == 0.0 and c.answered_by == ""


async def test_another_site_during_the_first_look_pauses_the_task(monkeypatch):
    """Review (#72): the re-reads of a loading page ignore its own title changes, but the user going to another tab
    (another site in that window) or another window still pauses."""
    from backend.companion.autopilot.browser import driver as bd
    from tests.test_h1_your_screen import CHROME, _turn
    from tests.test_uix_own_browser import FakeBrowser

    p = FakeBrowser()
    p.controls = [{"kind": "button", "name": "b", "rect": [100, 300, 60, 24], "state": []}]
    p.page = dict(p.page, url="https://www.youtube.com/results?search_query=lofi")
    prev = platform.install(p)
    monkeypatch.setattr(bd, "SETTLE_POLL_S", 0.01)
    real = p.browser_page
    n = {"v": 0}

    def page(*a, **k):
        n["v"] += 1
        if n["v"] >= 2:
            p.page.update(url="https://mail.example.com/inbox", title="Inbox")  # the user went to another tab
        return real(*a, **k)
    p.browser_page = page
    try:
        d = bd.BrowserDriver(_turn("play the first video"), dict(CHROME), bundle="com.google.Chrome")
        # the user's click on the tab: without one, another site there is the page's own redirect (Chetan, 23 Dec)
        d.signals.on_event({"kind": "click", "x": 5, "y": 5})
        await d.observe()
        assert d._away
        await d.close()
    finally:
        platform.install(prev)
