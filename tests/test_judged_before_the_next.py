"""A click followed by another command in the same reply was told as done with nobody looking. It is judged before the
next one starts: at the first sign of a reaction the next goes; with none, the rest of the reply isn't run. Fakes only."""

from __future__ import annotations

import time

import pytest

from backend.companion.autopilot.fake_driver import FakeControl
from backend.companion.autopilot.types import ActResult, CommandKind
from backend.companion.engine import click_record, watch
from tests.test_act_and_check import (ELSEWHERE, SILENT, UNKNOWN, Page, Search, click, run,  # noqa: F401
                                      shell)


class Form(Page):
    """In-place: the press opens a panel on the same page `shows_s` later; the box is there before and after."""

    def __init__(self, shows_s=None, **kw):
        super().__init__(shows_s, **kw)
        self.typed_at, self.reads = None, 0

    async def peek(self):
        self.reads += 1
        if self.pressed_at is not None and self.shows_s is not None \
                and time.monotonic() - self.pressed_at >= self.shows_s:
            self.screens["before"].controls[2:] = [FakeControl("button", "Size 42")]
            return tuple(c for c, _ in self._visible())
        return await super().peek()

    async def observe(self):
        shows, self.shows_s = self.shows_s, None  # no other page: only the panel
        try:
            obs = await super().observe()
        finally:
            self.shows_s = shows
        return obs

    async def act(self, command):
        if command.kind == CommandKind.TYPE:
            self.typed_at = time.monotonic()
            return ActResult(ok=True, changed=True, reason="", ms=1)
        return await super().act(command)


@pytest.mark.parametrize("shows_s", [0.0, 0.6, 1.1])
async def test_the_next_command_starts_at_the_first_sign(shows_s):
    page = Form(shows_s)
    _, p, _ = await run(page, click(page) + 'type @2 "blue"\n', 'done "Ok."\n')
    assert page.presses == 1 and shows_s <= page.typed_at - page.pressed_at < shows_s + 0.6
    assert f'"{page.name}" [done]' in p.requests[1].history


@pytest.mark.parametrize("rest", ['type @2 "blue"\n', "click @2\n", 'done "Opened."\n'])
async def test_with_no_reaction_the_rest_of_the_reply_is_not_run(rest):
    page = Form(None)
    _, p, took = await run(page, click(page) + rest, 'done "It did not react."\n')
    assert page.typed_at is None and page.presses == 1 and len(p.requests) == 2
    assert SILENT in p.requests[1].history and "[done]" not in p.requests[1].history and took < 3.5


async def test_a_press_that_landed_elsewhere_stops_the_rest_at_once():
    page = Form(None, lands="other")
    _, p, took = await run(page, click(page) + 'type @2 "blue"\n', 'done "x"\n')
    assert page.typed_at is None and ELSEWHERE in p.requests[1].history and took < 1.5


async def test_what_the_window_list_shows_costs_no_reading(monkeypatch):
    monkeypatch.setattr(click_record.ClickRecord, "signed", property(lambda self: True))
    page = Form(None)
    await run(page, click(page) + 'type @2 "blue"\n', 'done "Ok."\n')
    assert page.typed_at is not None and page.reads == 1  # the one before the press


@pytest.mark.parametrize("first", ["click @2\n", 'key "Enter"\n'])
async def test_the_cursor_put_in_a_box_and_lines_typed_wait_for_nothing(first):
    page = Form(None)
    _, _, took = await run(page, first + 'type @2 "blue"\n', 'done "Ok."\n')
    assert page.typed_at is not None and took < 1.2


async def test_a_scroll_after_a_click_doesnt_judge_it():
    page = Form(None)
    _, p, _ = await run(page, click(page) + "scroll down\n", 'done "x"\n')
    assert SILENT in p.requests[1].history  # judged at the next look, as before


def test_a_sign_is_only_what_came_after_the_press_and_wasnt_going_on():
    r = object.__new__(click_record.ClickRecord)
    r._pressed, r._seen = 10.0, [(1.0, {7: "a"}), (10.5, {7: "b"})]
    assert r.signed
    r._seen = [(1.0, {7: "a"}), (2.0, {7: "b"}), (10.5, {7: "c"})]
    assert not r.signed
    r._pressed, r._seen = None, [(1.0, {7: "a"})]
    assert not r.signed


@pytest.mark.parametrize("shows_s", [0.5, None])
async def test_an_enter_that_searches_is_judged_before_the_next_command(shows_s):
    """The safety check already tells it from a new line in a document, which waits for nothing (above)."""
    page, done = Search(shows_s, lands=None), []
    real = page.act

    async def act(command):
        if command.kind == CommandKind.SCROLL or command.kind == CommandKind.CLICK:
            done.append(time.monotonic())
        return await real(command)
    page.act = act
    _, p, _ = await run(page, 'type @2 "blue shoes"\nkey "Enter"\nclick @1\n', 'done "x"\n', goal="search blue shoes")
    if shows_s is None:
        assert not done and UNKNOWN in p.requests[1].history
    else:
        assert not done or done[0] - page.pressed_at >= shows_s
        assert "Press Enter [done]" in p.requests[1].history


async def test_plus_three_times_is_three_presses_when_the_count_goes_up():
    page = Form(None)
    real = page.act

    async def act(command):
        r = await real(command)
        page.screens["before"].controls[2:] = [FakeControl("text", f"Quantity {page.presses + 1}")]
        return r
    page.act = act
    _, p, took = await run(page, click(page) * 3, 'done "Three more."\n')
    assert page.presses == 3 and len(p.requests) == 2 and took < 2.0


async def test_what_only_the_picture_shows_lets_the_next_command_go(monkeypatch):
    """A drawn counter: no control says it. The full look at the end has the picture."""
    from backend.companion.engine.loop import Engine

    page = Form(None)
    monkeypatch.setattr(Engine, "_picture_changed", staticmethod(lambda was, now: bool(page.presses)))
    real = page.observe

    async def observe():
        import dataclasses

        from backend.companion.autopilot.types import Screenshot
        return dataclasses.replace(await real(), image=Screenshot(f"p{page.presses}", (100, 80), (0, 0), 1.0))
    page.observe = observe
    _, p, _ = await run(page, click(page) + 'type @2 "blue"\n', 'done "Ok."\n')
    assert page.typed_at is not None and "[done]" in p.requests[1].history


async def test_a_moment_that_cant_be_read_doesnt_end_the_wait():
    page = Form(0.5)
    real, n = page.observe, []
    page.peek = None  # a driver without the quick reading: whole looks

    async def observe():
        import dataclasses

        obs = await real()
        if page.presses and not n:
            n.append(1)
            return dataclasses.replace(obs, controls=())
        if page.pressed_at is not None and time.monotonic() - page.pressed_at >= 0.5:
            page.screens["before"].controls[2:] = [FakeControl("button", "Size 42")]
        return obs
    page.observe = observe
    await run(page, click(page) + 'type @2 "blue"\n', 'done "Ok."\n')
    assert n and page.typed_at is not None
