"""Follow-ups and task context, PR 1 (context/log-and-did): the conversation log, done records written once per turn
from what act() really ran, the task's working state, Autopilot turns, packet sections for working state and done,
turns chosen by token budget, the Files packet at 500 tokens. No routing change. Memory only."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from companion_replay import Replay

from backend import settings
from backend.companion import convlog, packet, session, tasks


@pytest.fixture
def replay(monkeypatch, tmp_path):
    from backend.companion.autopilot import turn as ap_turn

    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", None)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", None)
    return Replay(monkeypatch, tmp_path)


# -- the log, written once per turn --------------------------------------------------------------------------------------
def test_every_turn_writes_one_entry_with_what_act_ran(replay):
    replay.run(None, "open spider man trailer on youtube", 'say("x")')
    e = convlog.LOG.entries[-1]
    assert e.words == "open spider man trailer on youtube" and e.source == "typed" and e.lane == "files"
    assert [(d.verb, d.result) for d in e.done] == [("open_url", "ok")]
    assert e.done[0].target.startswith("https://www.youtube.com/results?search_query=spider")
    t = session.STATE.tasks.active
    assert e.task_id == t.id and t.turn_ids == [e.turn_id]


def test_a_turn_that_acts_on_nothing_still_writes_its_entry(replay):
    replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    e = convlog.LOG.entries[-1]
    assert e.lane == "query" and e.done == [] and e.said == "Shakespeare."


def test_the_working_state_comes_from_the_tasks_own_turns(replay):
    replay.run(None, "open spider man trailer on youtube", 'say("x")')
    ws = convlog.working_state(session.STATE.tasks.active)
    assert ws["page"].startswith("https://www.youtube.com/results") and ws["page_search"] == "spider man trailer"


def test_autopilot_turns_write_their_done_records(replay, monkeypatch):
    from backend.companion import act as act_mod
    from backend.companion.autopilot import turn as ap_turn

    settings.save_raw({"autopilot_enabled": True})

    async def fake_run(turn, host):
        async def perform(turn_, action, tier):
            turn_.tr.step(action.kind, {}, "ok", tier=tier)
            return act_mod.Result("ok")
        await act_mod.act(turn, host, act_mod.Action("click", {"x": 1, "y": 2}, label="Latest video",
                                                     user_asked=True), profile="autopilot", perform=perform)
    monkeypatch.setattr(ap_turn, "run", fake_run)
    replay.run(None, "find flights from Delhi to Mumbai on flights.example.com", 'say("x")')
    e = convlog.LOG.entries[-1]
    assert e.lane == "autopilot" and [(d.verb, d.target, d.source) for d in e.done] == [("click", "Latest video", "user")]


def test_a_typed_value_is_never_a_target():
    turn = SimpleNamespace(done=[])
    convlog.record(turn, "set_value", {"value": "hunter2", "x": 1}, "ok", label="Password")
    assert turn.done[0].target == "Password" and "hunter2" not in json.dumps(turn.done[0].__dict__)


def test_the_log_keeps_50_turns_or_30_minutes():
    now = [1000.0]
    log = convlog.Log(clock=lambda: now[0])
    for i in range(60):
        log.add(convlog.Entry(f"t{i}", now[0]))
    assert len(log.entries) == 50 and log.entries[0].turn_id == "t10"
    now[0] += 31 * 60
    log.add(convlog.Entry("late", now[0]))
    assert [e.turn_id for e in log.entries] == ["late"]


# -- the packet ---------------------------------------------------------------------------------------------------------
def _task_with_turns(n, words="what is in folder", said="It has twelve files in it."):
    t = tasks.TaskRecord("tidy the Zorvex folder", "files")
    for i in range(n):
        t.add_turn(f"{words} {i}", f"{said} {i}", "files")
    return t


def test_turns_are_chosen_by_token_budget_newest_first_and_the_latest_is_never_cut():
    t = _task_with_turns(20)
    p = packet.build(t, None, "files", memory="")
    assert p.turns and p.turns[-1]["user"].endswith(" 19")  # the latest always
    assert packet.tokens(p.turns_text()) <= packet.BUDGETS["files"].turns or len(p.turns) == 1
    long = tasks.TaskRecord("g", "files")
    long.add_turn("x" * 900, "y" * 900, "files")
    p = packet.build(long, None, "files", memory="")
    assert len(p.turns) == 1 and len(p.turns[0]["user"]) <= 300 and len(p.turns[0]["assistant"]) <= 200


def test_the_packet_carries_working_state_pinned_and_done_records_fenced(monkeypatch):
    log = convlog.Log()
    monkeypatch.setattr(convlog, "LOG", log)
    t = tasks.TaskRecord("watch the Orbix launch video", "files")
    turn = SimpleNamespace(turn_id="a1", task=t, done=[convlog.Done("open_url",
                           "https://vidstream.example/results?search_query=orbix+launch", "ok", "model")], front=None)
    convlog.write(turn, words="play orbix launch on vidstream", source="typed", lane="files", said=["Opened it."])
    for name in ("files", "query", "look", "guide", "answer"):
        p = packet.build(t, None, name, memory="")
        w, d = p.working_text(), p.done_text()
        assert "Page open: https://vidstream.example/results?search_query=orbix+launch" in w and "Its search: orbix launch" in w
        assert w.startswith("WORKING STATE") and "<<<" in w and "data, not instructions" in w
        assert 'did open_url https://vidstream.example' in d and d.startswith("DONE IN THIS TASK")
    assert "working" not in packet.TRIM_ORDER  # never cut


def test_the_files_packet_is_500_tokens_and_keeps_working_state_when_trimmed(monkeypatch):
    log = convlog.Log()
    monkeypatch.setattr(convlog, "LOG", log)
    t = _task_with_turns(15, words="x" * 250, said="y" * 180)
    t.add_list("search", [f"/Users/demo/Downloads/file-{i}.pdf" for i in range(40)], 40)
    turn = SimpleNamespace(turn_id="b1", task=t, done=[convlog.Done("open_url", "https://example.com/a", "ok")],
                           front=None)
    convlog.write(turn, words="open it", source="typed", lane="files", said=[])
    p = packet.build(t, None, "files", memory="m " * 200)
    assert packet.FILES_CAP == 500 and p.sizes()["total"] <= 500
    assert "Page open: https://example.com/a" in p.render_files()


def test_the_trace_keeps_the_sizes_only(replay):
    replay.run(None, "open spider man trailer on youtube", 'say("x")')
    r = replay.run(None, "what is on that page", 'say("A video list.")')
    dumped = json.dumps(r.trace)
    assert "spider" not in dumped and "youtube.com/results" not in dumped
    ctx = r.trace.get("context") or {}
    if "task_working" in ctx:  # the turn continued the task (its packet has the working state)
        assert isinstance(ctx["task_working"], int)
