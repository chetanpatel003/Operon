"""F1: speech recognition hints. A language and an Indian-locale style line, and a vocabulary from the names on screen,
the open apps and the task's words, go only to the local speech-to-text (Whisper's language and initial_prompt). Also,
one general line in the planner and intent prompts: heard words may be misheard. Made-up names only."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backend.companion import hearing, session

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("loc,want", [("en_IN", True), ("hi-IN", True), ("en-IN", True), ("en_GB", False),
                                      ("en_US", False), ("", False), ("ta_IN.UTF-8", True)])
def test_indian_locales(loc, want):
    assert hearing.indian(loc) is want
    assert (hearing.style(loc, "en") == hearing.STYLE_IN) is want


def test_language_and_the_hindi_choice():
    assert hearing.language(None) == "en" and hearing.language("auto") is None and hearing.language("hi") == "hi"
    assert hearing.style("en_US", "hi") == hearing.STYLE_IN


def test_the_vocabulary_is_built_from_screen_names_apps_and_the_task():
    prep = SimpleNamespace(window={"title": "Quarterly Plan.docx — Edited", "app": "Wordly"},
                           under={"title": "Brightline Music", "app": "Tunebox"}, monitor=None)
    controls = [{"name": "Zephyrine Tales"}, {"name": "Password", "secure": True}, {"name": "OK"},
                {"name": "Zephyrine Tales"}]
    names = hearing.screen_names(prep, lambda: controls)
    vocab = hearing.vocabulary(names, ["Notely", "Wordly"], hearing.task_words("play Lumora on Tunebox please"))
    assert vocab[:4] == ["Quarterly Plan.docx", "Wordly", "Brightline Music", "Tunebox"]
    assert "Zephyrine Tales" in vocab and "Notely" in vocab and "Lumora" in vocab
    assert "Password" not in vocab and "OK" not in vocab and vocab.count("Wordly") == 1


def test_the_vocabulary_is_capped():
    vocab = hearing.vocabulary([f"Name{i} " + "x" * 30 for i in range(100)])
    assert len(vocab) <= hearing.MAX_TERMS and sum(len(v) + 2 for v in vocab) <= hearing.MAX_CHARS


def test_prompt_puts_oculiz_first_and_the_style_last():
    p = hearing.prompt(["Brightline", "Oculiz"], hearing.STYLE_IN)
    assert p.startswith("Vocabulary: Oculiz, Brightline, ") and p.endswith("(Hinglish).") and p.count("Oculiz") == 1


def test_prompt_always_carries_the_everyday_names_after_the_turns_own_words():
    p = hearing.prompt(["Brightline"], "")
    body = p.removeprefix("Vocabulary: ").removesuffix(".")
    terms = body.split(", ")
    assert terms[:2] == ["Oculiz", "Brightline"]
    for name in ("Gmail", "Spotify", "YouTube", "WhatsApp", "PDF"):
        assert name in terms
    assert len(p) <= hearing.MAX_PROMPT_CHARS + 40


def test_the_turns_words_beat_the_everyday_names_when_the_prompt_is_full():
    many = [f"Term{i}xxxxxxxxxxxx" for i in range(80)]
    terms = hearing.prompt(many, "").removeprefix("Vocabulary: ").removesuffix(".").split(", ")
    assert terms[1] == "Term0xxxxxxxxxxxx" and "Gmail" not in terms
    assert len(", ".join(terms)) <= hearing.MAX_PROMPT_CHARS


def test_a_name_in_both_lists_is_said_once_and_in_the_turns_spelling():
    terms = hearing.prompt(["gmail", "Spotify Premium"], "").removeprefix("Vocabulary: ").removesuffix(".").split(", ")
    assert terms.count("gmail") == 1 and "Gmail" not in terms and "Spotify Premium" in terms


def test_speech_to_text_uses_a_beam_of_five():
    from backend.voice import stt

    assert stt.FAST["beam_size"] == 5


def test_heard_sends_the_hints_to_the_local_model_only(monkeypatch):
    seen = {}

    class Model:
        def transcribe(self, audio, **kw):
            seen.update(kw)
            return iter([SimpleNamespace(text="open brightline", no_speech_prob=0.01, avg_logprob=-0.2)]), None

    from backend.voice import stt

    monkeypatch.setattr(stt, "_get_model", lambda: Model())
    monkeypatch.setattr(hearing, "os_locale", lambda: "en_IN")  # the style line is worked out inside heard()
    text, clear = session.heard(np.ones(1600, dtype=np.float32) * 0.1, ["Brightline Music"])
    assert text == "open brightline" and clear
    assert seen["initial_prompt"] == hearing.prompt(["Brightline Music"], hearing.STYLE_IN)
    assert seen["initial_prompt"].startswith("Vocabulary: Oculiz, Brightline Music, ")
    assert seen["initial_prompt"].endswith(hearing.STYLE_IN) and seen["beam_size"] == 5
    assert seen["language"] == "en"


def test_hints_for_a_turn_use_the_front_window_and_the_task(monkeypatch):
    from backend.companion import platform

    class P:
        def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
            assert timeout <= hearing.SNAPSHOT_TIMEOUT_S
            return [{"name": "Zephyrine Tales"}]

        def windows(self, area=None, point=None):
            return SimpleNamespace(stack=[{"app": "Tunebox"}, {"app": "Notely"}])

    monkeypatch.setattr(platform, "get", lambda: P())
    prep = SimpleNamespace(window={"title": "Search", "app": "Tunebox", "hwnd": 1},
                           monitor=SimpleNamespace(x=0, y=0, w=100, h=100), under=None)
    monkeypatch.setattr(session.STATE.tasks, "active", SimpleNamespace(goal="play Lumora"))
    words = session._hints_for(SimpleNamespace(prep=prep))
    assert {"Zephyrine Tales", "Tunebox", "Notely", "Lumora"} <= set(words)


def test_hints_never_break_a_turn(monkeypatch):
    from backend.companion import platform

    def boom():
        raise RuntimeError("no platform")

    monkeypatch.setattr(platform, "get", boom)
    assert session._hints_for(SimpleNamespace(prep=None)) == []


def test_no_new_destination():
    """The hints go only to the local speech-to-text: hearing.py reaches no network, client or upload code."""
    src = (ROOT / "backend" / "companion" / "hearing.py").read_text(encoding="utf-8")
    for bad in ("httpx", "requests", "websockets", "socket", "urllib.request", "clients", "oculiz_account", "brain"):
        assert not re.search(rf"\b(?:import|from)\s+[.\w]*{re.escape(bad)}\b", src), bad
    stt = (ROOT / "backend" / "voice" / "stt.py").read_text(encoding="utf-8")
    assert "faster_whisper" in stt and "WhisperModel" in stt  # local, on this computer


def test_the_prompts_say_heard_words_may_be_misheard_within_their_caps():
    from backend.companion import intent_call
    from backend.companion.engine import planner
    from backend.companion.trace import estimate_tokens

    assert "may be misheard" in intent_call.SYSTEM and "similar-sounding on-screen name" in intent_call.SYSTEM
    assert estimate_tokens(len(intent_call.SYSTEM)) < 950  # 900 until 18 Dec: live questions + lists in answers added ~27
    assert "may be misheard" in planner.SYSTEM and "Loomin Report" in planner.SYSTEM  # a made-up example
    for words in ("fairytale", "fairy tale", "chatgpt", "charge-gpt", "dog file", "bird file"):
        assert words not in intent_call.SYSTEM.lower() and words not in planner.SYSTEM.lower()


def test_heard_keeps_its_two_argument_contract():
    """Callers and test doubles call heard(audio, hint_words): the style line is worked out inside, never a third
    argument (the context harness replaces heard with a two-argument stand-in)."""
    import inspect

    assert list(inspect.signature(session.heard).parameters) == ["audio", "hint_words"]
    src = inspect.getsource(session._hear)
    assert "asyncio.to_thread(heard, audio, hints)" in src

