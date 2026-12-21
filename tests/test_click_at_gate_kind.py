"""Live, 20 Dec 2026 (Windows, a feedback form, "fill it in ... then submit it"): a click by pixels reached the gate
with no control, so the gate took the point for a button, and in a task that submits every button commits: the click
into the "Your name" box waited 60 s on a card. What Accessibility reads at the point now decides, as for a click on a
listed control; with nothing read there the click still asks, as before."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import act, tasks
from backend.companion.autopilot import gated
from backend.companion.autopilot.types import ActResult, Command, CommandKind

SUBMITS = tasks.Scope((tasks.ScopeRule("submit", "the feedback form"),))


def _tier(monkeypatch, label: str, at_point):
    seen = {}

    async def fake_act(turn, host, action, **kw):
        seen["action"] = action
        return act.Result("ok", {})

    monkeypatch.setattr(gated.act_mod, "act", fake_act)

    async def do():
        return ActResult(True)

    cmd = Command(kind=CommandKind.CLICK_AT, x=10, y=10, text=label)
    asyncio.run(gated.Gate(object()).run(cmd, None, "msedge", do, at_point=at_point))
    a = seen["action"]
    return act.tier_of(a, SUBMITS), a


@pytest.mark.parametrize("kind", ["edit", "control", "checkbox", "combobox", "text"])
def test_a_pixel_click_into_a_field_is_not_a_commit_in_a_task_that_submits(monkeypatch, kind):
    tier, a = _tier(monkeypatch, "Your name", {"kind": kind, "name": "Your name"})
    assert tier == act.REVERSIBLE
    assert a.label == "Your name"


@pytest.mark.parametrize("kind", ["button", "splitbutton", "menuitem"])
def test_a_pixel_click_on_a_button_still_commits_in_a_task_that_submits(monkeypatch, kind):
    tier, _ = _tier(monkeypatch, "Next", {"kind": kind, "name": "Next"})
    assert tier == act.IRREVERSIBLE


@pytest.mark.parametrize("kind", ["link", "hyperlink"])
def test_a_link_opens_a_page_and_commits_only_by_its_words(monkeypatch, kind):
    """Live, 21 Dec: in a task that sends, the Amazon book link and "10,714 ratings" asked like a Send button."""
    tier, _ = _tier(monkeypatch, "10,714 ratings", {"kind": kind, "name": "10,714 ratings"})
    assert tier == act.REVERSIBLE
    tier, _ = _tier(monkeypatch, "Buy now", {"kind": kind, "name": "Buy now"})
    assert tier == act.IRREVERSIBLE


def test_nothing_read_at_the_point_still_asks(monkeypatch):
    tier, a = _tier(monkeypatch, "Your name", None)
    assert tier == act.IRREVERSIBLE
    assert a.label == "Your name"  # the card names what the AI meant, not "there"


def test_a_name_that_commits_asks_whatever_the_ai_called_it(monkeypatch):
    tier, a = _tier(monkeypatch, "the green field", {"kind": "control", "name": "Submit feedback"})
    assert tier == act.IRREVERSIBLE
    assert a.label == "Submit feedback"


def test_the_ais_commit_label_asks_on_a_plain_control(monkeypatch):
    tier, _ = _tier(monkeypatch, "Submit feedback", {"kind": "control", "name": ""})
    assert tier == act.IRREVERSIBLE
