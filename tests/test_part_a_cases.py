"""Part A (intent-first routing spec): the backup rules, safe on their own. router_mode stays "rules".

One table: every phrase in the spec's "Cases" (plus the order wordings of item 4), run with Autopilot on and off and
with and without a look 30 s earlier, against its expected lane in rules mode. A lane is "profile:rule" or "SC:<name>"
for a code shortcut (router.shortcut, before routing). Where a case needs task state (a Files task a moment ago), the
row carries it. Never "query" for an order (item 4)."""

from __future__ import annotations

import pytest

from backend.companion import router

OFF = "files:words:autopilot_off"  # F262, autopilot_off_mode "files": the code line, then Files
AP = "autopilot:words:autopilot"
# (words, expected with AP off, expected with AP on, task state); the same with and without a recent look
CASES = [
    # the spec's 15 cases
    ("give me delhi to patna cheapest flights for tomorrow", OFF, AP, {}),                 # 1
    ("play F1 theme in spotify", "play:words:play_media", "play:words:play_media", {}),    # 2: the back-up rule (PR D1)
    ("play something else", "files:words:order", "files:words:order", {}),                 # 3
    ("what's the weather tomorrow", "query:no_screen_rule", "query:no_screen_rule", {}),   # 4: no Look after a look
    ("what does this button do", "look:screen_question", "look:screen_question", {}),      # 5
    ("how do I turn on dark mode", "guide:words:wants_guide", "guide:words:wants_guide", {}),  # 6
    ("tidy my downloads", "files:words:files", "files:words:files", {}),                   # 7
    ("turn on autopilot", "SC:autopilot_setting", "SC:autopilot_setting", {}),             # 8
    ("stop", "SC:bye", "SC:bye", {"voice": True}),                                         # 9
    ("what's my balance here", "look:screen_question", "look:screen_question", {}),        # 11
    ("rename it to final", "files:words:files_follow_up", "files:words:files_follow_up", {"files_recent": True}),  # 12
    ("what's on my screen", "look:screen_question", "look:screen_question", {}),           # 13
    ("book a cab to the airport", OFF, AP, {}),                                            # 14: never Query
    # item 4: order wordings, questions that are orders, Hinglish
    ("cheapest flight to Patna?", OFF, AP, {}),
    ("get me a cab to the airport", OFF, AP, {}),
    ("show me hotels in Goa under 3000", OFF, AP, {}),
    ("I need a hotel in Goa for two nights", OFF, AP, {}),
    ("find flights to Goa", OFF, AP, {}),
    ("mujhe kal ki delhi se patna flight dikha do", OFF, AP, {}),
    ("Delhi se Mumbai ki flight dhoondo", OFF, AP, {}),
    ("switch off autopilot", "SC:autopilot_setting", "SC:autopilot_setting", {}),
    ("autopilot chalu karo", "SC:autopilot_setting", "SC:autopilot_setting", {}),
    ("autopilot band karo", "SC:autopilot_setting", "SC:autopilot_setting", {}),
    ("enable autopilot", "SC:autopilot_setting", "SC:autopilot_setting", {}),
    ("autopilot off", "SC:autopilot_setting", "SC:autopilot_setting", {}),
    ("gaana chala do", "files:words:files_do", "files:words:files_do", {}),
    ("open youtube", "files:words:open_site", "files:words:open_site", {}),
    ("walk me through booking a flight", "guide:words:wants_guide", "guide:words:wants_guide", {}),
    ("skip this ad", "look:screen_question", "look:screen_question", {}),
]
# Case 10 ("the second one" in a flight task, AP on → Autopilot) and 15 ("Do it for me", a button, never words) need
# the intent call's task state (Part C); in rules mode "the second one" looks after a look and is Query otherwise.

# The 31 phrases of Chetan's Windows session (11 Dec, 18:23-19:22) go here once he sends them (Part E):
# (words, expected AP off, expected AP on, task state)
WINDOWS_SESSION_PHRASES: list[tuple[str, str, str, dict]] = [
    # PLACEHOLDER: waiting for Chetan's "Oculiz test session report"
]


def _lane(text, on, look, state):
    voice = state.get("voice", False)
    sc = router.shortcut(router.Request(text=text, voice=voice))
    if sc is not None:
        return "SC:" + sc.name
    r = router.route(router.Request(text=text, autopilot=on, voice=voice, files_recent=state.get("files_recent", False),
                                    has_history=look, since_look_s=30.0 if look else 1e9))
    return f"{r.profile}:{r.rule}"


@pytest.mark.parametrize("look", [False, True], ids=["no_look", "look_30s"])
@pytest.mark.parametrize("on", [False, True], ids=["ap_off", "ap_on"])
@pytest.mark.parametrize("text, off, on_lane, state", CASES + WINDOWS_SESSION_PHRASES,
                         ids=[c[0][:40] for c in CASES + WINDOWS_SESSION_PHRASES])
def test_each_case_takes_its_lane(text, off, on_lane, state, on, look):
    assert _lane(text, on, look, state) == (on_lane if on else off)


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("text", [c[0] for c in CASES])
def test_no_order_ever_lands_in_query(text, on):
    from backend.companion import router_rules as rules

    lane = _lane(text, on, False, {})
    if rules.order(text):
        assert not lane.startswith("query"), (text, lane)


def test_the_off_mode_line_gives_the_line_only():
    r = router.route(router.Request(text="book a cab to the airport", autopilot_off="line"))
    assert (r.profile, r.rule) == ("none", "words:autopilot_off") and r.line


def test_the_off_mode_defaults_to_files_and_only_settings_json_changes_it(monkeypatch, tmp_path):
    from companion_replay import isolate_data_dir

    from backend import settings

    isolate_data_dir(monkeypatch, tmp_path)
    assert settings.autopilot_off_mode() == "files"
    settings.save_raw({settings.AUTOPILOT_OFF_MODE_KEY: "line"})
    assert settings.autopilot_off_mode() == "line"
    settings.save_raw({settings.AUTOPILOT_OFF_MODE_KEY: "click everything"})
    assert settings.autopilot_off_mode() == "files"


def test_the_windows_placeholder_is_marked_until_chetan_sends_the_phrases():
    import inspect

    assert "PLACEHOLDER" in inspect.getsource(__import__(__name__))


def test_the_off_line_and_the_files_answer_never_share_a_line_id(monkeypatch, tmp_path):
    """The overlay keys lines by id: the code's off line and the Files lines after it in one turn must differ."""
    from companion_replay import Replay

    from backend.companion.autopilot import turn as ap_turn

    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", None)
    r = Replay(monkeypatch, tmp_path).run(None, "book a cab to the airport", 'say("I opened the cab site.")')
    ids = [e["id"] for e in r.of("line")]
    assert len(ids) >= 2 and len(ids) == len(set(ids)), ids
