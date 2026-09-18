"""Gemini client must carry the whole conversation, not just user turns."""

from backend.clients.gemini_client import _to_gemini_contents


def test_gemini_contents_keeps_assistant_turns_as_model_role():
    msgs = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "what did you say?"},
    ]

    assert _to_gemini_contents(msgs, images=[]) == [
        {"role": "user", "parts": ["hi"]},
        {"role": "model", "parts": ["hello"]},
        {"role": "user", "parts": ["what did you say?"]},
    ]


def test_gemini_contents_attaches_images_to_the_final_user_turn():
    msgs = [{"role": "user", "content": "describe"}]
    img = {"mime_type": "image/jpeg", "data": b"\xff\xd8"}

    contents = _to_gemini_contents(msgs, images=[img])

    assert contents == [{"role": "user", "parts": ["describe", img]}]
