"""The first recorded clicks (27 Dec): they arrived, but the next look came too early. One planned from a page that had
nothing in it yet; scrolls that showed nothing new were never told. Made-up pages, no real screen."""

from __future__ import annotations

import dataclasses
import time

import pytest

from backend.companion.engine import click_record, watch
from tests.test_act_and_check import UNKNOWN, Page, click, run, shell  # noqa: F401


class Loading(Page):
    """After the press the page is empty for `empty_s` (None: for good), then the new page is there."""

    def __init__(self, empty_s, why="no_page", quick=True):
        super().__init__(0.0)
        self.empty_s, self.why, self.blank = empty_s, why, None
        if not quick:
            self.peek = None

    async def observe(self):
        obs, self.blank = await super().observe(), None
        if self.pressed_at is not None and (self.empty_s is None or time.monotonic() - self.pressed_at < self.empty_s):
            self.blank = {"why": self.why}
            return dataclasses.replace(obs, controls=(), title="Home", where="https://shop.example/")
        return obs


@pytest.mark.parametrize("empty_s", [0.4, 2.2])
async def test_an_empty_page_is_still_loading_and_is_never_planned_from(empty_s):
    _, p, _ = await run(page := Loading(empty_s), click(page), 'done "Open."\n')
    assert p.requests[1].observation.controls and '"Open plans" [done]' in p.requests[1].history


async def test_a_page_that_stays_empty_is_given_up_at_the_cap(monkeypatch):
    monkeypatch.setattr(watch, "QUIET_S", 2.0)
    _, p, took = await run(page := Loading(None), click(page), 'done "x"\n')
    assert UNKNOWN in p.requests[1].history and 1.9 < took < 3.5


async def test_a_window_that_is_covered_isnt_waited_for():
    _, _, took = await run(page := Loading(None, why="not_front"), click(page), 'done "x"\n')
    assert took < 3.0


@pytest.mark.parametrize("quick", [True, False])
async def test_the_next_command_of_the_reply_waits_for_the_empty_page_too(quick):
    page, at = Loading(1.9, quick=quick), []
    if quick:
        async def peek():  # nothing to read while it loads
            return () if page.presses else tuple(c for c, _ in page._visible())
        page.peek = peek
    real = page.act

    async def act(command):
        at.append(time.monotonic())
        return await real(command)
    page.act = act
    await run(page, click(page) + "click @2\n", 'done "x"\n')
    assert len(at) < 2 or at[1] - at[0] >= 1.9


SAME = "SHOWS NOTHING NEW"


async def test_a_scroll_that_shows_nothing_new_is_told_and_waits_for_nothing():
    page = Page(None)
    _, p, took = await run(page, "scroll down\n", 'done "x"\n', goal="find the offer")
    assert SAME in p.requests[1].history and took < 0.6


async def test_a_scroll_that_moved_something_is_not():
    page = Page(None)
    real = page.act

    async def act(command):
        page.screens["before"].controls.append(page.screens["after"].controls[0])
        return await real(command)
    page.act = act
    _, p, _ = await run(page, "scroll down\n", 'done "x"\n', goal="find the offer")
    assert SAME not in p.requests[1].history


@pytest.mark.parametrize("down,up,landed", [([70, 7], [70, 7], "task"), (None, [70, 7], "task"), ([0, 7], [70, 7], "task"),
                                            ([12, 3], [70, 7], "other"), (None, None, None), ([0, 0], [0, 0], None)])
def test_a_press_with_no_word_on_its_down_goes_by_its_up(down, up, landed):
    got = click_record.codes({"own": 99, "down": down, "up": up}, {"pid": 70, "hwnd": 7})
    assert click_record.landed(got) == landed
    assert got["down"] == ("nobody" if down and not down[0] else None if down is None else landed)


def test_a_reaction_says_what_changed_before_the_press_and_when():
    r = object.__new__(click_record.ClickRecord)
    r._pressed, r._seen = 10.0, [(8.0, {7: "a"}), (9.5, {7: "a", 8: ""}), (10.5, {7: "b", 8: ""})]
    got = r._reaction(11.0)
    assert (got["before"], got["before_ms"], got["before_kind"], got["kind"]) == (True, 500, "windows", "title")
