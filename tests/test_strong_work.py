"""The user's direction: real work (a document, a sheet with pivots, a deck, code) is done by the AI they chose, on
Auto by Oculiz AI's strongest model (27 Dec 2026, in place of "the user's own first" of 18 Dec); file chores stay on the quick one. And a request that names a
new thing and then says "it" is a new task, never the one before it (live: an Excel request joined a weather task)."""

from __future__ import annotations

from types import SimpleNamespace

from backend.companion import brain, resolve
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import SYSTEM, ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


class Files:
    def __init__(self):
        self.asked = []

    async def run(self, what, work=False, screen=False):
        self.asked.append((what, work))
        return {"outcome": "answered", "said": ["Saved."], "ended": "done"}


async def test_make_hands_the_work_to_files_with_the_strongest_ai_and_files_stays_quick():
    f = Files()
    plan = ScriptedPlanner(['make "a sales sheet with a pivot of sales by region in my documents"\n',
                            'files "tidy the Quarkle folder"\n'])
    d = NoWindow()
    await Engine(goal="sales sheet with a pivot", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                 files=f).run()
    assert f.asked[0] == ("a sales sheet with a pivot of sales by region in my documents", True)
    assert 'make "the whole task"' in SYSTEM and "strongest AI" in SYSTEM


async def test_work_is_done_by_the_ai_the_user_chose_and_on_auto_by_oculiz_ai(monkeypatch):
    from backend import ai_models
    from backend.companion import files_loop

    async def connected():
        return ["oculiz_ai", "gemini", "claude"]

    async def model_for(tool):
        return {"oculiz_ai": "oculiz-ai", "gemini": "gemini-x", "claude": "claude-x"}[tool]

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    monkeypatch.setattr(brain, "_model_for", model_for)
    monkeypatch.setattr(ai_models, "server_auto", lambda: False)
    monkeypatch.setattr(ai_models, "available", lambda m: True)
    monkeypatch.setattr(ai_models, "first_available", lambda *keys: keys[0])
    turn = SimpleNamespace(mode="companion", work=True)

    async def picked(choice):
        return await files_loop._pick_model(turn, SimpleNamespace(state=SimpleNamespace(choice={"companion": choice})))

    tool, model = await picked("auto")
    assert tool == "oculiz_ai" and model != "oculiz-ai"  # its strongest, not the quick one
    assert await picked("claude") == ("claude", "claude-x")


async def test_oculiz_ai_stands_in_for_work_with_its_strongest_model(monkeypatch):
    from backend import ai_models
    from backend.companion import files_loop

    asked = []

    async def stream(tool, model, *a, **k):
        asked.append((tool, model))
        if tool == "claude":
            raise brain.ModelTimeout("slow")
        yield "done"

    async def stand_in(tool):
        return "oculiz_ai", "oculiz-ai"

    monkeypatch.setattr(brain, "stream", stream)
    monkeypatch.setattr(brain, "stand_in", stand_in)
    monkeypatch.setattr(ai_models, "server_auto", lambda: False)
    monkeypatch.setattr(ai_models, "available", lambda m: True)
    monkeypatch.setattr(ai_models, "first_available", lambda *keys: keys[0])
    for work, quick in ((True, False), (False, True)):
        turn = SimpleNamespace(tool="claude", model="claude-x", work=work, meter=None, tinfo={}, emit=lambda ev: None,
                               cancel=SimpleNamespace(is_set=lambda: False))
        assert await files_loop._ask(turn, "s", "u") == "done"
        assert asked[-1][0] == "oculiz_ai" and (asked[-1][1] == "oculiz-ai") is quick


def test_a_request_that_names_its_own_thing_before_it_is_new():
    mine = resolve.words("what's the weather in Pune right now?")
    new = "make an Excel sheet of monthly sales for 4 regions, save it in Documents and open it"
    ref = resolve.REFERENCE.search(new)
    assert resolve._antecedent_before(new[:ref.start()], mine)
    for goes_on in ("open it", "make it bigger", "and send that too", "rename it to final report"):
        r = resolve.REFERENCE.search(goes_on)
        assert not resolve._antecedent_before(goes_on[:r.start()], mine), goes_on


async def test_the_files_lane_asks_oculiz_ai_for_its_strongest_model_only_for_work(monkeypatch):
    from backend.companion import files_loop

    async def resolve_(choice):
        return ("oculiz_ai", "")

    monkeypatch.setattr(brain, "resolve", resolve_)
    host = SimpleNamespace(state=SimpleNamespace(choice={}))
    chores = SimpleNamespace(mode="companion", work=False)
    work = SimpleNamespace(mode="companion", work=True)
    assert await files_loop._pick_model(chores, host) == ("oculiz_ai", "oculiz-ai")
    assert await files_loop._pick_model(work, host) == ("oculiz_ai", "gemini-flash")


