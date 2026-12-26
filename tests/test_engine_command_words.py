"""Bug 32: the pattern that cuts commands off the end of an answer was a second, hand-written list of the command words.
It had drifted: open_url, open_app, `routine save` and `office` statements stayed in the answer the user read, and an
answer's own lines ("make 2 copies") were cut. Now the words and what may follow them come from the tables that read
the commands: the translator's grammar and lines.ENGINE_FORMS."""

from __future__ import annotations

import re

import pytest

from backend.companion.autopilot import translator
from backend.companion.autopilot.translator import FIRST_WORDS, starts_command
from backend.companion.engine import lines
from backend.companion.engine.lines import ENGINE_FORMS, ENGINE_WORDS, LineReader, answer, is_command

# One whole command for every word of the language, as the planner's instructions write it.
COMMANDS = {
    "click": 'click @3 "Save"', "click_at": 'click_at 120,340 "Q3 report" double', "drag": 'drag 1,2 30,40 "slider"',
    "hover": 'hover 5,6 "Help"', "type": 'type @1 "hello"', "select": 'select @2 "Large"', "key": 'key "ctrl+v"',
    "open": 'open url "https://example.com"', "open_url": 'open_url "https://example.com"', "open_app": 'open_app "Mail"',
    "scroll": "scroll down 5 at 10,20", "point": 'point @4 "Here"', "highlight": "highlight @4", "circle": "circle 5,6 20",
    "arrow": "arrow 1,2 30,40", "clear": "clear", "wait_for": 'wait_for "Sent"', "back": "back", "say": 'say "Done."',
    "ask": 'ask "Which?" ["A", "B"]', "done": 'done "Done."',
    "step": 'step "Save it"', "routine": 'routine save "Morning"', "files": 'files "tidy my Downloads"',
    "make": 'make "a letter as a PDF"', "job": 'job "compare five phones"', "web": 'web "trains to Pune"',
    "pc": 'pc "volume 40"', "office": 'office Range("A1").Value = 1', "screen": "screen", "play": 'play "Yesterday" on spotify',
    "yours": 'yours "Sign in"', "switch_ai": 'switch_ai "Claude"',
}


def shown(*rows):
    """What the user reads of `done "All set."` with these lines written after it."""
    r = LineReader()
    [line] = r.feed("\n".join(('done "All set."',) + rows)) + r.flush()
    return answer(line)


# -- one table --------------------------------------------------------------------------------------------------------------
def test_every_command_word_has_a_command_here():
    """The guard: a word added to the translator or the engine fails here until its command is cut off an answer too."""
    assert set(COMMANDS) == FIRST_WORDS | ENGINE_WORDS and set(ENGINE_FORMS) == ENGINE_WORDS


@pytest.mark.parametrize("word", sorted(COMMANDS))
def test_a_command_after_the_answer_is_never_shown(word):
    assert shown(COMMANDS[word]) == "All set."
    assert shown(COMMANDS[word], "click @2") == "All set."


def test_a_word_the_translator_learns_is_known_to_the_cutter(monkeypatch):
    assert not is_command('zoom @3')
    monkeypatch.setitem(translator._VERBS, "zoom", translator.CommandKind.CLICK)
    assert is_command("zoom @3")


def test_there_is_no_second_list():
    src = open(lines.__file__, encoding="utf-8").read()
    named = [w for w in FIRST_WORDS - {"open", "back", "done", "say", "type", "clear", "point"} if re.search(rf"\b{w}\|", src)]
    assert named == []


@pytest.mark.parametrize("row", [
    'open app "Mail"', 'key Enter', "key cmd+s", 'type "hello"', "ask", 'say "bye', 'click @', 'Click @3 "Save"', "done",
    'click @3 "Save" double', 'key "Enter" — sends it', 'open url "example.com/form"', 'wait_for', 'office x = 1',
    "office each s in Slides: s.X = 1", "office ActiveSlide.Y = 2", 'routine run "Morning"', 'step "One', "scroll down"])
