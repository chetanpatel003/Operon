"""Shared fakes for the engine's tests: a host that records, a test actor, and a small screen set."""

from __future__ import annotations

from typing import Optional, Sequence

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane


class RecHost:
    def __init__(self, confirm: bool = True, answer: Optional[str] = "yes") -> None:
        self.confirm_answer, self.answer = confirm, answer
        self.cards: list[str] = []
        self.plans: list[list[str]] = []
        self.said: list[str] = []
        self.asked: list[str] = []

    async def plan_card(self, lines: Sequence[str]) -> None:
        self.plans.append(list(lines))

    async def confirm(self, card_text: str) -> bool:
        self.cards.append(card_text)
        return self.confirm_answer

    async def say(self, text: str) -> None:
        self.said.append(text)

    async def ask(self, question: str, choices) -> Optional[str]:
        self.asked.append(question)
        return self.answer


class DirectActor:
    """Tests only: stands in for GateActor (act() and the gate are tested on their own). Records every call."""

    def __init__(self, driver) -> None:
        self.driver = driver
        self.calls: list = []

    async def __call__(self, cmd, ctl, obs, confirmed):
        self.calls.append((cmd, confirmed))
        return await self.driver.act(cmd)


def mail_driver(secure_password: bool = True) -> FakeDriver:
    compose = Screen("compose", [
        FakeControl("textbox", "To"),
        FakeControl("textbox", "Subject"),
        FakeControl("button", "Send"),
        FakeControl("textbox", "Password", secure=secure_password),
    ], data_text="New message", title="New message", where="Mail", on={"Send": "sent"})
    sent = Screen("sent", [FakeControl("button", "New message")], data_text="Message sent", title="Sent",
                  where="Mail")
    return FakeDriver([compose, sent], lane=Lane.DESKTOP)
