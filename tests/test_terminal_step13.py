"""Step 13 (offline): a whole folder as a target (F94), one line for a cancelled card (F93), and setting values
checked in code (F95).

F94: a model-written delete or move of a folder weighs every file inside it (the plan card over 3, the 50-change
cap); a protected folder (home, a known folder, an approved folder, or a parent of one) always asks on a card
written by code, even after "delete it", and over 50 files is refused with a code line. Both dialects.
F93: a card the user cancels says "Cancelled. Nothing changed." once, and no card comes after it.
F95: dark mode is on, off or toggle; the volume 0 to 100; anything else ends the turn with a code line."""

from __future__ import annotations

import pytest

from backend.companion.platform import apps, recipes
from files_harness import Cards, approve, make_tree, quiet, reset, script_model
from test_terminal_t11 import go, turn_for

from terminal_guard import never_run  # noqa: F401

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
def home(tmp_path):
    h = tmp_path / "home"
    make_tree(h, {**{f"Documents/d{i}.txt": "d" for i in range(6)}, **{f"Downloads/Old/o{i}.txt": "o" for i in range(4)},
                  **{f"Downloads/Big/b{i}.txt": "b" for i in range(60)}, "Downloads/one.txt": "1",
                  **{f"Desktop/x{i}.txt": "x" for i in range(60)}})
    for d in ("Documents", "Downloads", "Desktop"):
        approve(h / d)
    return h


def _card_summaries(t):
    return [c.get("summary", "") for c in t.of("confirm") if c.get("kind") != "folder"]


# -- F94 ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dialect, line", [("bash", "rm -r ~/Documents"), ("bash", "rmdir ~/Documents"),
                                           ("powershell", "Remove-Item ~/Documents -Recurse")])
def test_delete_it_and_a_whole_known_folder_always_asks_on_a_code_card(home, monkeypatch, said, never_run, dialect,
                                                                         line):
    script_model(monkeypatch, [f"```{dialect}\n{line}\n```\ndone"])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = turn_for("delete it", home)
    t.files_dialect = dialect
    t.files_earlier = [str(home / "Documents")]  # "it" is the Documents folder
    go(t)
    assert (home / "Documents").is_dir() and len(list((home / "Documents").iterdir())) == 6
    if line.startswith("rmdir"):  # rmdir of a folder with files in it isn't run at all
        return
    assert _card_summaries(t) == ["Move the whole Documents folder (6 files) to Oculiz's trash?"]
    assert len(cards.shown) == 1