def test_the_other_ways_a_command_is_written(row):
    assert is_command(row) and shown(row) == "All set."


@pytest.mark.parametrize("row", [
    'say "A 24" TV"', 'type "24""', 'type @1 "He said "hi""', 'hover 5,6 "Dell 24" Monitor"', 'open_app "a "b""',
    'click @3 "Dell 24" Monitor"', 'step "Find a 24" TV"', 'yours "Pick "Home""', 'routine save "My "best" one"',
    'office Range("A1").Value = "24""', 'step\t"One"', 'wait_for "24""', 'drag 1,2 3,4 "24""'])
def test_a_command_with_a_quote_mark_in_its_words_is_one(row):
    assert is_command(row) and shown(row) == "All set."


# -- where a text to type ends (bug 74) reads the same table ----------------------------------------------------------------
@pytest.mark.parametrize("word", sorted(set(COMMANDS) - {"done"}))
def test_every_command_after_a_text_whose_end_isnt_sure_is_a_command(word):
    r = LineReader()
    got = r.feed(f'type @2 "5211"\n{COMMANDS[word]}\nscroll down\n') + r.flush()
    assert got == ['type @2 "5211"', COMMANDS[word], "scroll down"]


@pytest.mark.parametrize("row", ['routine save "A 24" TV"', 'office Range("A1").Value = "24""', 'open_app "24""',
                                 'say "A 24" TV"', 'yours "Pick the 24""', 'hover 5,6 "24""'])
def test_a_command_ending_in_a_mark_alone_isnt_typed(row):
    r = LineReader()
    assert r.feed(f'type @2 "5211"\n{row}\n') + r.flush() == ['type @2 "5211"', row]


@pytest.mark.parametrize("row", ['select 3 files, each 24"', 'make 2 copies of the 24"', 'step 2: measure 32"', 'back up the 24"'])
def test_a_texts_own_line_that_starts_with_a_command_word_is_typed_not_run(row):
    r = LineReader()
    got = r.feed(f'type @2 "Sizes:\n24"\n{row}"\nkey "Tab"\n') + r.flush()
    assert len(got) == 2 and got[1] == 'key "Tab"'
    assert translator.translate(got[0]).command.text == f'Sizes:\n24"\n{row}'


# -- the answer's own words ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("row", [
    'Open "Settings"', 'Click "Save"', 'Make "Copy of Q3" the default', 'Type "hello" in the box', "Select 3 files",
    "Play it once", "Back up your files", "open the Settings app", 'open "Settings"', "make 2 copies", "select 3 files",
    'scroll down to "Privacy"', 'step 2: press "OK"', "back up your files", "play 3 songs", "type 2 words",
    'type "hello" in the box', "key 3 on the list", "ask 2 people", "point 1 is done", "files 1 to 3 are done",
    "office hours are 9 to 5", "office supplies.", "screen 2 is off", "clear the list", "routine 1: stretch", "job 2 failed",
    "web 2.0 pages", "pc 1 is slow", "1. click @3", "• click", "clicking @3", ""])
def test_an_answers_own_line_stays(row):
    assert not is_command(row)
    want = "\n".join(x for x in ("All set.", row.strip()) if x)
    assert re.sub(r'["]', "", shown(row)) == re.sub(r'["]', "", want)


def test_only_the_line_after_a_closed_quote_is_looked_at():
    r = LineReader()
    [line] = r.feed('done "To do it:\nclick @3\nthen wait."\nback\n') + r.flush()
    assert answer(line) == "To do it:\nclick @3\nthen wait."


def test_the_translator_itself_reads_as_before():
    assert starts_command('open url "https://a.com"') and not starts_command("open url handling is off")
    for bad, why in (("open", "missing_argument"), ('open "Mail"', "unknown_command"), ("fly @3", "unknown_command")):
        assert translator.translate(bad).reason == why
