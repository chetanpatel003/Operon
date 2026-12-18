"""Jarvis, part 2 (17 Dec 2026): Oculiz just does it.

The installed build kept sending requests to the old companion ("Skipped to the next track" for "scroll it down", "No
browser is in front", "I can't do that on your screen") because an earlier build's Settings row, "Use the old
companion", was saved on; and even the engine only dry-ran until a Settings switch was found. Now:

  - the old saved switch is ignored and its row is gone (one way of working);
  - the first request asks once, on the orb: what leaves the computer and the mouse and keyboard, in one card;
  - a dry run's plan card offers "Do it for me", which grants the hands and does the same request for real;
  - "only my monitor, not the laptop screen" switches the screens (Windows' SetDisplayConfig), not a settings link.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend import settings
from backend.companion import act
from backend.companion.engine import config as engine_config, entry, modes
from backend.companion.engine.loop import PLANNED
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import SYSTEM, ScriptedPlanner
from backend.companion.platform import recipes
from tests.engine_fakes import mail_driver
from tests.test_desktop_driver import Turn

ROOT = Path(__file__).resolve().parents[1]


class KindTurn(Turn):
    """Answers each card by its kind: the first-use card and the plan card get their own answers; others "confirm"."""

    def __init__(self, first="dismiss", plan="dismiss", other="confirm"):
        super().__init__()
        self.tinfo, self.turn_id = {}, "t-hands"
        self.by_kind = {"offer": first, "engine_plan": plan}
        self.other = other

    def emit(self, ev: dict) -> None:
        self.events.append(ev)
        if ev.get("type") == "confirm":
            a = self.by_kind.get(ev.get("kind"), self.other)
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], a)


@pytest.fixture
def fakes(monkeypatch):
    made = {"drivers": 0, "planners": 0}
    d = mail_driver()

    async def driver_factory(turn, mode):
        made["drivers"] += 1
        return d

    def planner_factory():
        made["planners"] += 1
        return ScriptedPlanner(['step "Open the message"\nclick @1\n', 'done "Opened it."\n'])

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", planner_factory)
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    made["driver"] = d
    return made


# -- the old companion's saved switch -----------------------------------------------------------------------------------

@pytest.mark.engine_routing
def test_an_old_builds_saved_legacy_switch_no_longer_parks_the_engine():
    settings.save_raw({engine_config.OLD_LEGACY_KEY: True})
    assert engine_config.legacy_on() is False
    assert entry.takes(Turn(), type("Inp", (), {})()) is True


def test_settings_has_no_old_companion_row():
    js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    assert "Use the old companion" not in js


# -- the first request: one card, on the orb ----------------------------------------------------------------------------

@pytest.mark.engine_routing
async def test_go_ahead_on_the_first_card_reads_the_screen_and_lets_oculiz_drive(fakes):
    t = KindTurn(first="yes")
    res = await entry.run(t, None, "open the first message")
    card = [e for e in t.events if e.get("kind") == "offer"]
    assert card and "mouse and keyboard" in card[0]["summary"] and "keeps none of it" in card[0]["summary"]
    assert engine_config.disclosure_seen() and modes.consented(Mode.DRIVE) and modes.chosen() == Mode.DRIVE
    assert res.mode == Mode.DRIVE and res.outcome != PLANNED
    assert any(c[0] == "act" for c in fakes["driver"].calls)


@pytest.mark.engine_routing
@pytest.mark.parametrize("answer", ["no", "dismiss"])
async def test_not_now_sends_nothing_and_grants_nothing(fakes, answer):
    t = KindTurn(first=answer)
    res = await entry.run(t, None, "open the first message")
    assert res is None and fakes["drivers"] == 0 and fakes["planners"] == 0
    assert not engine_config.disclosure_seen() and not modes.consented(Mode.DRIVE)
    assert settings.load().get(modes.CONSENT_KEYS[Mode.DRIVE]) is None  # still unanswered: asked again next time


@pytest.mark.engine_routing
def test_teach_me_keeps_teaching_after_go_ahead():
    modes.set_mode(Mode.GUIDE)
    assert not entry.hands_unanswered()  # Teach me: never offered "Do it for me"
    assert entry.grant_hands() == Mode.GUIDE and modes.consented(Mode.DRIVE)


# -- a dry run's plan: "Do it for me" -----------------------------------------------------------------------------------

@pytest.mark.engine_routing
async def test_do_it_for_me_grants_the_hands_and_does_the_same_request(fakes):
    engine_config.set_disclosure_seen()
    t = KindTurn(plan="do_it")
    res = await entry.run(t, None, "open the first message")
    plan = [e for e in t.events if e.get("kind") == "engine_plan"]
    assert plan and plan[0]["choices"][0] == {"answer": "do_it", "label": "Do it for me"}
    assert modes.consented(Mode.DRIVE) and modes.chosen() == Mode.DRIVE
    assert res.mode == Mode.DRIVE and any(c[0] == "act" for c in fakes["driver"].calls)
    assert fakes["planners"] == 2  # the dry run, then the same request done


@pytest.mark.engine_routing
async def test_close_on_the_plan_card_changes_nothing(fakes):
    engine_config.set_disclosure_seen()
    res = await entry.run(KindTurn(plan="dismiss"), None, "open the first message")
    assert res.outcome == PLANNED and res.mode == Mode.DRY_RUN
    assert not any(c[0] == "act" for c in fakes["driver"].calls)
    assert settings.load().get(modes.CONSENT_KEYS[Mode.DRIVE]) is None


@pytest.mark.engine_routing
async def test_switched_off_in_settings_means_no_do_it_button(fakes):
    engine_config.set_disclosure_seen()
    modes.set_consent(Mode.DRIVE, False)
    t = KindTurn(plan="dismiss")
    res = await entry.run(t, None, "open the first message")
    plan = [e for e in t.events if e.get("kind") == "engine_plan"]
    assert plan and [c["answer"] for c in plan[0]["choices"]] == ["dismiss"]
    assert res.mode == Mode.DRY_RUN and not modes.consented(Mode.DRIVE)


# -- Oculiz's own window in front: the user's app just behind it ---------------------------------------------------------

@pytest.mark.engine_routing
async def test_with_oculiz_in_front_the_app_behind_it_is_brought_forward_and_used(monkeypatch):
    from backend.companion import platform
    from backend.companion.autopilot.desktop import driver as ddriver

    shown = []
    mine = {"hwnd": 1, "pid": 9, "app": "Oculiz", "bundle_id": "com.oculiz.app"}
    notepad = {"hwnd": 22, "pid": 77, "app": "Notepad", "process": "notepad.exe", "title": "notes"}

    class Wins:
        front = mine
        stack = [mine, notepad]

    class P:
        def windows(self):
            return Wins()

        def show_window(self, w):
            shown.append(w["hwnd"])
            return True

    made = []

    class FakeDesktop:
        def __init__(self, turn, front):
            made.append(front)

    monkeypatch.setattr(platform, "get", lambda: P())
    monkeypatch.setattr(ddriver, "DesktopDriver", FakeDesktop)
    d = await entry._front_driver(Turn())
    assert isinstance(d, FakeDesktop) and made[0]["hwnd"] == 22 and shown == [22]


# -- which screens show the desktop -------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,want", [("second_only", "second_only"), ("monitor", "second_only"),
                                        ("external", "second_only"), ("pc only", "pc_only"), ("laptop", "pc_only"),
                                        ("mirror", "duplicate"), ("extend", "extend"), ("both", "extend")])
def test_display_words(words, want):
    assert recipes.normalise(recipes.recipe_name("monitors"), words) == want


def test_display_nonsense_is_refused_in_words():
    with pytest.raises(recipes.RecipeError) as e:
        recipes.normalise("display", "sideways")
    assert "other monitor only" in e.value.message


def test_display_switch_reads_then_writes_and_can_be_undone():
    fake = recipes.FakeRunner({"display": "extend"})
    prev = recipes.install(fake)
    try:
        out = recipes.apply("display", "second_only")
        assert out == {"name": "display", "old": "extend", "new": "second_only", "unchanged": False, "note": ""}
        recipes.restore("display", out["old"])
        assert fake.values["display"] == "extend"
    finally:
        recipes.install(prev)


def test_the_files_command_for_displays_is_a_device_setting():
    from backend.companion.terminal import tiers

    assert "display" in recipes.DEVICE
    cmd = tiers._setting({"name": "display", "value": "second_only"})
    assert cmd.verb == "device_setting" and cmd.args["value"] == "second_only"


def test_the_spoken_line_for_displays():
    from backend.companion.terminal import facts

    rc = type("RC", (), {"os_name": "win"})()
    assert facts._setting_line({"name": "display", "new": "second_only"}, rc) == \
        "Done: you're on only the other monitor now."


def test_the_models_know_displays_are_a_setting():
    from backend.companion.terminal import prompt

    assert "use only my monitor" in SYSTEM  # a pc command, done in the background
    src = Path(prompt.__file__).read_text(encoding="utf-8")
    assert "oculiz setting display pc_only|duplicate|extend|second_only" in src