def test_confirm_on_the_folder_card_does_it(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm -r ~/Documents\n```\ndone"])
    Cards(monkeypatch, answers=["confirm"])
    t = turn_for("delete it", home)
    t.files_earlier = [str(home / "Documents")]
    go(t)
    assert not (home / "Documents").exists()


def test_moving_a_known_folder_asks_too(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nmv ~/Documents ~/Downloads/\n```\ndone"])
    Cards(monkeypatch, answers=["cancel"])
    t = turn_for("move it to downloads", home)
    t.files_earlier = [str(home / "Documents")]
    go(t)
    assert _card_summaries(t)[0].startswith("Move the whole Documents folder (6 files) to") and (home / "Documents").is_dir()


def test_a_folder_of_4_files_shows_the_plan_card(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm -r ~/Downloads/Old\n```\ndone"])
    Cards(monkeypatch, answers=["cancel"])
    t = turn_for("delete the Old folder in downloads", home)
    go(t)
    plan = [c for c in t.of("confirm") if c.get("kind") == "plan"]
    assert plan and "Old folder (4 files) → Trash" in " ".join(plan[0].get("lines") or [])
    assert (home / "Downloads" / "Old").is_dir()


@pytest.mark.parametrize("line, protected", [("rm -r ~/Desktop", True), ("rm -r ~/Downloads/Big", False)])
def test_60_files_are_refused_with_a_code_line(home, monkeypatch, said, never_run, line, protected):
    script_model(monkeypatch, [f"```bash\n{line}\n```\ndone"])
    cards = Cards(monkeypatch, answers=["confirm"] * 3)
    go(turn_for("delete it", home))
    assert cards.shown == []
    assert (home / "Desktop").is_dir() and (home / "Downloads" / "Big").is_dir()
    text = " ".join(said)
    assert ("the whole Desktop folder, with more than 50 files" in text) if protected else ("more than the 50" in text)


def test_a_single_file_is_unchanged_no_card(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/one.txt\n```\ndone"])
    cards = Cards(monkeypatch, answers=[])
    go(turn_for("delete one.txt in downloads", home))
    assert cards.shown == [] and not (home / "Downloads" / "one.txt").exists()


def test_a_parent_of_an_approved_folder_is_protected(tmp_path):
    from backend.companion.terminal.run import RunCtx, is_protected

    h = tmp_path / "home"
    make_tree(h, {"Work/Clients/a.txt": "a", "Work/notes.txt": "n", "Other/b.txt": "b"})
    approve(h / "Work" / "Clients")
    rc = RunCtx(task_id="t", home=str(h))
    assert is_protected(str(h / "Work"), rc) and is_protected(str(h / "Work" / "Clients"), rc)
    assert is_protected(str(h), rc) and is_protected(str(h / "Documents"), rc)
    assert not is_protected(str(h / "Other"), rc) and not is_protected(str(h / "Work" / "Clients" / "a.txt"), rc)


# -- F93 ---------------------------------------------------------------------------------------------------------------
def test_a_cancelled_plan_says_one_line(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/Old/o0.txt ~/Downloads/Old/o1.txt ~/Downloads/Old/o2.txt "
                               "~/Downloads/Old/o3.txt\n```\ndone"])
    Cards(monkeypatch, answers=["cancel"])
    t = turn_for("delete the txt files in the Old folder", home)
    go(t)
    assert said == ["Cancelled. Nothing changed."] and t.of("notice") == []


def test_after_a_cancel_no_other_card_comes_and_one_line_is_said(home, monkeypatch, said, never_run):
    monkeypatch.setattr(apps, "is_running", lambda app, os_name=None: True)
    script_model(monkeypatch, ["```bash\nkillall Spotify\nkillall Slack\n```\ndone"])
    cards = Cards(monkeypatch, answers=["cancel", "confirm"])
    t = turn_for("quit spotify and slack", home)
    go(t)
    assert len(cards.shown) == 1 and never_run == []
    assert said == ["Cancelled. Nothing changed."] and t.of("notice") == []


# -- F95 ---------------------------------------------------------------------------------------------------------------
class _Runner(recipes.Runner):
    def __init__(self, dark="off"):
        self.dark, self.wrote = dark, []

    def read(self, name):
        return self.dark if name == "dark_mode" else "30"

    def write(self, name, value):
        self.wrote.append((name, value))


@pytest.mark.parametrize("value, line", [("150", "The volume is a number from 0 to 100. Nothing changed."),
                                         ("loud", "The volume is a number from 0 to 100, or up or down. Nothing changed.")])
def test_an_out_of_range_volume_is_refused_in_code(home, monkeypatch, said, never_run, value, line):
    r = _Runner()
    monkeypatch.setattr(recipes, "runner", lambda *a, **k: r)
    calls = script_model(monkeypatch, [f"```bash\noculiz setting volume {value}\n```\ndone", "never asked"])
    go(turn_for(f"set the volume to {value}", home))
    assert r.wrote == [] and said == [line] and len(calls) == 1  # no rewrite: the code line ends the turn


@pytest.mark.parametrize("now, want", [("off", "on"), ("on", "off")])
def test_dark_mode_toggle_flips_what_it_is_now(home, monkeypatch, said, never_run, now, want):
    r = _Runner(dark=now)
    monkeypatch.setattr(recipes, "runner", lambda *a, **k: r)
    script_model(monkeypatch, ["```bash\noculiz setting dark_mode toggle\n```\ndone"])
    Cards(monkeypatch, answers=["confirm"] * 2)
    t = turn_for("toggle dark mode", home)
    go(t)
    assert r.wrote == [("dark_mode", want)]
    assert all(want in c.get("summary", "") for c in t.of("confirm"))  # the card names what really happens


def test_an_unknown_dark_mode_value_is_refused(home, monkeypatch, said, never_run):
    r = _Runner()
    monkeypatch.setattr(recipes, "runner", lambda *a, **k: r)
    script_model(monkeypatch, ["```bash\noculiz setting dark_mode maybe\n```\ndone"])
    go(turn_for("dark mode maybe", home))
    assert r.wrote == [] and said == ["Dark mode is on, off or toggle. Nothing changed."]


def test_a_good_value_is_written_in_its_one_spelling(home, monkeypatch, said, never_run):
    r = _Runner()
    monkeypatch.setattr(recipes, "runner", lambda *a, **k: r)
    script_model(monkeypatch, ["```bash\noculiz setting volume 40%\n```\ndone"])
    Cards(monkeypatch, answers=["confirm"])
    go(turn_for("set the volume to 40", home))
    assert r.wrote == [("volume", "40")]
