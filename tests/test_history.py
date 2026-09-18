"""Conversation history is sent to the model with every turn.

Previously each request carried only the current message, so the chat
looked like a thread in the UI while the model saw every message in
isolation — "i said it's allowed" meant nothing to it.
"""

from backend.main import _history_messages
from backend.models import ConversationMessage as M


def test_history_maps_role_and_text_to_chat_messages():
    hist = [M(role="user", text="hi"), M(role="assistant", text="hello"), M(role="user", text="how are you")]

    assert _history_messages(hist) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "how are you"},
    ]


def test_history_none_or_empty_is_empty():
    assert _history_messages(None) == []
    assert _history_messages([]) == []


def test_history_drops_leading_assistant_and_blank_turns():
    # Providers require the first turn to be the user's; blank turns are noise.
    hist = [M(role="assistant", text="welcome"), M(role="user", text="  "), M(role="user", text="q"), M(role="assistant", text="a")]

    assert _history_messages(hist) == [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]


def test_history_merges_consecutive_same_role_turns():
    hist = [M(role="user", text="one"), M(role="user", text="two"), M(role="assistant", text="ok")]

    assert _history_messages(hist) == [{"role": "user", "content": "one\n\ntwo"}, {"role": "assistant", "content": "ok"}]
