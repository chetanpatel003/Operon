"""E1: the engine's spoken replies go through the companion's own voice output (loop._say: the caption line, then
speech.LineSpeaker, which follows the voice settings and the mute switch). No new speech path. Fakes only."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.companion import loop as agent_loop
from backend.companion.engine import config as engine_config, entry, modes
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import mail_driver
from tests.test_desktop_driver import Turn

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def spoken(monkeypatch):
    out: list[tuple[str, float]] = []

    async def fake_say(turn, host, msg, wait_s=30):
        out.append((msg, wait_s))
        turn.emit({"type": "line", "text": msg})

    monkeypatch.setattr(agent_loop, "_say", fake_say)
    return out


def _run_with(monkeypatch, reply, answer="dismiss", driver=None):
    d = driver or mail_driver()

    async def driver_factory(turn, mode):
        return d

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: ScriptedPlanner(reply if isinstance(reply, list) else [reply]))
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    t = Turn()
    t.tinfo, t.answer, t.turn_id = {}, answer, "t-e1"
    return t, d


@pytest.mark.engine_routing
async def test_the_plan_card_is_announced_aloud_without_waiting(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    t, _ = _run_with(monkeypatch, 'step "Write to Sam"\nstep "Send it"\nclick @1\nclick @3\n')
    await entry.run(t, None, "email sam")
    text, wait = spoken[0]
    assert text.startswith("Here's my plan: 2 steps.") and "1 of them would ask you first" in text
    assert "nothing was clicked" in text and wait == 0
    assert [e for e in t.events if e.get("kind") == "engine_plan"]


@pytest.mark.engine_routing
async def test_an_answer_is_spoken_once(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    t, _ = _run_with(monkeypatch, 'done "It is four o\'clock."\n')
    await entry.run(t, None, "what time is it")
    assert [s for s, _ in spoken] == ["It is four o'clock."]


@pytest.mark.engine_routing
async def test_a_refusal_is_spoken_once(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    t, _ = _run_with(monkeypatch, 'type @4 "hunter2"\n', driver=mail_driver(password=True))
    await entry.run(t, None, "log in with hunter2")
    said = [s for s, _ in spoken]
    assert len([s for s in said if "password" in s.lower()]) == 1  # bug 37: said once, on the card that hands it over
    assert len(said) == 2 and "continue" in said[1]  # not done: how to go on


@pytest.mark.engine_routing
async def test_a_confirm_question_and_an_ask_are_spoken_before_their_cards(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    t, _ = _run_with(monkeypatch, ["click @3\n", 'ask "Which account?" ["Work", "Home"]\n'], answer="cancel")
    await entry.run(t, None, "send it")
    said = [(s, w) for s, w in spoken]
    assert said[0][0].startswith('Send it now? Oculiz will press "Send"') and said[0][1] == 0  # 20 Dec: a Send press's card says to whom, or which button it presses (asked_send.send_card)
    confirm_i = next(i for i, e in enumerate(t.events) if e.get("type") == "confirm")
    line_i = next(i for i, e in enumerate(t.events) if e.get("type") == "line")
    assert line_i < confirm_i  # the caption shows before the card


@pytest.mark.engine_routing
async def test_the_disclosure_line_is_spoken(monkeypatch, spoken):
    t, _ = _run_with(monkeypatch, "scroll down\n")
    await entry.run(t, None, "x")
    assert spoken and spoken[0][0] == entry.DISCLOSURE_LINE


def test_no_new_speech_path_in_the_engine():
    """The engine never starts speech itself: no TTS module, no say, no LineSpeaker; only loop._say."""
    for p in (ROOT / "backend" / "companion" / "engine").glob("*.py"):
        src = p.read_text(encoding="utf-8")
        if p.name == "live.py":
            # E8: live talk plays the live model's own audio through the existing audio path (voice/pa.py, voice/mute.py,
            # voice/devices.py), never a TTS: no LineSpeaker, no tts, no say.
            src = re.sub(r"^\s*from \.\.\.voice(?: import (?:pa|mute)|\.devices import pick_input)\s*$", "", src,
                         flags=re.M)
        assert not re.search(r"LineSpeaker\(|^\s*(?:from|import)\s+\S*(?:speech|tts|kokoro|pyttsx|voice)\b|/usr/bin/say",
                             src, re.M), p.name
    entry_src = (ROOT / "backend" / "companion" / "engine" / "entry.py").read_text(encoding="utf-8")
    assert "agent_loop._say(" in entry_src


def test_the_voice_path_follows_the_mute_switch():
    """loop._say's LineSpeaker reads the provider (the voice settings) and the mute switch; the engine adds none."""
    src = (ROOT / "backend" / "companion" / "speech.py").read_text(encoding="utf-8")
    assert "mute.muted()" in src and "self.provider = provider()" in src
