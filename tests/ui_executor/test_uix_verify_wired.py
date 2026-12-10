"""UIX-A step 7: verify is F120's own check (guide_advance.verify, and so guide_check.verdict), not a stub, not a copy."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from uix_loop_helpers import GOAL, FakeHost, ScriptDecider, form_driver, ref

from backend.companion import escalate, guide_advance, guide_check
from backend.companion.autopilot import errors, loop as L, verify as V
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind, ExpectedChangeLike

AUTOPILOT_DIR = Path(V.__file__).parent


def test_the_loop_verifies_with_f120_by_default_and_the_stub_is_gone():
    assert L.DEFAULT_VERIFY is V.check
    assert not hasattr(L, "verify_stub") and not hasattr(L, "VERIFY_IS_STUB") and not hasattr(L, "VerifyNotWired")


def test_f120s_plan_step_dict_satisfies_the_protocol():
    texts, metas = guide_advance.normalize([{"step": "Click Search", "name": "Search", "match": "Results",
                                             "expected_change": "page-changed"}, "a plain step"])
    got = V.PlanStepChange.from_meta(metas[0])
    assert isinstance(got, ExpectedChangeLike)
    assert (got.expected_change, got.match, got.name) == ("page_changed", "Results", "Search")
    plain = V.PlanStepChange.from_meta(metas[1])  # a step with no meta at all
    assert isinstance(plain, ExpectedChangeLike) and (plain.expected_change, plain.match, plain.name) == ("", "", "")


async def _observe(driver):
    return await driver.observe()


_ref = ref


def click(name):
    return lambda obs: f"click @{ref(obs, name)}"


async def test_the_verify_step_calls_f120s_function_with_the_steps_expected_change(monkeypatch):
    seen = []
    real = guide_advance.verify

    async def spy(turn, host, inst):
        seen.append((inst.expected, inst.target_fp["name"]))
        return await real(turn, host, inst)

    monkeypatch.setattr(guide_advance, "verify", spy)
    d = form_driver()
    obs = await d.observe()
    cmd = Command(CommandKind.CLICK, ref=_ref(obs, "Search"),
                  expect=V.PlanStepChange.from_meta({"expected_change": "page_changed"}))
    res = await d.act(cmd)
    assert await V.check(cmd, obs, await d.observe(), res, look_again=d.observe) == "done"
    assert seen == [("page_changed", "Search")]


async def test_a_loop_run_goes_through_f120s_rule(monkeypatch):
    judged = []
    real = guide_check.verdict

    def spy(*a, **k):
        res = real(*a, **k)
        judged.append(res.result if res else None)
        return res

    monkeypatch.setattr(guide_check, "verdict", spy)
    d = form_driver()
    ap = L.Autopilot(goal=GOAL, driver=d, decider=ScriptDecider([click("Search"), 'done "Listed"']), host=FakeHost(),
                     enabled=lambda: True)  # no verify passed: the default
    res = await ap.run()
    assert res.state == L.DONE and judged and judged[0] == escalate.DONE


def dead_button(text="Nothing to see"):
    return FakeDriver([Screen("a", [FakeControl("button", "Refresh")], data_text=text, where="https://a.test/")])


async def test_a_dead_button_fails_and_so_does_the_enter_retry_then_guide():
    d = dead_button()
    d.screens["a"].controls[0].state = frozenset({"focused"})  # F231: Enter only while the button holds focus
    host = FakeHost()
    ap = L.Autopilot(goal="click Refresh on a.test", driver=d, decider=ScriptDecider([click("Refresh")]), host=host,
                     enabled=lambda: True)
    res = await ap.run()
    acts = [c[1] for c in d.calls if c[0] == "act"]
    assert [(c.kind, c.key) for c in acts] == [(CommandKind.CLICK, ""), (CommandKind.KEY, "Enter")]
    assert (res.state, res.reason) == (L.TO_GUIDE, errors.HANDED_TO_GUIDE)


async def test_the_expected_change_none_is_not_checked():
    d = dead_button()
    obs = await d.observe()
    cmd = Command(CommandKind.CLICK, ref=_ref(obs, "Refresh"), expect=V.PlanStepChange("none"))
    res = await d.act(cmd)
    assert await V.check(cmd, obs, await d.observe(), res) == "done"


async def test_page_text_that_appears_is_not_nothing_changed():
    d = dead_button()
    obs = await d.observe()
    cmd = Command(CommandKind.CLICK, ref=_ref(obs, "Refresh"))
    d.screens["a"].data_text = "Thanks, sent"
    assert await V.check(cmd, obs, await d.observe(), ActResult(True)) == "unsure"  # not "failed": never clicked again


async def test_a_page_that_is_slow_to_change_gets_f120s_second_look():
    d = dead_button()
    obs = await d.observe()
    cmd = Command(CommandKind.CLICK, ref=_ref(obs, "Refresh"))
    same = await d.observe()
    d.screens["a"].where = "https://a.test/loaded"
    looks = []

    async def again():
        looks.append(1)
        return await d.observe()

    assert await V.check(cmd, obs, same, ActResult(True), look_again=again) == "done" and looks == [1]


@pytest.mark.parametrize("value,expected", [("Delhi", "done"), ("", "failed")])
async def test_a_typed_value_is_judged_by_the_field(value, expected):
    d = FakeDriver([Screen("a", [FakeControl("textbox", "From", value="")], where="https://a.test/")])
    obs = await d.observe()
    cmd = Command(CommandKind.TYPE, ref=_ref(obs, "From"), text="Delhi")
    d.screens["a"].controls[0].value = value
    assert await V.check(cmd, obs, await d.observe(), ActResult(True)) == expected


def test_there_is_no_second_copy_of_the_check():
    """Nothing in autopilot/ judges a before and after screen itself, and only verify.py reaches F120."""
    for path in AUTOPILOT_DIR.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        defs = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        assert not defs & {"judge", "verdict", "wait_for_change", "EXPECTED_CHANGES"}, path.name
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert "judge" not in attrs, path.name
        text = path.read_text(encoding="utf-8")
        if path.name not in ("verify.py", "types.py"):  # types.py: the contract's copy of the kind names only
            assert "guide_advance." not in text and "guide_check" not in text, path.name
    src = (AUTOPILOT_DIR / "verify.py").read_text(encoding="utf-8")
    assert "await guide_advance.verify(turn, host, inst)" in src and "no_change" not in src and ".judge(" not in src
