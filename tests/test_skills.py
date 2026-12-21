"""Skills: filing under Experts, finding recorded controls again, replay
scripts, voice commands, walkthrough capture and the time-saved ledger."""

import asyncio

import pytest

from backend import skills
from backend.companion import intent, script


@pytest.fixture(autouse=True)
def _skills_switched_on(monkeypatch):
    """Skills are off for launch (skills.ENABLED); these tests keep the stored code working."""
    from backend import skills as _sk

    monkeypatch.setattr(_sk, "ENABLED", True)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OCULIZ_NO_JOURNAL", "1")
    # No AI naming in tests: the rule-based title stands.
    async def no_ai(_skill):
        return None
    monkeypatch.setattr(skills, "_name_with_ai", no_ai)
    yield tmp_path


def _step(name, kind="button", action="click", value="", proc="excel.exe"):
    s = {"action": action, "target": {"name": name, "kind": kind}, "window": {"title": "Book1 - Excel", "process": proc}}
    if value:
        s["value"] = value
    return s


@pytest.mark.parametrize("proc,text,expert", [
    ("excel.exe", "Sales pivot", "data"),
    ("chrome.exe", "Returns - GST Portal - Google Chrome", "accountant"),
    ("tallyprime.exe", "", "accountant"),
    ("code.exe", "", "coder"),
    ("winword.exe", "Draft letter", "writer"),
    ("powerpnt.exe", "", "office"),
    ("chrome.exe", "YouTube", "research"),
    ("unknownapp.exe", "", "office"),
])
def test_categorise(proc, text, expert):
    assert skills.categorise(proc, text) == expert


def test_wording():
    assert skills.say_for("click", {"name": "Insert", "kind": "tab"}) == "Go to the “Insert” tab"
    assert skills.say_for("type", {"name": "Name", "kind": "edit"}, "John") == "Type “John” in “Name”"
    assert skills.say_for("click", {"name": "", "kind": "button"}) == "Click here"


def test_match_control_prefers_name_and_kind():
    controls = [{"id": 1, "kind": "menuitem", "name": "Insert"}, {"id": 2, "kind": "tab", "name": "Insert"},
                {"id": 3, "kind": "button", "name": "Insert Function"}]
    assert skills.match_control({"target": {"name": "Insert", "kind": "tab"}}, controls)["id"] == 2
    assert skills.match_control({"target": {"name": "Save and print", "kind": "button"}}, controls) is None
    assert skills.match_control({"target": {"name": "", "kind": "button"}}, controls) is None


def test_compile_merges_click_then_type_and_files_skill():
    steps = [_step("Insert", "tab"), _step("Table/Range", "edit"), _step("Table/Range", "edit", "type", "A1:F500"), _step("OK")]
    sk = asyncio.run(skills._compile("abc123", steps, "", "taught"))
    # _compile keeps what it's given; record_finish does the merging, so check that path separately below.
    assert sk["expert"] == "data" and sk["app"] == "excel.exe"
    assert sk["title"].startswith("Excel:")
    assert skills.get("abc123")["steps"][0]["say"] == "Go to the “Insert” tab"


def test_record_finish_tidies(monkeypatch):
    skills.record_start()
    rec = skills.recording()
    rec.steps = [_step("Insert", "tab"), _step("Insert", "tab"), _step("Table/Range", "edit"),
                 _step("Table/Range", "edit", "type", "A1:F500"), _step("OK")]
    monkeypatch.setattr(skills, "_flush_typed", lambda r: None)
    sk = asyncio.run(skills.record_finish("Monthly pivot"))
    assert [s["action"] for s in sk["steps"]] == ["click", "type", "click"]
    assert sk["steps"][1]["value"] == "A1:F500"
    assert sk["title"] == "Monthly pivot"
    assert skills.recording() is None


def test_record_finish_without_clicks_fails():
    skills.record_start()
    with pytest.raises(ValueError):
        asyncio.run(skills.record_finish(""))


