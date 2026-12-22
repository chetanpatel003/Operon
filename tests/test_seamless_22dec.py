"""Live, 22 Dec 2026 (the user: "fix the logic and architecture properly ... run seamlessly and fast"). One session showed:
cards before every click in a task that sends (Amazon's search button, the book's title), "Open WhatsApp? That app isn't
one you asked for" for "send it to Chetan", "Go on. Continue." starting a new task, "Yeah." never answering a card, a
stronger model's price ending a task three looks later, a ring handed to the user while Oculiz kept working (their key
press then stopped it as a takeover), "Terminal isn't on this computer", and a closing line that hid what failed.
Fakes only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import gate, intent, resolve, tasks
from backend.companion.act import IRREVERSIBLE, REVERSIBLE
from backend.companion.engine import loop as eloop
from backend.companion.engine.entry import app_window
from backend.companion.engine.loop import kind_named


def scope(*rules):
    return SimpleNamespace(rules=tuple(SimpleNamespace(action=a, on=o) for a, o in rules))


SEND = scope(("send", "message to Chetan"))


# -- which button may be the Send ------------------------------------------------------------------------------------
@pytest.mark.parametrize("app,name", [("amazon.in", "Go"), ("amazon.in", "The Inner Game of Tennis"),
                                      ("amazon.in", "Search Amazon.in"), ("msedge", "10,509 Reviews")])
def test_a_button_with_words_on_a_shop_is_a_step_in_a_task_that_sends(app, name):
    c = {"app": app, "name": name, "role": "", "kind": "button"}
    assert gate.control_tier("click", c, name, SEND) == REVERSIBLE


@pytest.mark.parametrize("app,name", [("WhatsApp", "New chat"), ("WhatsApp.Root", "Mute"), ("whatsapp.com", "Back"),
                                      ("olk", "Search"), ("Slack", "Go")])
def test_a_worded_button_in_a_messaging_app_is_a_step_too(app, name):
    """22 Dec: which app a button sits in says nothing about what it does: its words do."""
    c = {"app": app, "name": name, "role": "", "kind": "button"}
    assert gate.control_tier("click", c, name, SEND) == REVERSIBLE


@pytest.mark.parametrize("app,name", [("WhatsApp", "Send"), ("WhatsApp.Root", ""), ("olk", "Senden")])
def test_the_send_in_a_messaging_app_still_asks(app, name):
    c = {"app": app, "name": name, "role": "", "kind": "button"}
    assert gate.control_tier("click", c, name, SEND) == IRREVERSIBLE


@pytest.mark.parametrize("name", ["Send", "➤", "", "paper plane", "Senden"])
def test_a_send_named_or_icon_only_button_asks_anywhere(name):
    c = {"app": "msedge", "name": name, "role": "", "kind": "button"}
    assert gate.control_tier("click", c, name, SEND) == IRREVERSIBLE


@pytest.mark.parametrize("rules", [(("submit", ""),), (("pay", "amazon.in"),), (("delete", "files in ~/Downloads"),),
                                   (("send", "the form"),)])
def test_a_form_payment_or_delete_task_still_asks_on_every_button(rules):
    c = {"app": "amazon.in", "name": "Continue", "role": "", "kind": "button"}
    assert gate.control_tier("click", c, "Continue", scope(*rules)) == IRREVERSIBLE


def test_a_task_that_commits_nothing_never_asks_for_a_plain_button():
    c = {"app": "amazon.in", "name": "Go", "role": "", "kind": "button"}
    assert gate.control_tier("click", c, "Go", scope(("open", "amazon.in"))) == REVERSIBLE


# -- a send to a person names its kind of app ------------------------------------------------------------------------
@pytest.mark.parametrize("app", ["whatsapp", "telegram", "outlook (new)", "microsoft teams"])
def test_sending_to_a_person_asks_for_a_messaging_app(app):
    assert kind_named(" take a screenshot and send it to chetan ", app=app)


def test_sending_does_not_name_any_app():
    assert not kind_named(" take a screenshot and send it to chetan ", app="steam")


# -- "go on" picks up the task that just stopped ---------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.mark.parametrize("words", ["Go on. Continue.", "continue", "okay, carry on", "try again please", "resume",
                                   "go ahead"])
def test_go_on_resumes_the_task_that_just_stopped(words):
    store = tasks.Store(Clock())
    t = store.start("take a screenshot and send it to chetan", "autopilot")
    store.end(t, "cancelled", "stopped")
    d = resolve.decide(words, store)
    assert (d.action, d.rule, d.task_id) == ("back", "words:resume", t.id)
    assert store.revive(t) is t and t.state == "paused" and t.goal == "take a screenshot and send it to chetan"


def test_a_new_request_after_a_stop_is_still_new():
    store = tasks.Store(Clock())
    store.end(store.start("take a screenshot and send it to chetan", "autopilot"), "cancelled", "stopped")
    assert resolve.decide("open youtube and play lofi music", store).action == "new"


def test_go_on_long_after_the_stop_is_new():
    clock = Clock()
    store = tasks.Store(clock)
    store.end(store.start("take a screenshot and send it to chetan", "autopilot"), "cancelled", "stopped")
    clock.t += tasks.Store.JUST_ENDED_S + 1
    assert resolve.decide("continue", store).rule == "no_active"


def test_a_long_new_request_starting_with_now_is_not_the_active_task():
    store = tasks.Store(Clock())
    store.start("put the msh screen full screen", "autopilot")
    d = resolve.decide("Now I want you to go to amazon.in, search, inner game of tennis, and, take its, reviews "
                       "screenshot and send it to Chetan on WhatsApp.", store)
    assert d.action == "new", d


def test_a_short_follow_up_with_it_still_continues():
    store = tasks.Store(Clock())
    a = store.start("show my pdfs in downloads", "files")
    assert resolve.decide("open it", store).task_id == a.id


# -- a card answered by voice ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["Yeah.", "yep", "Yup!", "haan", "Yeah, confirm."])
def test_a_plain_yes_word_answers_a_card(said):
    assert intent.hands_free_yes_no(said) == "yes"


@pytest.mark.parametrize("said", ["okay", "sure", "Okay.", "yeah I was telling him about it yesterday", "Start", "do it"])
def test_room_talk_and_casual_words_still_never_confirm(said):
    assert intent.hands_free_yes_no(said) == "unclear"


# -- a stronger model's price doesn't end the task ------------------------------------------------------------------
def _counter(meters):
    e = eloop.Engine.__new__(eloop.Engine)
    e.credits, e.work_credits = 0.0, 0.0
    e.planner = SimpleNamespace(last_meter={})
    for m in meters:
        e.planner.last_meter = m
        e._count_credits()
    return e


def test_sonnet_looks_count_their_work_not_their_price():
    e = _counter([{"credits": 21.0, "credits_base": 3.0}] * 5)
    assert e.credits == 105.0 and e.work_credits == 15.0
    e.limits, e.looks, e.acted, e._t0, e._clock = eloop.EngineLimits(), 5, 5, 0.0, lambda: 1.0
    assert e._limit() == ""


def test_an_older_server_counts_the_charged_credits():
    assert _counter([{"credits": 2.4}] * 3).work_credits == pytest.approx(7.2)


def test_each_limit_says_what_it_is():
    assert "credits" in eloop.LIMIT_LINES["credits"] and "longer" in eloop.LIMIT_LINES["time"]
    assert all("continue" in v for v in eloop.LIMIT_LINES.values())


# -- the engine plans its own next way; a takeover says so -----------------------------------------------------------
def test_the_engines_desktop_driver_never_hands_a_step_to_the_user():
    src = (__import__("pathlib").Path(eloop.__file__).with_name("entry.py")).read_text(encoding="utf-8")
    assert "d.hand_to_user = False" in src
    from backend.companion.autopilot.desktop import driver

    assert "if reason == errors.NOTHING_CHANGED and self.hand_to_user:" in open(driver.__file__, encoding="utf-8").read()


def test_a_takeover_stop_says_why():
    e = eloop.Engine.__new__(eloop.Engine)
    e._recipe, e._stop_reason, e.mode, e.tasks, e.looks, e.acted, e.task_id = None, "takeover:key", None, None, 0, 0, "x"
    assert e._result(eloop.STOPPED, "Stopped.").line == eloop.TAKEOVER_LINE
    e._stop_reason = "user"
    assert e._result(eloop.STOPPED, "Stopped.").line == "Stopped."


# -- apps by their windows -------------------------------------------------------------------------------------------
STACK = [{"hwnd": 1, "pid": 5, "process": "WindowsTerminal.exe", "app": "WindowsTerminal", "title": "okay so create a PR"},
         {"hwnd": 2, "pid": 6, "process": "msedge.exe", "app": "msedge", "title": "New tab - Microsoft Edge"},
         {"hwnd": 3, "pid": 7, "process": "WordPad.exe", "app": "wordpad", "title": "Doc"},
         {"hwnd": 4, "pid": 8, "process": "WhatsApp.Root.exe", "app": "WhatsApp.Root", "title": "WhatsApp"}]


@pytest.mark.parametrize("name,want", [("Terminal", "WindowsTerminal.exe"), ("windows terminal", "WindowsTerminal.exe"),
                                       ("edge", "msedge.exe"), ("WhatsApp", "WhatsApp.Root.exe"), ("word", None),
                                       ("notes", None), ("app", None)])
def test_an_open_app_is_found_by_its_window(name, want):
    assert (app_window(STACK, name) or {}).get("process") == want