def test_a_key_line_that_names_a_button_on_the_screen_presses_it():
    from backend.companion.autopilot.types import Control
    from backend.companion.engine.loop import key_as_control

    obs = SimpleNamespace(controls=[Control(ref=28, role="button", name="Multiply by"),
                                    Control(ref=40, role="button", name="Equals"),
                                    Control(ref=5, role="button", name="Enter")])
    assert key_as_control('key "Multiply by"', obs) == "click @28"
    assert key_as_control('key "equals"', obs) == "click @40"
    assert key_as_control('key "Enter"', obs) == 'key "Enter"'  # a real key stays a key
    assert key_as_control('key "Divide by"', obs) == 'key "Divide by"'  # nothing by that name: refused as before


async def test_an_action_that_keeps_failing_on_a_control_is_not_repeated():
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.autopilot.types import ActResult, CommandKind, Lane
    from backend.companion.engine import modes
    from backend.companion.engine.modes import Mode

    class Stubborn(FakeDriver):
        async def act(self, command):
            if command.kind == CommandKind.TYPE:
                self.calls.append(("act", command))
                return ActResult(False, changed=False, reason="handed_to_guide")
            return await super().act(command)

    s = Screen("form", [FakeControl("textbox", "Delivery time")], data_text="Form", title="Form",
               where="https://httpbin.org/forms/post")
    d = Stubborn([s], lane=Lane.WEB)
    plan = ScriptedPlanner(['type @1 "19:30"\n'] * 12)
    modes.set_consent(Mode.DRIVE, True)
    try:
        await Engine(goal="set delivery time to 19:30", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                     mode=Mode.DRIVE).run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    typed = [c for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.TYPE]
    assert len(typed) == 2  # tried, tried once more, then the planner had to find another way


def test_what_the_user_forbids_is_never_in_the_tasks_scope():
    from backend.companion import scope
    from backend.companion.tasks import ScopeRule

    assert scope.forbidden("fill the pizza order, name Sam. Don't submit it.") == {"submit"}
    assert scope.forbidden("book a flight to Goa but stop before paying") == {"pay"}
    assert scope.forbidden("submit the form") == set() and scope.forbidden("order a pizza") == set()
    rules = (ScopeRule("type", ""), ScopeRule("submit", ""))
    assert [r.action for r in scope._allowed("fill it in, don't submit", rules)] == ["type"]


def test_after_opening_a_page_only_a_browser_window_counts_as_what_opened():
    from backend.companion.engine import entry

    turn = SimpleNamespace(engine_opened_kind="browser", engine_opened_app="")
    want = entry._opened_kind(turn)
    assert entry._is_what_opened({"process": "msedge.exe"}, want)
    assert entry._is_what_opened({"bundle_id": "com.apple.Safari"}, want)  # the Mac's browser too
    assert not entry._is_what_opened({"process": "ApplicationFrameHost.exe", "title": "Calculator"}, want)
    app = entry._opened_kind(SimpleNamespace(engine_opened_kind="", engine_opened_app="Spotify"))
    assert entry._is_what_opened({"process": "Spotify.exe", "hwnd": 1, "pid": 2}, app)
    assert entry._is_what_opened({"process": "notepad.exe"}, ("", ""))  # nothing said: any new window, as before


async def test_a_point_off_the_picture_is_the_ais_mistake_and_it_plans_again():
    """Live, 18 Dec (the form): click_at at y=781 on a 576-pixel picture ended the task as "a step for you"."""
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.autopilot.types import CommandKind, Lane, Screenshot
    from backend.companion.engine import modes
    from backend.companion.engine.modes import Mode

    s = Screen("form", [FakeControl("textbox", "Delivery time")], data_text="Form", title="Form",
               where="https://httpbin.org/forms/post")
    s.image = Screenshot(b64="", px=(1024, 576), origin=(0.0, 0.0), scale=1.0)
    d = FakeDriver([s], lane=Lane.WEB)
    plan = ScriptedPlanner(['click_at 104,781 "Delivery time"\n', 'type @1 "19:30"\ndone "set"\n'])
    host = RecHost()
    modes.set_consent(Mode.DRIVE, True)
    try:
        r = await Engine(goal="set delivery time to 19:30", driver=d, planner=plan, host=host, actor=DirectActor(d),
                         mode=Mode.DRIVE).run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    assert [c[1].kind for c in d.calls if c[0] == "act"] == [CommandKind.TYPE]
    assert r.outcome != "refused" and not any("one for you" in x for x in host.said)
    told = plan.requests[1]
    assert "outside the picture (1024x576 pixels)" in told.history + told.context


