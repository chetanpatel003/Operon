"""Bug 95: any box on the screen named like an AI's prompt made the whole screen an AI chat, where Send never asks.
WhatsApp has a search box called "Ask Meta AI or Search", and mail apps have an AI panel beside the email."""

import pytest

from backend.companion import commits
from backend.companion.autopilot import tiers
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine.safety import Safety

CHAT = "send hi to tarun"
ASK = "ask it what a black hole is"


def screen(*boxes, title="", where="Orbix", cursor=None):
    cs = [Control(i, "textbox", n, frozenset({"focused"}) if i == cursor else frozenset(), "hi") for i, n in enumerate(boxes, 1)]
    return Observation(Lane.DESKTOP, (*cs, Control(9, "button", "Send")), where=where, title=title)


def kinds(cmd, obs, words):
    """What both users of the rule say: Autopilot's Check and the engine's safety."""
    ctl = obs.control(cmd.ref) if cmd.ref is not None else None
    return {tiers.commit_of(cmd, obs, build(words)), Safety(None).commit_of(cmd, ctl, obs, words)}


CLICK, ENTER = Command(CommandKind.CLICK, ref=9), Command(CommandKind.KEY, key="Enter")


@pytest.mark.parametrize("boxes, title", [
    (("Ask Meta AI or Search", "Type a message to Tarun Mehra"), "WhatsApp"),
    (("Ask Meta AI or Search", ""), "WhatsApp"),          # the message box has no name the screen can read
    (("Ask Meta AI or Search",), "WhatsApp"),             # ... or isn't listed at all
    (("Ask Gemini", "Message Body", "Subject"), "Inbox"),  # an AI's panel beside an email
    (("Ask Copilot", "Reply"), "Thread"),
    (("Ask anything", ""), "Orbix"),
    (("Type a message",), "Claude"),                       # a chat with a person of that name
    (("Message Body",), "claude.ai receipt - Mail"),       # an email about one
])
@pytest.mark.parametrize("cmd", [CLICK, ENTER])
def test_a_send_to_people_asks_whatever_ai_box_is_on_the_screen(boxes, title, cmd):
    assert kinds(cmd, screen(*boxes, title=title), CHAT) == {commits.SEND}


@pytest.mark.parametrize("boxes, title, where", [
    (("Write your prompt to Claude",), "New chat - Claude - Microsoft Edge", "msedge"),
    (("Address and search bar", "Ask anything"), "Orbix chat", "Google Chrome"),
    (("Message ChatGPT", "Search chats"), "ChatGPT", "ChatGPT"),
    (("",), "ChatGPT", "ChatGPT"),                         # its own window, the box has no name
    (("Reply",), "", "https://claude.ai/chat/1"),          # its own page, whatever the box is called
])
@pytest.mark.parametrize("cmd", [CLICK, ENTER])
def test_an_ai_chat_still_doesnt_ask(boxes, title, where, cmd):
    assert kinds(cmd, screen(*boxes, title=title, where=where), ASK + " and send it") == {""}


def test_enter_in_the_ai_box_itself_doesnt_ask_beside_a_chat():
    obs = screen("Ask Meta AI or Search", "Type a message", cursor=1)
    assert kinds(ENTER, obs, CHAT) == {""}
    email = screen("Ask Gemini", "Message Body", cursor=2)
    assert kinds(ENTER, email, CHAT) == {""}  # a new line in the email (bug 98); Cmd+Enter is what sends it
    assert kinds(Command(CommandKind.KEY, key="cmd+enter"), email, CHAT) == {commits.SEND}
