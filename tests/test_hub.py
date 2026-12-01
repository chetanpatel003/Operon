"""Hub: personal greeting, suggestions, Library, Projects, Activity, Experts."""

import datetime as dt

import pytest

from backend import hub


@pytest.fixture
def tmp_hub(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "LIB_DIR", tmp_path / "library")
    monkeypatch.setattr(hub, "LIB_FILES", tmp_path / "library" / "files")
    monkeypatch.setattr(hub, "LIB_INDEX", tmp_path / "library" / "index.json")
    monkeypatch.setattr(hub, "ACT_DIR", tmp_path / "activity")
    monkeypatch.setattr(hub, "PROJECTS", tmp_path / "projects.json")
    return tmp_path


def test_greeting_uses_nickname_and_time():
    g = hub.greeting({"nickname": "Sherlock"}, dt.datetime(2026, 11, 30, 23, 30))
    assert "Sherlock" in g
    assert hub.greeting({}, dt.datetime(2026, 11, 30, 9, 0)).count(",") <= 2  # no dangling ", " without a name
    assert "{n}" not in hub.greeting({}, dt.datetime(2026, 11, 30, 9, 0))


def test_birthday_greeting():
    assert "Happy birthday, Stark" in hub.greeting({"nickname": "Stark", "dob": "1990-11-30"}, dt.datetime(2026, 11, 30, 12, 0))


def test_four_unique_suggestions_follow_goals(tmp_hub):
    s = hub.suggestions({"goals": ["Coding"], "use_type": "work"})
    assert len(s) == 4 and len(set(s)) == 4
    assert any(x in hub._GOAL_IDEAS["coding"] for x in s)


def test_library_roundtrip(tmp_hub):
    e = hub.lib_save("notes.md", b"# hello", source="pasted")
    assert e["kind"] == "document" and hub.lib_get(e["id"])
    assert hub.lib_text(e["id"]) == "# hello"
    assert hub.library_list(q="notes")["items"][0]["id"] == e["id"]
    hub.library_delete(e["id"])
    assert hub.lib_get(e["id"]) is None


def test_project_context_includes_instructions_and_files(tmp_hub):
    f = hub.lib_save("brief.txt", b"Launch on 1 Dec", source="upload")
    p = hub.projects_create(hub.ProjectBody(name="Launch", instructions="Be concise."))
    hub.projects_update(p["id"], hub.ProjectBody(files=[f["id"]]))
    ctx = hub.project_context(p["id"])
    assert "Be concise." in ctx and "Launch on 1 Dec" in ctx


def test_activity_log(tmp_hub):
    hub.log_activity("companion", question="who is rohit sharma?", tool="oculiz_ai", model="oculiz-ai", saw_screen=False)
    items = hub.read_activity("companion")
    assert items[0]["question"] == "who is rohit sharma?" and items[0]["saw_screen"] is False
    assert hub.read_activity("app") == []


def test_expert_prompt():
    assert "Code Mentor" in hub.expert_prompt("coder")
    assert hub.expert_prompt("nope") == ""


# --- guidance: plan, and every named control gets pointed at ------------------
def test_plan_command_parses():
    from backend.companion import script

    cmds = script.ScriptParser(1000, 800).feed('plan(["Open the e-Filing portal", "Log in with your PAN", "File ITR-1"])\n')
    assert cmds[0].cmd == "plan" and cmds[0].args["steps"][2] == "File ITR-1"


def test_named_control_is_found_in_spoken_line():
    from backend.companion import session

    ctl = [{"id": 1, "name": "Terminal", "rect": [0, 0, 10, 10]}, {"id": 2, "name": "Close", "rect": [0, 0, 10, 10]},
           {"id": 3, "name": "Income Details", "rect": [0, 0, 10, 10]}]
    assert session._control_named_in("This is the Terminal tab, where commands run.", ctl)["id"] == 1
    assert session._control_named_in("Open Income Details to add your salary.", ctl)["id"] == 3
    assert session._control_named_in("Close the dialog.", ctl) is None          # generic word, not quoted
    assert session._control_named_in('Click "Close" at the top.', ctl)["id"] == 2  # quoted: meant literally
