"""The pack format: P1-P4 registered, every verb well formed (tier, undo,
card wording for tier 3, an executor in the platform layer, fact templates
whose fields are plain names), and every verb reachable from the parser."""

from __future__ import annotations

import re
import string

import pytest

from backend.companion.terminal.command import ASK_FIRST, CHANGE, READ
from backend.companion.terminal.pack import Pack, Verb, packs, register

ALL = [v for p in packs().values() for v in p.verbs]


def test_packs_p1_to_p4():
    assert list(packs()) == ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10", "P11"]
    assert all(p.default_on for k, p in packs().items() if k != "P11")
    assert not packs()["P11"].default_on  # F112: scripts are off until a sandbox design is approved
    assert packs()["P3"].always_ask and packs()["P4"].always_ask and packs()["P11"].always_ask  # scripts always ask
    assert not packs()["P1"].always_ask and not packs()["P2"].always_ask


@pytest.mark.parametrize("v", ALL, ids=[v.name for v in ALL])
def test_verb_well_formed(v):
    assert re.fullmatch(r"[a-z_]+", v.name)
    assert v.tier in (READ, CHANGE, ASK_FIRST)
    if v.name != "cd":
        assert v.executor.startswith("backend.companion.platform."), "only the platform layer acts"
        assert v.fact, "a verb that does something says what it did"
        assert v.what
    if v.tier >= CHANGE:
        assert v.undo in ("journal", "none")
    if v.tier == ASK_FIRST:
        assert v.card
    if v.undo == "none" and v.tier == ASK_FIRST and v.name in ("empty_oculiz_trash", "empty_system_trash"):
        assert "can't be undone" in v.card
    for tpl in [*v.fact.values(), v.card]:
        for _, field, spec, conv in string.Formatter().parse(tpl):
            if field is not None:
                assert re.fullmatch(r"[a-z_]+", field) and not spec and not conv, (v.name, tpl)


def test_card_warnings_from_the_design():
    from backend.companion.terminal.pack import verb

    assert "Unsaved work in it may be lost" in verb("quit_app").card
    assert "Apps may be slower the first time" in verb("caches_clear").card
    assert "This can't be undone" in verb("empty_system_trash").card
    assert "Downloads" in verb("download").card


def test_register_refuses_bad_verbs():
    with pytest.raises(ValueError):
        register(Pack("PX", "x", "x", verbs=(Verb("bad", "PX", CHANGE, "backend.companion.platform.x:y", {"": "x"}),)))
    with pytest.raises(ValueError):
        register(Pack("PY", "x", "x", verbs=(Verb("bad2", "PY", ASK_FIRST, "m:f", {"": "x"}, undo="none"),)))
    with pytest.raises(ValueError):
        register(Pack("PZ", "x", "x", verbs=(Verb("list", "PZ", READ, "m:f", {"": "x"}),)))


def test_every_verb_reachable_from_the_parser():
    import test_terminal_parse as T

    seen = {v for _, _, v, _ in T.CASES} | {"cd", "script"}  # a script is a ```python block, not a line
    assert {v.name for v in ALL} <= seen
