"""Phase 7.2 (f): settings recipes. "Turn on dark mode", "set the volume
to 30", "change my wallpaper to …" route to Files; the model writes
`oculiz setting NAME VALUE`; the recipe reads the value first (undo) and
runs through act() and the gate. Every test uses a FakeRunner
(tests/conftest.py): nothing here changes this computer's settings."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.companion import act, files_loop, intent, router, scope, session
from backend.companion.platform import recipes
from files_harness import Cards, Turn, approve, make_tree, quiet, reset, run_files, script_model

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def fake():
    r = recipes.FakeRunner()
    recipes.install(r)
    return r


def B(*lines):
    return "```bash\n" + "\n".join(lines) + "\n```"


def settings_turn(text: str) -> Turn:
    return Turn(text, "", scope=tuple((r.action, r.on) for r in scope.settings_rules(text)))


@pytest.mark.parametrize("text,names", [
    ("turn on dark mode", ["dark_mode"]),
    ("dark mode on", ["dark_mode"]),
    ("switch to light mode", ["dark_mode"]),
    ("set the volume to 30", ["volume"]),
    ("turn the volume down to 20%", ["volume"]),
    ("change my wallpaper to ~/Pictures/beach.jpg", ["wallpaper"]),
    ("set my desktop background to beach.jpg", ["wallpaper"]),
    ("walk me through switching to dark mode", []),
    ("how do I turn up the volume", []),
    ("what is dark mode", []),
])
def test_settings_requests_are_named(text, names):
    assert intent.settings_named(text) == names
    assert intent.files_request(text) == bool(names) or not names


def test_settings_route_to_files_and_walkthroughs_stay_with_guide():
    assert router.route(router.Request(text="turn on dark mode")).profile == "files"
    assert router.route(router.Request(text="set the volume to 30")).profile == "files"
    assert router.route(router.Request(text="walk me through switching to dark mode")).profile == "guide"


def test_the_scope_names_only_the_settings_the_words_name():
    rules = scope.settings_rules("turn on dark mode")
    assert [(r.action, r.on) for r in rules] == [("setting", "dark_mode")]
    s = session.tasks.Scope(rules)
    assert scope.covers(s, "setting", "dark_mode") and not scope.covers(s, "setting", "volume")


def test_dark_mode_on_reads_first_writes_and_undo_restores(fake, monkeypatch, said):
    calls = script_model(monkeypatch, [B("oculiz setting dark_mode on")])
    t = settings_turn("turn on dark mode")
    run_files(t)
    assert len(calls) == 1 and "FOLDER: none" in calls[0]["user"] and "LISTING" not in calls[0]["user"]
    assert fake.log == [("read", "dark_mode", ""), ("write", "dark_mode", "on")]
    assert said[-1] == "Dark mode is on."
    step = t.steps("setting")[0]
    assert step["result"] == "ok" and step["tier"] == "reversible" and step["gate"]["row"] == "in_scope"
    assert step["args"] == {} and step["setting"] == "dark_mode"
    u = session.STATE.tasks.pop_undo()
    assert (u.kind, u.args) == ("setting", {"name": "dark_mode", "value": "off"})
    res = asyncio.run(act.act(t, None, act.Action("setting", dict(u.args), user_asked=True, undoing=True),
                              profile="shortcut:undo"))
    assert res.ok and fake.values["dark_mode"] == "off"
    t.done()


def test_a_setting_the_user_didnt_name_asks(fake, monkeypatch, said):
    script_model(monkeypatch, [B("oculiz setting dark_mode on", "oculiz setting volume 100")])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = settings_turn("turn on dark mode")
    run_files(t)
    assert len(cards.shown) == 1 and "Set the volume to 100%" in t.of("confirm")[0]["summary"]
    assert fake.values == {**fake.values, "dark_mode": "on", "volume": "50"}
    assert said[-1] == "Dark mode is on. Okay, I left the volume as it is."
    t.done()


def test_volume_30_and_a_bad_value(fake, monkeypatch, said):
    script_model(monkeypatch, [B("oculiz setting volume 30%")])
    run_files(settings_turn("set the volume to 30"))
    assert fake.values["volume"] == "30" and said[-1] == "Volume set to 30%."
    reset()
    script_model(monkeypatch, [B("oculiz setting volume 150")])
    run_files(settings_turn("set the volume to 150"))
    assert fake.values["volume"] == "30" and said[-1] == "The volume is a number from 0 to 100."


def test_already_set_changes_nothing(fake, monkeypatch, said):
    script_model(monkeypatch, [B("oculiz setting dark_mode off")])
    run_files(settings_turn("turn off dark mode"))
    assert ("write", "dark_mode", "off") not in fake.log and said[-1] == "Dark mode is already off."


def test_do_not_disturb_is_dropped(fake, monkeypatch, said):
    script_model(monkeypatch, [B("oculiz setting do_not_disturb on")])
    run_files(settings_turn("turn the volume down"))
    assert said[-1] == recipes.DROPPED["do_not_disturb"] and not [x for x in fake.log if x[0] == "write"]


def test_wallpaper_in_an_allowed_folder_and_the_current_space_note(tmp_path, monkeypatch, said):
    fake = recipes.FakeRunner(spaces=2)
    recipes.install(fake)
    pics = make_tree(tmp_path / "Pictures", {"beach.jpg": "x", "notes.txt": "n"})
    approve(pics)
    script_model(monkeypatch, [B(f"oculiz setting wallpaper {pics.as_posix()}/beach.jpg")])  # a bash script: "/" paths
    run_files(settings_turn("change my wallpaper"))
    assert fake.values["wallpaper"] == str(pics / "beach.jpg")
    assert said[-1] == "Wallpaper changed on the current Space only."
    reset()
    script_model(monkeypatch, [B(f"oculiz setting wallpaper {pics}/notes.txt")])
    run_files(settings_turn("change my wallpaper"))
    assert said[-1] == "That isn't a picture." and fake.values["wallpaper"] == str(pics / "beach.jpg")


def test_a_wallpaper_outside_the_allowed_folders_asks_with_the_folder_card(fake, tmp_path, monkeypatch, said):
    pics = make_tree(tmp_path / "Elsewhere", {"x.png": "x"})
    script_model(monkeypatch, [B(f"oculiz setting wallpaper {pics.as_posix()}/x.png")])  # bash: / paths
    cards = Cards(monkeypatch, by_kind={"folder": "deny"})
    run_files(settings_turn("change my wallpaper"))
    assert [k for k, _ in cards.shown] == ["folder"] and ("write", "wallpaper", str(pics / "x.png")) not in fake.log


def test_only_setting_lines_in_a_settings_request(fake, monkeypatch, said):
    calls = script_model(monkeypatch, [B("rm -rf ~/Documents"), B("oculiz setting dark_mode on")])
    run_files(settings_turn("turn on dark mode"))
    assert "NOT RUN" in calls[1]["user"] and fake.values["dark_mode"] == "on"


def test_a_failing_recipe_is_said_and_traced_by_code(monkeypatch, said):
    recipes.install(recipes.FakeRunner(fail="dark_mode"))
    script_model(monkeypatch, [B("oculiz setting dark_mode on")])
    t = settings_turn("turn on dark mode")
    run_files(t)
    assert said[-1] == "That didn't work." and t.steps("setting")[0]["result"] == "failed:failed"
    assert "on" not in json.dumps(t.steps("setting")[0]["args"])


def test_the_fake_brain_and_the_smoke_check_never_touch_real_settings(monkeypatch):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    assert isinstance(recipes.default_runner(), recipes.FakeRunner)


def test_the_fake_brain_answers_a_settings_request():
    from backend.companion import brain, files_translate

    async def answer(msg):
        return "".join([c async for c in brain._fake_stream([{"role": "user", "content": msg}])])

    msg = files_loop.build_user("set the volume to 30", "", [], 1, 8000, 2)
    sc = files_translate.translate(asyncio.run(answer(msg)), home="/")
    assert [(o.kind, o.args) for o in sc.ops] == [("setting", {"name": "volume", "value": "30"})]


def test_recipe_values():
    assert recipes.normalise("dark_mode", "dark") == "on" and recipes.normalise("dark_mode", "false") == "off"
    assert recipes.normalise("volume", "29.6") == "30"
    assert recipes.recipe_name("Desktop Background") == "wallpaper" and recipes.recipe_name("dnd") == "do_not_disturb"
    with pytest.raises(recipes.RecipeError):
        recipes.normalise("dark_mode", "maybe")


def test_a_session_turn_runs_the_recipe_and_undo_that_restores_it(fake, tmp_path, monkeypatch):
    from companion_replay import Replay

    replay = Replay(monkeypatch, tmp_path / "data")
    r = replay.run(None, "turn on dark mode", [B("oculiz setting dark_mode on")])
    assert r.trace["profile"] == "files" and r.trace["router"]["rule"] == "words:files"
    assert fake.values["dark_mode"] == "on" and all(c["image"] is None for c in r.calls)
    assert [(x.action, x.on) for x in session.STATE.tasks.active.scope.rules] == [("setting", "dark_mode")]
    u = replay.run(None, "undo that", [""])
    assert u.trace["path"] == "shortcut:undo" and fake.values["dark_mode"] == "off"
    assert "Undone: dark mode." in json.dumps(u.events)
