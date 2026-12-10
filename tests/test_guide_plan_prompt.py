"""F120b: the Guide prompt asks for the plan in the object form (the form the instant path can use)."""

from __future__ import annotations

import re

from backend.companion import guide_advance, prompt, script


def _example_plan_call() -> str:
    """The plan(...) example in the "FIRST guided reply only" rule, exactly as the prompt writes it."""
    m = re.search(r'FIRST guided reply only: (plan\(\[.*?\]\))', prompt.SYSTEM)
    assert m, "the guided-reply rule no longer shows a plan([...]) example"
    return m.group(1).replace(", ...", "")


def test_the_prompt_example_plan_is_in_the_object_form_and_parses():
    name, args, kwargs = script.parse_call(_example_plan_call())
    cmd = script.build(name, args, kwargs, script.Canvas(1000, 800))
    assert cmd.cmd == "plan"
    assert cmd.args["steps"] == ["Select your data", "Open the Insert tab", "Click PivotTable"]
    assert cmd.args["meta"][1] == {"name": "Insert", "expected_change": "page_changed"}
    assert cmd.args["meta"][2] == {"name": "PivotTable", "expected_change": "window_opened"}


def test_the_prompt_asks_for_objects_not_bare_sentences():
    assert "Write every step as an object, never a bare sentence" in prompt.SYSTEM
    assert 'plan(["step", "step", ...])' not in prompt.SYSTEM
    assert "each step an object" in prompt.GUIDE_HINT


def test_the_prompt_names_every_expected_change_and_warns_about_the_same_window_ones():
    for kind in guide_advance.EXPECTED_CHANGES:
        assert kind in prompt.SYSTEM, kind
    assert "ONLY when the screen stays exactly as it is" in prompt.SYSTEM
    assert "if you are not sure, leave expected_change out" in prompt.SYSTEM