def test_replay_scripts_parse():
    sk = asyncio.run(skills._compile("s1", [_step("New invoice"), _step("Customer", "edit", "type", "Acme")], "Record an invoice", "taught"))
    controls = [{"id": 5, "kind": "button", "name": "New invoice", "rect": [10, 10, 100, 30]},
                {"id": 6, "kind": "edit", "name": "Customer", "rect": [10, 60, 200, 24]}]
    p = script.ScriptParser(1280, 800, controls)
    text = skills.step_script(sk, 0, controls[0], True) + skills.step_script(sk, 1, controls[1], False) + skills.done_script(sk)
    cmds = list(p.feed(text)) + list(p.close())
    assert [c.cmd for c in cmds] == ["plan", "say", "step", "say", "target", "step", "say", "target", "say", "done"]
    assert cmds[4].args["control"] == 5 and cmds[7].args["control"] == 6
    assert not p.dropped


def test_find_by_spoken_name():
    asyncio.run(skills._compile("s2", [_step("New invoice"), _step("Save")], "Record a sales invoice", "taught"))
    asyncio.run(skills._compile("s3", [_step("Insert"), _step("PivotTable")], "Build a monthly pivot", "taught"))
    assert skills.find("invoice")["id"] == "s2"
    assert skills.find("pivot")["id"] == "s3"
    assert skills.find("holiday photos") is None


@pytest.mark.parametrize("text,teach,req", [
    ("watch me do this", True, None),
    ("let me show you how I file the return", True, None),
    ("run my invoice skill", False, ("invoice", False)),
    ("Do my invoice skill for me", False, ("invoice", True)),
    ("how do I make a pivot table", False, None),
    ("teach me excel", False, None),
])
def test_voice_commands(text, teach, req):
    assert intent.wants_teach(text) is teach
    assert intent.skill_request(text) == req


def test_walkthrough_becomes_skill():
    trail = {"task": "how do I insert a pivot table", "steps": [_step("Insert", "tab"), _step("Insert", "tab"), _step("PivotTable", "splitbutton")]}
    sk = asyncio.run(skills.from_walkthrough(trail))
    assert len(sk["steps"]) == 2 and sk["source"] == "guided"
    assert sk["title"] == "Insert a pivot table"
    with pytest.raises(ValueError):
        asyncio.run(skills.from_walkthrough({"task": "x", "steps": [_step("Insert")]}))


def test_runs_and_time_saved():
    asyncio.run(skills._compile("s4", [_step("A"), _step("B"), _step("C")], "Three clicks", "taught"))
    s = skills.record_run("s4", auto=True, completed=True, seconds=3)
    assert s["runs"] == 1 and s["saved_s"] > 30
    s = skills.record_run("s4", auto=False, completed=True, seconds=60)
    assert s["runs"] == 2
    summary = skills.saved_summary()
    assert summary["month_s"] >= 60 and set(summary["by_kind"]) == {"skill_auto", "skill_guided"}


def test_edit_and_delete():
    asyncio.run(skills._compile("s5", [_step("A"), _step("B")], "Two clicks", "taught"))
    s = skills.update("s5", title="Renamed", expert="office")
    assert s["title"] == "Renamed" and s["expert"] == "office"
    assert skills.delete("s5") and skills.get("s5") is None
    assert skills.get("../settings") is None  # ids are sanitised


@pytest.mark.parametrize("text", ["Okay, thanks", "okay thanks Oculiz", "stop", "Thank you so much!", "That's all, bye",
                                  "got it, thanks", "no that's it", "Never mind", "perfect", "cool thanks buddy"])
def test_conversation_sign_offs(text):
    assert intent.is_done(text)


@pytest.mark.parametrize("text", ["thanks, now open Excel", "okay so how do I make a chart", "stop the music in spotify",
                                  "great, what about pivot tables?", "", "okay thanks but one more thing about the invoice"])
def test_not_sign_offs(text):
    assert not intent.is_done(text)