async def test_an_app_already_open_is_used_not_opened_again(monkeypatch):
    """Live, 18 Dec: "use Calculator ..." launched a second Calculator exactly over the first; presses went astray."""
    from backend.companion import platform
    from backend.companion.autopilot.desktop import driver as ddriver
    from backend.companion.engine import entry

    calc = {"hwnd": 918, "pid": 17, "app": "ApplicationFrameHost", "title": "Calculator", "rect": [0, 0, 900, 700]}
    shown, launched = [], []

    class P:
        def windows(self):
            return SimpleNamespace(stack=[calc], front={}, popups=[], displays=[])

        def show_window(self, w):
            shown.append(w["hwnd"])
            return True

    async def launch(*a, **k):
        launched.append(a)
        return ""

    monkeypatch.setattr(platform, "get", lambda: P())
    monkeypatch.setattr(ddriver, "launch_app", launch)
    turn = SimpleNamespace()
    assert await entry.OpenHost(turn, None).open_app("Calculator", named=True) == "ok"
    assert shown == [918] and not launched and turn.engine_opened_hwnd == 918 and turn.engine_reused
    calc["title"] = "Notepad"
    turn2 = SimpleNamespace()
    assert await entry.OpenHost(turn2, None).open_app("Calculator", named=True) == "ok"
    assert launched and not getattr(turn2, "engine_reused", False)  # not open: launched as before


def test_a_new_document_in_the_users_own_folder_needs_no_folder_card(monkeypatch, tmp_path):
    """Live, 18 Dec: "make a 5-slide PowerPoint ..." asked to work in Documents for a deck that didn't exist yet."""
    from backend.companion import act as act_mod
    from backend.companion import folders
    import pathlib

    from backend.companion.terminal import engine as te

    docs = tmp_path / "Documents"
    docs.mkdir()
    monkeypatch.setattr(folders, "known_folder", lambda n: str(docs) if n == "documents" else "")

    def make(path, op="make"):
        return act_mod.Action("term_make", {"op": op, "path": str(path)})

    assert te._new_document(make(docs / "Deck.pptx"), str(docs / "Deck.pptx"))
    (docs / "Old.pptx").write_text("x")
    assert not te._new_document(make(docs / "Old.pptx"), str(docs / "Old.pptx"))  # it exists: the card asks
    assert not te._new_document(make(docs / "a.txt", "text_append"), str(docs / "a.txt"))  # a change, not a new doc
    (docs / "work").mkdir()
    assert not te._new_document(make(docs / "work" / "D.pptx"), str(docs / "work" / "D.pptx"))  # not straight inside
    assert not te._new_document(make(tmp_path / "D.pptx"), str(tmp_path / "D.pptx"))  # not a user folder
    # Windows keeps Documents in OneDrive here; ~/Documents is the user's too
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setattr(pathlib.Path, "home", lambda: home)
    assert te._new_document(make(home / "Documents" / "E.pptx"), str(home / "Documents" / "E.pptx"))
    # the grant is that one file, for that task: nothing else in Documents
    assert folders.allow(str(docs / "Deck.pptx"), always=False, task_id="t1")
    assert folders.check(str(docs / "Deck.pptx"), "t1").ok
    assert folders.check(str(docs / "Old.pptx"), "t1").reason == "not_approved"
    assert not folders.check(str(docs / "Deck.pptx"), "t2").ok
    folders.forget_task("t1")


def test_a_new_document_the_words_asked_for_is_the_users_request(tmp_path, monkeypatch):
    """Live, 18 Dec: "make a 5-slide PowerPoint ..." asked "Make Healthy_Breakfast_Ideas.pptx in Documents?"."""
    import pathlib

    from backend.companion.terminal import engine as te

    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setattr(pathlib.Path, "home", lambda: home)
    new = str(home / "Documents" / "Deck.pptx")
    said = "make a 5-slide PowerPoint on healthy breakfast ideas and open it"
    assert te.asked_new_document("make", new, said)
    assert not te.asked_new_document("make", new, "what's in my documents")  # the words didn't ask to make one
    (home / "Documents" / "Old.pptx").write_text("x")
    assert not te.asked_new_document("make", str(home / "Documents" / "Old.pptx"), said)  # overwriting asks
    assert not te.asked_new_document("make", str(tmp_path / "Deck.pptx"), said)  # not one of the user's folders
