"""UIX-A: the act.py and profiles.py changes leave every existing profile exactly as it was on main (9f6a7d3).

The expected values below were read from origin/main's code, not from this branch. (There is no separate "Apps" profile
in this repo: the profiles are Guide, Look, Query and Files, plus Guide's one-action variant and the shortcuts.)"""

from __future__ import annotations

import pytest

from backend.companion import act, profiles

MAIN_TOOLS = {
    "look": ("read_only", "nothing to undo: it only reads the screen"),
    "copy": ("reversible", "restore the clipboard as it was"),
    "open_url": ("reversible", "none: it opens a page in a new tab, which the user closes"),
    "handoff": ("reversible", "none here: the background job can be stopped in Oculiz"),
    "set_value": ("reversible", "restore the field's old value"),
    "click": ("reversible", "none: a click can't be taken back, so irreversible ones always ask first"),
    "list": ("read_only", "nothing to undo: it only reads a folder"),
    "stat": ("read_only", "nothing to undo: it only reads a file's details"),
    "search": ("read_only", "nothing to undo: it only reads folders"),
    "read_text": ("read_only", "nothing to undo: it only reads a file's text"),
    "size": ("read_only", "nothing to undo: it only adds up sizes"),
    "move": ("reversible", "move it back"), "rename": ("reversible", "rename it back"),
    "copy_file": ("reversible", "remove the copy"),
    "make_folder": ("reversible", "remove the folder while it's empty"),
    "trash": ("reversible", "put it back where it was (Oculiz's trash keeps the original path)"),
    "write_text": ("reversible", "restore the old version, kept before writing"),
    "empty_trash": ("irreversible", "none: the files are deleted, so it always asks"),
    "setting": ("reversible", "set it back to the value it had"),
    "files_undo": ("reversible", "none: it is the undo of a Files task"),
    "term_read": ("read_only", "nothing to undo: it only reads, or opens something to look at"),
    "term_make": ("reversible", "remove what was made"),
    "term_ask": ("irreversible", "it always asks first; Undo where the card says so"),
}
MAIN_KINDS = ("copy", "open_url", "handoff", "set_value", "click", "list", "stat", "search", "read_text", "size", "move",
              "rename", "copy_file", "make_folder", "trash", "write_text", "empty_trash", "setting", "files_undo",
              "term_read", "term_make", "term_ask")
MAIN_PROFILES = {
    "guide": {"arrow", "box", "card", "click", "copy", "done", "handoff", "next", "note", "num", "open_url", "plan",
              "point", "ring", "say", "set_value", "step", "target", "title", "underline", "wait_for_user"},
    "look": {"arrow", "box", "card", "need_files", "next", "note", "num", "point", "ring", "say", "target", "title",
             "underline"},
    "query": {"card", "copy", "handoff", "need_files", "need_screen", "next", "say", "title"},
    "files": {"copy_file", "done", "empty_trash", "list", "make_folder", "move", "rename", "say", "search", "setting",
              "size", "stat", "term_ask", "term_make", "term_read", "trash"},
}
MAIN_ONE = {"arrow", "box", "card", "copy", "next", "note", "num", "open_url", "point", "ring", "say", "target",
            "title", "underline"}
MAIN_SHORT = {"shortcut:open_site": {"open_url"}, "shortcut:undo": {"copy", "files_undo", "set_value", "setting"}}
# PR D1 (feature/play-media) adds one action and one code turn's tools; every entry above stays exactly as it was.
# The background lane (18 Dec 2026) adds one: taking back what it changed in an open Office document (office_live.py).
OFFICE_KINDS = ("office_undo",)
D1_KINDS = ("media_play", "app_read", "app_play")  # PR D2 adds the last two (connected.py)
D1_SHORT = {"play": {"open_url", "media_play", "app_read", "app_play"}, "connected": {"app_read", "open_url"},
            "shortcut:undo": {"media_play", "app_play", "key", "office_undo"}}  # PR G: a reversible combination's undo
MAIN_TIERS = {"guide": {"read_only", "reversible"}, "look": {"read_only", "reversible"},
              "query": {"read_only", "reversible"}, "files": {"irreversible", "read_only", "reversible"}}


@pytest.mark.parametrize("kind", list(MAIN_TOOLS))
def test_every_existing_tool_has_the_same_tier_and_undo(kind):
    t = act.TOOLS[kind]
    assert (t.tier, t.undo) == MAIN_TOOLS[kind]
    assert act.tier_of(act.Action(kind)) == MAIN_TOOLS[kind][0] or kind in ("click", "set_value")


def test_the_actions_act_runs_are_the_same_list():
    at = MAIN_KINDS.index("files_undo") + 1
    assert act.KINDS == MAIN_KINDS[:at] + OFFICE_KINDS + MAIN_KINDS[at:] + D1_KINDS


@pytest.mark.parametrize("name", list(MAIN_PROFILES))
def test_the_existing_profiles_have_the_same_tools_and_tiers(name):
    p = profiles.PROFILES[name]
    assert set(p.tools) == MAIN_PROFILES[name] and set(p.tiers) == MAIN_TIERS[name]
    assert profiles.tools_of(name) == p.tools


def test_the_one_action_profile_shortcuts_and_registry_are_the_same():
    assert set(profiles.GUIDE_ONE_ACTION.tools) == MAIN_ONE
    want = {k: set(v) for k, v in MAIN_SHORT.items()}
    for k, v in D1_SHORT.items():
        want[k] = want.get(k, set()) | v
    assert {k: set(v) for k, v in profiles.SHORTCUT_TOOLS.items()} == want
    # Part D (intent-first routing) adds the Answer lane: Look with an optional image, used in intent mode only
    assert set(profiles.PROFILES) == {"guide", "look", "query", "files", "answer"}
    assert profiles.tools_of("nobody") == frozenset()


def test_a_tool_outside_each_existing_profile_is_still_refused():
    from backend.companion import gate, scope as scope_mod
    for name in (*MAIN_PROFILES, "answer"):  # Part D's Answer too
        for kind in ("type", "select", "key", "scroll", "open_app", "wait_for", "back"):  # only autopilot's
            d = gate.decide(kind, {}, tier="reversible", tools=profiles.tools_of(name), scope=scope_mod.Scope())
            assert d.verdict == gate.REFUSE
