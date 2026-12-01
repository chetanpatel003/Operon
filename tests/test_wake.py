"""'Hey Oculiz' phrase matching (backend/companion/wake.py)."""

import pytest

from backend.companion.wake import match_wake

CASES = {
    # How Whisper actually writes the name, with and without a question after it.
    "Hey Oculiz.": "",
    "Hey O'Culles!": "",
    "Hey O'Cullis, what is this error on my screen?": "what is this error on my screen?",
    "Hey, Oculus, what is this error?": "what is this error?",
    "Okay Oculiz turn this into a table": "turn this into a table",
    "hey O cool is open my email": "open my email",
    "Oculiz, open my mail": "open my mail",
    "Oculus.": "",
    # Everyday speech that must not wake it.
    "Oh, cool.": None,
    "Okay, cool.": None,
    "Hey, cool.": None,
    "Oculus makes headsets": None,
    "I bought an Oculus headset yesterday": None,
    "Hey Cortana": None,
    "Hey, can you pass me the salt?": None,
    "Thanks for watching!": None,
    "": None,
}


@pytest.mark.parametrize("text,command", CASES.items())
def test_match_wake(text, command):
    matched, rest = match_wake(text)
    if command is None:
        assert not matched
    else:
        assert matched and rest == command
