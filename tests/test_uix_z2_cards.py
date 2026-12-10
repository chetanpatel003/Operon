"""UIX-Z Z2: the loop's Host on the overlay's own cards (autopilot/turn.py OverlayHost), over act.CONFIRMS.

Each card is answered only by its own id; no answer in time is the safe answer (Cancel, or Stop for a hand-off); the
plan card lists saved-detail names, never values."""

from __future__ import annotations

import asyncio
import threading

from backend.companion import act
from backend.companion.autopilot.turn import OverlayHost


class T:
    def __init__(self, answer=None):
        self.events, self.answer, self.cancel = [], answer, threading.Event()

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm" and self.answer is not None:
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], self.answer)

    def cards(self):
        return [e for e in self.events if e.get("type") == "confirm"]


async def test_confirm_card_is_answered_by_its_id_and_names_a_page_source():
    t = T("confirm")
    assert await OverlayHost(t, None, timeout_s=1).confirm('Click "Book now"?', source="page") is True
    card = t.cards()[0]
    assert card["summary"] == 'Click "Book now"?' and card["source"] == "page" and card["id"]
    assert [e["type"] for e in t.events][-1] == "confirm_end"


async def test_no_answer_is_cancel():
    t = T(None)
    assert await OverlayHost(t, None, timeout_s=0.2).confirm("Click?", source="user") is False


async def test_a_made_up_answer_is_not_a_yes():
    t = T("always_allow")  # not one of this card's answers
    assert await OverlayHost(t, None, timeout_s=0.3).confirm("Click?", source="user") is False


async def test_the_plan_card_lists_field_names_never_values():
    t = T("confirm")
    ok = await OverlayHost(t, None, timeout_s=1).plan_card(["Open flights.example.com", "Type the cities"],
                                                           ["email", "phone"])
    card = t.cards()[0]
    assert ok and card["kind"] == "plan"
    assert card["lines"] == ["Open flights.example.com", "Type the cities", "Type your saved email",
                             "Type your saved phone"]


async def test_ask_is_a_choice_card_and_returns_the_chosen_text():
    t = T("choice_1")
    got = await OverlayHost(t, None, timeout_s=1).ask("Which date?", ["20 Dec", "21 Dec"])
    card = t.cards()[0]
    assert got == "21 Dec" and card["kind"] == "choice"
    assert [c["label"] for c in card["choices"]] == ["20 Dec", "21 Dec"]


async def test_esc_on_the_choice_card_is_no_answer():
    t = T("cancel")
    assert await OverlayHost(t, None, timeout_s=1).ask("Which date?", ["20 Dec"]) is None


async def test_a_hand_off_with_no_answer_stops():
    t = T(None)
    assert await OverlayHost(t, None, timeout_s=0.2).hand_to_user("sign_in", "This needs you to sign in.") == "stop"
    t = T("did_it")
    assert await OverlayHost(t, None, timeout_s=1).hand_to_user("sign_in", "This needs you to sign in.") == "done"
    assert t.cards()[0]["kind"] == "stuck"


async def test_carry_on_waits_for_the_driver_and_stop_wins():
    class D:
        def __init__(self):
            self.paused, self.stopped = True, False

        def pause_requested(self):
            return self.paused

        def stop_requested(self):
            return self.stopped

    d, t = D(), T()
    task = asyncio.create_task(OverlayHost(t, None, d).wait_carry_on())
    await asyncio.sleep(0.3)
    assert not task.done()
    d.paused = False
    assert await asyncio.wait_for(task, 2) == "carry_on"
    d.paused, d.stopped = True, True
    assert await OverlayHost(t, None, d).wait_carry_on() == "stop"
