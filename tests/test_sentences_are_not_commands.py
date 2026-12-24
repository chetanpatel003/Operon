"""Bug 33: a sentence of the planner's that starts with a command word ("Make sure the box is ticked.") was read as a
badly written command: it was refused, and since bug 75 the real commands after it didn't run either; "Step 2 is done."
went on the task list. In the local log every command (810) starts in lower case, as the planner is told to write it, and
40 of its 44 lines of explanation are written as a sentence: a capital first, a full stop last. What isn't clearly a
sentence stays a command: after a refused one nothing runs (bug 75). Scripted planner, no model."""

from __future__ import annotations

import pytest

from backend.companion.engine import loop
from backend.companion.engine.lines import is_attempt
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from tests.test_refused_step_stops_the_rest import END, run

SENTENCES = [
    "Make sure the box is ticked.", 'Make sure "Remember me" is off.', "Click the link to go on", "Click the link to go on.",
    'Click the "Notes" row first.', "Open the inbox first, then the note.", "Open the settings page to see the rest",
    "Scroll down to see the rest.", "Back to the list we go!", "Clear the old text first:", "Select the first row next.",
    "Key points are in the second column.", "Point three is the one we need.", "Drag the slider to the left now.",
    "Files are listed on the left.", "Job done, so the note is next.", "Web results are showing.", "Play is the green button.",
    "Office is already open.", "Screen shows the inbox.", "Routine work: the note is next.", "Pc settings are not needed.",
    "Yours is the second row.", "Step 2 is done.", "Step one: find the note.", "Step by step, the note comes first.",
    "Done with the search, now the note.", "Say goes last here.", 'Highlight what he called "the note."',
]
# Not clearly a sentence: a command written badly. Nothing after it may run.
UNCLEAR = [
    "type hello there", "Type hello there", "Type hello there.", "Type the words in the box.", 'Type "hello" in the box.',
    "click @", "Click @", "click the Send button", "click the send button.", "Click Send", "Click the @3 row.", "Click 4 times.",
    "open the door", "make a letter about lunch", "make sure it is saved.", "Make a letter about lunch as a PDF",
    'Make "a letter" as a PDF.', 'Files "x" please.', "Ask which Sam it is.", "Ask the user which one they want",
    "Scroll sideways", "Scroll down.", "Key Enter.", "Open app Mail now, please.", "Open https://example.com to see it first",
    "Select all the text", "Select @1.", "Wait_for the page to load.", "Key Enter and then Tab again",
]


@pytest.mark.parametrize("line", SENTENCES)
async def test_the_commands_after_a_sentence_run(line):
    e, res = await run([f'{line}\nscroll down 2\n{line}\nscroll down 2\n', END])
    assert e.ran == ["scroll", "scroll"] and e._bad == 0 and res.outcome == DONE
    assert "NOT RUN" not in e.told[0] and not is_attempt(line)


@pytest.mark.parametrize("line", UNCLEAR)
async def test_what_may_be_a_command_still_stops_the_rest(line):
    e, res = await run([f'{line}\nkey "Enter"\n', END])
    assert e.ran == [] and res.outcome == DONE and is_attempt(line)
    assert e.told[0].count("NOT RUN (") == 1


async def test_replies_of_such_sentences_only_still_end_the_task():
    e, res = await run(["Make sure the box is ticked.\nStep 2 is done.\n"] * 5)
    assert res.outcome == FAILED and "didn't make sense" in res.line and e.looks == 3 and e.ran == []


@pytest.mark.parametrize("line", ["Step 2 is done.", "Step by step, the note comes first.", "Step one: find the note."])
async def test_a_sentence_is_no_step_of_the_task(line):
    e, _ = await run([f'step "Find the note"\n{line}\nscroll down 2\n', END])
    assert [s.text for s in e.tasks.steps()] == ["Find the note"]


@pytest.mark.parametrize("line", ['step "Find it."', 'Step "Find it."', "step Find it."])
async def test_a_step_is_still_a_step(line):
    e, _ = await run([f"{line}\nscroll down 2\n", END])
    assert len(e.tasks.steps()) == 1 and e.ran == ["scroll"]


@pytest.mark.parametrize("line, kind", [("Scroll down 2", "scroll"), ('Type @1 "Hello."', "type"), ('Key "Enter"', "key")])
async def test_a_whole_command_with_a_capital_still_runs(line, kind):
    e, _ = await run([f"{line}\n", END])
    assert e.ran == [kind]


async def test_a_sentence_never_reaches_a_reader_that_takes_loose_words(monkeypatch):
    """`play`, `pc` and `office` read words without quotes: a sentence would have been played, or run in the document."""
    read = []

    async def reader(self, line):
        read.append(line)
    monkeypatch.setattr(Engine, "_pc", reader)
    monkeypatch.setattr(Engine, "_office_line", reader)
    monkeypatch.setattr(loop, "play_line", lambda line, goal="": read.append(line))
    e, _ = await run(["Play is the green button.\nOffice is already open.\nPc settings are not needed.\nscroll down 2\n", END])
    assert read == [] and e.ran == ["scroll"]
    await run(['pc "volume 40"\noffice Range("A1").Value = 1\n', END])
    assert read == ['pc "volume 40"', 'office Range("A1").Value = 1']


@pytest.mark.parametrize("line", ["Make sure the box is ticked.", "Step 2 is done."])
async def test_in_a_dry_run_too(line):
    e, res = await run([f'{line}\nclick @3 "Send"\n', END], mode=Mode.DRY_RUN)
    assert e.ran == [] and e._bad == 0
