"""The user's direction, 18 Dec 2026: real work (a document, a sheet with pivots, a deck, code) is done by the
strongest AI there is, the user's own or Oculiz AI's; file chores stay on the quick one. And a request that names a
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

    async def run(self, what, work=False):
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


async def test_work_uses_the_users_strongest_own_ai_on_auto_and_keeps_a_chosen_one(monkeypatch):
    async def connected():
        return {"oculiz_ai", "gemini", "claude"}

    async def model_for(tool):
        return {"gemini": "gemini-x", "claude": "claude-x"}.get(tool, "m")

    async def resolve_(choice):
        return ("chosen", choice)

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    monkeypatch.setattr(brain, "_model_for", model_for)
    monkeypatch.setattr(brain, "resolve", resolve_)
    first = next(t for t in brain.BEST_ORDER if t in ("gemini", "claude"))
    assert (await brain.for_work("auto"))[0] == first
    assert await brain.for_work("gemini") == ("chosen", "gemini")  # the user's own choice wins

    async def only_oculiz():
        return {"oculiz_ai"}

    monkeypatch.setattr(brain.registry, "connected_tools", only_oculiz)
    assert await brain.for_work("auto") == ("chosen", "auto")  # Oculiz AI; loop.decide asks it for work_picks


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
    monkeypatch.setattr(brain, "for_work", resolve_)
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
