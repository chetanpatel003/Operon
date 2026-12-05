"""macOS TTS backend (backend/voice/tts.py) — the `say`-command path."""


import pytest

from backend.voice import tts

SAY_LISTING = (
    "Albert              en_US    # Hello! My name is Albert.\n"
    "Eddy (English (UK)) en_GB    # Hello! My name is Eddy.\n"
    "Majed               ar_001   # مرحبًا! اسمي ماجد.\n"
)


def test_parse_say_voices_handles_padded_and_spaced_names():
    voices = tts._parse_say_voices(SAY_LISTING)

    assert [v["name"] for v in voices] == ["Albert", "Eddy (English (UK))", "Majed"]
    assert voices[0] == {"id": "Albert", "name": "Albert", "gender": "unknown", "languages": ["en_US"]}
    assert voices[1]["languages"] == ["en_GB"]
    assert voices[2]["languages"] == ["ar_001"]


def test_parse_say_voices_skips_blank_and_malformed_lines():
    voices = tts._parse_say_voices("\n   \nnot a voice line\n" + SAY_LISTING.splitlines()[0] + "\n")

    assert len(voices) == 1
    assert voices[0]["name"] == "Albert"


def test_say_command_uses_the_chosen_voice():
    assert tts._say_command(voice_id="Eddy (English (UK))", rate=200) == [
        "say", "-r", "200", "-v", "Eddy (English (UK))",
    ]


darwin_only = pytest.mark.mac_only  # drives /usr/bin/say


@darwin_only
def test_say_command_never_omits_voice_when_none_is_chosen():
    # `say` with no -v resolves the OS default non-deterministically on some
    # Macs (measured: alternating between Alex and another voice from one
    # call to the next), which came out as "two different voices" in a
    # multi-sentence reply. An unset preference must still pin one voice.
    cmd = tts._say_command(voice_id="", rate=185)

    assert cmd[:3] == ["say", "-r", "185"]
    assert cmd[3] == "-v"
    assert cmd[4] in {v["name"] for v in tts.list_voices()}


@darwin_only
def test_default_voice_is_stable_across_calls():
    assert tts._default_mac_voice() == tts._default_mac_voice()
    assert tts._say_command(voice_id="", rate=185) == tts._say_command(voice_id="", rate=185)


def _wait_until_done(timeout: float) -> None:
    """tts.wait_until_done() with a deadline — a worker thread that dies before
    calling task_done() would otherwise hang the test run forever."""
    import threading

    t = threading.Thread(target=tts.wait_until_done, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), f"wait_until_done() did not return within {timeout}s"


@darwin_only
def test_list_voices_returns_installed_macos_voices():
    voices = tts.list_voices()

    assert len(voices) > 0
    assert all({"id", "name", "gender", "languages"} <= set(v) for v in voices)


@darwin_only
@pytest.mark.audible  # speaks "ok" out loud (F32)
def test_speak_then_wait_until_done_blocks_until_spoken():
    import time

    tts.set_rate(400)  # keep the audible part of the test short
    start = time.monotonic()
    tts.speak("ok")
    _wait_until_done(10)

    # `say` takes a few hundred ms to actually speak even one word; returning
    # instantly would mean the queue was drained without speaking.
    assert 0.1 < time.monotonic() - start < 10


@darwin_only
@pytest.mark.audible  # starts speaking a long sentence, then interrupts it (F32)
def test_interrupt_stops_utterance_in_progress():
    import time

    tts.set_rate(150)
    tts.speak("This is a deliberately long sentence that would take several seconds to finish speaking.")
    time.sleep(0.5)  # let `say` start
    start = time.monotonic()
    tts.interrupt()
    _wait_until_done(5)

    assert time.monotonic() - start < 1.0
