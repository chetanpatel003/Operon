"""Phase 4, step (a), F16: every tool's tier is in one table; act() refuses a
tool outside the calling profile's list (traced, one line to the user); Look
is read-only, and requests to copy or open go to the profile that can.
Offline; the Replay isolates data."""

from __future__ import annotations

import pytest

from backend.companion import act, profiles, router, session
from companion_replay import Replay


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_every_tool_has_a_tier_and_an_undo_row():
    screen = {"copy", "open_url", "handoff", "set_value", "click"}
    # phase 7 adds the Files tools; 7.2 the settings recipes; phase 8 the terminal steps
    # PR D1: media_play, the play key in the app the words named (undo: pause)
    # PR D2: app_read (a connected account's allowlisted search) and app_play (Spotify playback, undo: pause)
    assert set(act.KINDS) == screen | set(act.FILE_KINDS) | {"files_undo", "office_undo", "setting", "media_play", "app_read",
                                                             "app_play"} | set(act.TERM_KINDS)
    assert (act.TOOLS["app_read"].tier, act.TOOLS["app_play"].tier) == (act.READ_ONLY, act.REVERSIBLE)
    assert act.TOOLS["media_play"].tier == act.REVERSIBLE and act.TOOLS["media_play"].undo == "pause it again"
    assert (act.TOOLS["term_read"].tier, act.TOOLS["term_make"].tier, act.TOOLS["term_ask"].tier) == \
        (act.READ_ONLY, act.REVERSIBLE, act.IRREVERSIBLE)
    for kind in (*act.KINDS, "look"):
        tool = act.TOOLS[kind]
        assert tool.tier in act.TIERS and tool.undo
    assert act.TOOLS["look"].tier == act.READ_ONLY
    assert act.TOOLS["open_url"].undo.startswith("none")  # it has no undo, and says so
    assert all(act.TOOLS[k].tier == act.REVERSIBLE for k in screen)
    assert act.TOOLS["files_undo"].tier == act.REVERSIBLE
    assert act.TOOLS["setting"].tier == act.REVERSIBLE and act.TOOLS["setting"].undo == "set it back to the value it had"


def test_look_is_read_only():
    assert not profiles.LOOK.tools & profiles.ACTIONS
    assert {"copy", "handoff"} <= profiles.QUERY.tools
    assert "open_url" not in profiles.QUERY.tools and "open_url" in profiles.GUIDE.tools  # phase 8 (F79)
    assert "need_files" in profiles.QUERY.tools and "need_files" in profiles.LOOK.tools
    assert profiles.GUIDE_ONE_ACTION.tools & profiles.ACTIONS == {"copy", "open_url"}
    assert not profiles.GUIDE_ONE_ACTION.tools & profiles.GUIDING


def test_act_refuses_a_tool_outside_the_profiles_list(replay, monkeypatch):
    copied = []
    monkeypatch.setattr(session.CompanionHost, "set_clipboard", lambda self, text: copied.append(text) or True)
    snap = replay.fixture("finder")
    r = replay.run(snap, "what is this window?", 'say("It\'s a Finder window.")\ncopy("secret")', look=True)
    assert r.trace["profile"] == "look" and copied == []
    step = next(s for s in r.trace["steps"] if s["cmd"] == "copy")
    assert step["result"] == "refused:not_in_profile"
    assert [n["message"] for n in r.of("notice")] == [act.NOT_IN_LOOK]


def test_a_shortcut_only_has_its_own_tools():
    assert profiles.tools_of("shortcut:open_site") == {"open_url"}
    assert profiles.tools_of("nobody") == frozenset()


# -- routing: each request goes to a profile that can do it ----------------------------------
def R(**kw):
    return router.Request(**kw)


@pytest.mark.parametrize("text,profile,capture,rule", [
    ("copy that address", "guide", True, "words:action_on_screen"),
    ("open this link", "guide", True, "words:action_on_screen"),
    ("copy the email on my screen", "guide", True, "words:action_on_screen"),
    ("copy hello world to my clipboard", "query", False, "words:action_in_words"),
    ('copy "abc-123"', "query", False, "words:action_in_words"),
    ("open https://example.com/docs", "files", False, "words:open_site"),  # phase 8 (F79): Files opens pages
    ("walk me through making a new folder", "guide", True, "words:wants_guide"),
    ("reply to Priya", "guide", True, "words:wants_send"),
    ("email Sam the report", "guide", True, "words:wants_send"),
    ("what does this button do", "look", True, ""),
])
def test_each_request_goes_to_a_profile_that_can_do_it(text, profile, capture, rule):
    r = router.route(R(text=text))
    assert (r.profile, r.capture) == (profile, capture)
    if rule:
        assert rule == r.rule or r.capture_rule.endswith(rule)


def test_copy_that_address_is_one_look_one_action_then_done(replay, monkeypatch):
    copied = []
    monkeypatch.setattr(session.CompanionHost, "set_clipboard", lambda self, text: copied.append(text) or True)
    snap = replay.fixture("browser-form")
    # The model tries to plan a walkthrough as well: only the one action happens.
    reply = '\n'.join(['plan(["Find it", "Copy it"])', "step(1, 2)", 'copy("demo@example.com")',
                       'say("Copied the address.")'])
    r = replay.run(snap, "copy that address", reply)
    assert r.trace["path"] == "screen_action" and r.trace["profile"] == "guide"
    assert replay.captures == 1 and len(r.calls) == 1
    assert copied == ["demo@example.com"]
    assert not r.of("plan") and not r.of("step") and session.STATE.guide is None
    assert {s["cmd"]: s["result"] for s in r.trace["steps"]}["plan"] == "dropped:guiding"
    rec_id = r.trace["task_id"]
    assert rec_id and r.trace["task"]["state"] == "done"
    assert r.of("end")[-1]["guiding"] is False
