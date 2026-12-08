"""F105/F106 step a: the task resolver (backend/companion/resolve.py). Word rules first, under 5 ms; the light-model
label only when they can't decide, never on clicks or cards; the decision, rule and label in the trace."""

from __future__ import annotations

import asyncio
import statistics
import time

import pytest

from backend.companion import resolve, tasks


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def store():
    return tasks.Store(Clock())


def _files_task(store, goal="show my pdfs in downloads", paths=("/h/Downloads/Invoice 4417.pdf", "/h/Downloads/manual.pdf")):
    t = store.start(goal, "files")
    t.add_list("listing", list(paths))
    return t


@pytest.mark.parametrize("text", ["open it", "delete the second one", "open the other one", "also the zips",
                                  "do that again", "undo that", "move them to Documents", "isko delete karo",
                                  "and the pictures?", "rename it to final"])
def test_references_continue_the_active_task(store, text):
    a = _files_task(store)
    d = resolve.decide(text, store)
    assert (d.action, d.task_id) == ("continue", a.id) and d.rule == "words:reference", d


def test_the_same_objects_continue(store):
    a = _files_task(store)
    d = resolve.decide("move the pdfs to Documents", store)
    assert (d.action, d.rule, d.task_id) == ("continue", "words:same_object", a.id)


@pytest.mark.parametrize("text", ["how do I change my wallpaper", "what's the weather in Paris",
                                  "open youtube", "tidy my desktop screenshots"])
def test_a_new_verb_and_a_new_object_start_a_new_task(store, text):
    _files_task(store)
    d = resolve.decide(text, store)
    assert (d.action, d.rule) == ("new", "words:new_object"), d


def test_naming_an_earlier_tasks_object_goes_back_to_it(store):
    a = _files_task(store)
    store.start("how do I change my wallpaper", "guide")
    d = resolve.decide("open the invoice", store)
    assert (d.action, d.rule, d.task_id) == ("back", "words:names_earlier", a.id)


def test_naming_an_earlier_tasks_title_goes_back_to_it(store):
    a = store.start("what is the capital of peru", "query")
    store.start("tidy my downloads", "files")
    d = resolve.decide("back to the peru question", store)
    assert (d.action, d.task_id) == ("back", a.id)


def test_the_current_task_wins_when_both_are_named(store):
    _files_task(store, "show my pdfs in downloads")
    b = _files_task(store, "show my pdfs in documents", ("/h/Documents/contract.pdf",))
    d = resolve.decide("open the pdf", store)
    assert (d.action, d.task_id) == ("continue", b.id)


def test_clicks_continue_and_never_reach_the_model(store, monkeypatch):
    a = _files_task(store)

    async def never(*a_, **k):
        raise AssertionError("a click got the model label")
    monkeypatch.setattr(resolve, "label", never)
    d = asyncio.run(resolve.resolve("", store, click=True))
    assert (d.action, d.rule, d.task_id) == ("continue", "click", a.id)


def test_new_task_forces_one(store):
    _files_task(store)
    d = resolve.decide("new task: open it", store)
    assert (d.action, d.rule, d.forced, d.text) == ("new", "words:new_task", True, "open it")
    assert resolve.decide("new task", store).text == ""


def test_nothing_active_is_new_and_a_stale_task_isnt_it(store):
    assert resolve.decide("open it", store).rule == "no_active"
    _files_task(store)
    store.clock.t += resolve.IDLE_S + 1
    assert resolve.decide("open it", store).action == "new"


def test_a_short_answer_or_reply_continues(store):
    a = _files_task(store)
    assert resolve.decide("ok", store).task_id == a.id
    store.ask("look", "show my pdfs in downloads")
    assert resolve.decide("yes", store).rule == "answer"


def test_unclear_words_get_one_label_and_none_falls_back_to_new(store, monkeypatch):
    a = _files_task(store)
    assert resolve.decide("dark mode", store).action == "unclear"
    calls = []

    async def label(text, title):
        calls.append((text, title))
        return "continue", "label"
    monkeypatch.setattr(resolve, "label", label)
    d = asyncio.run(resolve.resolve("dark mode", store))
    assert (d.action, d.rule, d.label, d.task_id) == ("continue", "model:label", "continue", a.id)
    assert calls == [("dark mode", a.title)]

    async def none(text, title):
        return "", "timeout"
    monkeypatch.setattr(resolve, "label", none)
    d = asyncio.run(resolve.resolve("dark mode", store))
    assert (d.action, d.rule, d.outcome) == ("new", "model:none", "timeout")
    assert d.trace() == {"decision": "new", "rule": "model:none", "ms": round(d.ms, 2), "label": None,
                         "outcome": "timeout"}


def test_the_fake_brain_never_calls_a_model(store, monkeypatch):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    assert asyncio.run(resolve.label("dark mode", "x")) == ("", "no_model")


def test_rules_take_under_5_ms(store):
    """The word rules, run 200 times: median under 5 ms, 95th percentile under 20 ms (one slow run on a busy
    machine is the machine, not the rules)."""
    for i in range(3):
        _files_task(store, f"show my pdfs in folder{i}", [f"/h/f{i}/doc{j} report {j}.pdf" for j in range(50)])
    texts = ["open it", "how do I change my wallpaper", "open doc7 report", "dark mode", "move the pdfs to x"]
    ms = []
    for i in range(200):
        t0 = time.perf_counter()
        resolve.decide(texts[i % len(texts)], store)
        ms.append((time.perf_counter() - t0) * 1000)
    ms.sort()
    median, p95 = statistics.median(ms), ms[int(len(ms) * 0.95) - 1]
    assert median < 5, (median, p95)
    assert p95 < 20, (median, p95)


def test_the_trace_has_the_decision_and_no_words(replay):
    r = replay.run(None, "what is the capital of peru", 'say("Lima.")')
    assert r.trace["resolver"]["decision"] == "new" and r.trace["resolver"]["rule"] == "no_active"
    r2 = replay.run(None, "and its population?", 'say("About ten million.")')
    assert r2.trace["resolver"]["rule"] == "words:reference" and r2.trace["task_id"] == r.trace["task_id"]
    assert "peru" not in str(r2.trace["resolver"]) and "population" not in str(r2.trace["resolver"])


@pytest.fixture
def replay(monkeypatch, tmp_path):
    from companion_replay import Replay

    return Replay(monkeypatch, tmp_path)
