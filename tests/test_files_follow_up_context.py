"""Live, 21 Dec: "search where traxen_be is located" went wrong, then "I meant in my laptop, not in the repository"
reached Files with nothing before it ("turn 1 of this task"), and Files asked two questions. A short request now
carries the user's own words from the turn before (conversation log, memory only, within 5 minutes)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import convlog
from backend.companion.terminal import engine
from files_harness import reset

from terminal_guard import never_run  # noqa: F401


@pytest.fixture(autouse=True)
def _clean():
    reset()
    convlog.LOG.clear()
    yield
    convlog.LOG.clear()
    reset()


def _log(words, *, source="voice", ago=10.0, turn_id="t0"):
    now = convlog.LOG.clock()
    convlog.LOG.add(convlog.Entry(turn_id=turn_id, at=now - ago, words=words, source=source))


def _turn(words, turn_id="t1"):
    return SimpleNamespace(user_text=words, turn_id=turn_id)


def test_a_short_correction_carries_the_earlier_words():
    _log("Check where is traction, underscore B is located.")
    assert engine._earlier_words(_turn("I meant in my laptop, not in the repository.")) == \
        "Check where is traction, underscore B is located."


def test_it_is_in_the_prompt_the_files_model_reads(monkeypatch):
    _log("search where the traxen_be is located", source="typed")
    out = engine._user(_turn("I meant in my laptop"), _state(), [])
    assert "REQUEST (the user's words): I meant in my laptop" in out
    assert "EARLIER REQUEST" in out and "search where the traxen_be is located" in out
    assert out.index("EARLIER REQUEST") > out.index("REQUEST (the user's words)")


def test_nothing_is_added_for_a_long_request_an_old_turn_a_click_or_the_same_words():
    _log("search where the traxen_be is located", source="typed")
    long = "please find the folder called reports on my laptop and tell me which drive it is on right now ok"
    assert engine._earlier_words(_turn(long)) == ""
    convlog.LOG.clear()
    _log("something", ago=engine.EARLIER_MAX_AGE_S + 5)
    assert engine._earlier_words(_turn("on my laptop")) == ""
    convlog.LOG.clear()
    _log("Allow", source="click")
    assert engine._earlier_words(_turn("on my laptop")) == ""
    convlog.LOG.clear()
    _log("on my laptop")  # a repeat of the same words isn't "earlier"
    assert engine._earlier_words(_turn("on my laptop")) == ""
    assert engine._earlier_words(_turn("")) == ""


def test_the_turns_own_entry_is_never_its_earlier_words_and_the_newest_other_turn_wins():
    _log("first thing", ago=60, turn_id="a")
    _log("second thing", ago=30, turn_id="b")
    _log("on my laptop", ago=1, turn_id="t1")
    assert engine._earlier_words(_turn("not that one", "t1")) == "second thing"


def _state():
    from backend.companion.terminal import run as run_mod
    st = SimpleNamespace(rc=SimpleNamespace(cwd="/h", home="/h", os_name="mac"), packet=None, office="",
                         rounds=1, max_rounds=4)
    return st
