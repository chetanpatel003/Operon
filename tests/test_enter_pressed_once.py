"""Bug 63: one yes could press Enter twice in the browser. Enter went by Accessibility; when the page's address and title
hadn't changed 1.5 s later the key was sent too. A slow payment looks like that, and a chat message always does."""

import time

import pytest

from backend.companion import ax, platform
from backend.companion.autopilot.browser import driver as bdriver
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.types import Command, CommandKind
from tests.test_browser_enter_send import BOX, Page
from tests.test_key_speed import WIN
from tests.test_single_keys import Turn


class Browser(Page):
    """Counts every Enter the page got, by either way. `says`: what Accessibility answers; `lands`: the page got it."""

    def __init__(self, says="ran", lands=True, changes=False, name=BOX, role="AXTextArea"):
        super().__init__(name, role)
        self.says, self.lands, self.changes, self.by_ax, self.by_key = says, lands, changes, 0, 0

    def confirm_focused(self, pid, cancel=False):
        self.by_ax += self.lands
        if self.changes:
            self.page = dict(self.page, url=self.page["url"] + "#done")
        return self.says

    def input(self, kind, **args):
        self.by_key += 1
        return super().input(kind, **args)


@pytest.fixture
def press(monkeypatch):
    monkeypatch.setattr(bdriver, "ENTER_CHECK_S", 0.25)
    monkeypatch.setattr(BrowserDriver._changed_since, "__defaults__", (0.25,))
    prev = []

    async def go(p, times=1, key="Enter", answer="confirm"):
        prev.append(platform.install(p))
        turn = Turn(answer=answer)
        d = BrowserDriver(turn, dict(WIN), poll=False, watch=False, bundle="com.google.Chrome")
        await d.observe()
        out = [await d.act(Command(CommandKind.KEY, key=key)) for _ in range(times)]
        await d.close()
        return out, turn.of("confirm")

    yield go
    for x in reversed(prev):
        platform.install(x)


@pytest.mark.parametrize("key", ["Enter", "Escape"])
@pytest.mark.parametrize("says", ["ran", "unsure"])
async def test_a_page_that_shows_nothing_yet_gets_one_press(press, says, key):
    p = Browser(says)
    (r,), _ = await press(p, key=key)
    assert (p.by_ax, p.by_key) == (1, 0)
    assert r.ok and r.changed is None  # not claimed to have worked


@pytest.mark.parametrize("says", ["unsupported", "gone"])
async def test_a_press_that_certainly_didnt_run_goes_as_the_key_once(press, says):
    p = Browser(says, lands=False)
    (r,), _ = await press(p)
    assert (p.by_ax, p.by_key) == (0, 1) and r.ok and r.changed is True


async def test_a_page_that_changes_is_said_to_have_changed(press):
    p = Browser(changes=True)
    (r,), _ = await press(p)
    assert (p.by_ax, p.by_key) == (1, 0) and r.changed is True


async def test_a_second_press_is_a_new_command_that_asks_again_and_goes_as_the_key(press):
    p = Browser(lands=False)  # Accessibility says it ran, and the page never got it (Amazon, 22 Dec)
    (first, second), cards = await press(p, times=2)
    assert p.by_key == 1 and second.changed is True
    assert len(cards) == 2  # the message box asked for each


def test_accessibility_with_no_answer_in_time_is_unsure_not_unsupported(monkeypatch):
    monkeypatch.setattr(ax, "_confirm_focused", lambda pid, action: time.sleep(0.3) or "ran")
    assert ax.confirm_focused(5, timeout=0.05) == "unsure"


def test_accessibility_that_breaks_before_the_press_is_unsupported(monkeypatch):
    def broken(pid, action):
        raise RuntimeError("no app")

    monkeypatch.setattr(ax, "_confirm_focused", broken)
    assert ax.confirm_focused(5) == "unsupported"
