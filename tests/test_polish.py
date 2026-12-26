"""Control prioritising, voice phrasing and the Gemini fallback ladder."""

from backend.companion import brain, uia
from backend.voice import natural


def _c(name, y=0, x=0):
    return {"kind": "button", "name": name, "rect": [x, y, 40, 20], "enabled": True}


def test_prioritise_keeps_what_the_question_names():
    controls = [_c(f"Button {i}", y=i * 30) for i in range(200)] + [_c("Sort & Filter", y=9000)]
    kept = uia.prioritise(controls, "Highlight the button to sort column A", 110)
    assert len(kept) == 110
    assert any(c["name"] == "Sort & Filter" for c in kept)
    # Still in reading order (the list is numbered for the model).
    ys = [c["rect"][1] for c in kept]
    assert ys == sorted(ys)


def test_prioritise_leaves_short_lists_alone():
    controls = [_c("Save"), _c("Open")]
    assert uia.prioritise(controls, "sort", 110) == controls


def test_voice_speaks_whole_sentences():
    text = "Click any cell in column A first, then open Sort and Filter on the right of the Home tab. Pick Sort A to Z."
    parts = natural.phrases(text)
    assert parts[-1] == "Pick Sort A to Z."
    assert "then open Sort and Filter on the right of the Home tab." in parts


def test_voice_starts_quickly_on_a_long_opening_sentence():
    text = ("Rohit Sharma is an Indian cricketer and the current captain of the Indian national team, "
            "known for his elegant batting.")
    first = natural.phrases(text)[0]
    assert len(first.split()) <= 13


def test_gemini_ladder_order():
    assert brain.GEMINI_LADDER[0] == "gemini-flash-latest"
    assert brain.GEMINI_LADDER[1] == "gemini-flash-lite-latest"


def test_status_endpoint_accepts_router_modes():
    from backend.models import StatusResponse

    for mode in ("instant", "smart", "llm", "rule_based"):
        StatusResponse(connected_tools={}, router_mode=mode)


def test_model_command_parsing():
    from backend.companion.intent import model_command

    assert model_command("Route to the best model") == "best"
    assert model_command("switch to Claude") == "claude"
    assert model_command("go back to Oculiz") == "auto"
    assert model_command("use chatgpt for this and summarize the sheet") is None  # bug 182: more than a switch is the AI's to read
    assert model_command("who is the best batsman") is None
    assert model_command("what is the best model for coding") is None
