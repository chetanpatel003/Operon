"""UIX-A step 3 (F217): the autopilot profile has its tools, and nothing else; it stays unroutable (in PROFILES: no)."""

from __future__ import annotations

import pytest

from backend.companion import act, gate, profiles, scope as scope_mod
from backend.companion.autopilot import types as t
from backend.companion.autopilot.types import CommandKind

ACTIONS = ["click", "click_at", "type", "select", "key", "scroll", "open_url", "open_app", "wait_for", "back",  # H0
           "drag", "hover"]  # Freefall parity
OUTPUT = ["say", "ask", "done"]
INK = ["point", "circle", "arrow", "highlight", "clear"]  # Freefall parity: drawn on Oculiz's overlay, no act() tool
ARGS = {"click": {"x": 10, "y": 10}, "click_at": {"x": 10, "y": 10}, "type": {"ref": 1, "text": "x"}, "select": {"ref": 1, "text": "x"},
        "key": {"key": "Tab"}, "scroll": {"direction": "down"}, "open_url": {"url": "https://example.com/"},
        "open_app": {"app": "Notepad"}, "wait_for": {"text": "x"}, "back": {},
        "drag": {"x": 10, "y": 10, "x2": 50, "y2": 50}, "hover": {"x": 10, "y": 10}}


def test_the_profile_is_the_command_language():
    assert profiles.AUTOPILOT.name == t.PROFILE_NAME == "autopilot"
    assert profiles.AUTOPILOT.tools == frozenset(ACTIONS + OUTPUT + ["set_value"])  # set_value: escalate.run_step's typing
    assert {k.value for k in CommandKind} == set(ACTIONS + OUTPUT + INK)
    assert profiles.tools_of("autopilot") == profiles.AUTOPILOT.tools


def test_the_profile_stays_unroutable():
    assert "autopilot" in profiles.RESERVED and "autopilot" not in profiles.PROFILES


@pytest.mark.parametrize("kind", ACTIONS)
def test_each_command_is_accepted_in_the_autopilot_profile(kind):
    tool = act.TOOLS[kind]
    assert tool.tier in act.TIERS and tool.undo
    d = gate.decide(kind, ARGS[kind], tier=act.tier_of(act.Action(kind, ARGS[kind])),
                    tools=profiles.tools_of("autopilot"), scope=scope_mod.Scope())
    assert d.verdict != gate.REFUSE, (kind, d)


@pytest.mark.parametrize("kind", ACTIONS)
def test_a_command_is_refused_for_a_profile_without_it(kind):
    d = gate.decide(kind, ARGS[kind], tier=act.tier_of(act.Action(kind, ARGS[kind])),
                    tools=profiles.tools_of("query"), scope=scope_mod.Scope())  # Query has none of them
    assert d.verdict == gate.REFUSE


OUTSIDE = ["move", "rename", "copy_file", "make_folder", "trash", "write_text", "empty_trash", "list", "read_text",
           "term_read", "term_make", "term_ask", "setting", "files_undo", "copy", "handoff", "run_command",
           "shell", "bash", "exec", "need_files", "need_screen", "point", "plan", "step"]


@pytest.mark.parametrize("kind", OUTSIDE)
def test_anything_outside_the_tool_list_is_refused(kind):
    d = gate.decide(kind, {}, tier=act.REVERSIBLE, tools=profiles.tools_of("autopilot"), scope=scope_mod.Scope())
    assert d.verdict == gate.REFUSE and d.row == "not_in_profile"


def test_the_profile_has_no_terminal_file_or_shell_like_tool():
    tools = profiles.AUTOPILOT.tools
    assert not tools & set(act.FILE_KINDS) and not tools & set(act.TERM_KINDS)
    assert not tools & {"setting", "files_undo", "handoff", "copy", "need_files"}
    for name in tools:
        assert not any(w in name for w in ("term", "file", "shell", "bash", "exec", "script", "run", "cmd", "command"))
    assert not tools & profiles.FILES.tools - {"say", "done"}


def test_driver_only_kinds_are_not_part_of_what_the_shell_runs():
    assert not set(act.AUTOPILOT_KINDS) & set(act.KINDS)
    assert set(act.AUTOPILOT_KINDS) == {"type", "select", "key", "open_app", "scroll", "wait_for", "back",
                                        "click_at",  # H0: a click at a point, run by a Driver
                                        "drag", "hover"}  # Freefall parity: Drive's pointer, run by a Driver


async def test_act_never_runs_a_driver_kind_itself():
    class Tr:
        def __init__(self): self.steps = []
        def step(self, *a, **k): self.steps.append(a); return {}
    class Turn:
        tr = Tr()
        def emit(self, *_): pass
    res = await act.run(Turn(), object(), act.Action("type", {"ref": 1, "text": "x"}), act.REVERSIBLE)
    assert res.status == "refused" and res.detail["reason"] == "driver_only"
