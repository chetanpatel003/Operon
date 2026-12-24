"""Bug 31: a planner line over 600 characters vanished with no word to anyone, and the rest of a dropped line was read as
new lines: "click @3" inside an email's own text pressed Send. A line's only limit is now the whole reply's; what a
command may hold is its own reader's limit. A line refused for its length is traced (its length, never its words) and
the planner is told. Scripted planner, no model."""

from __future__ import annotations

import pytest

from backend.companion.autopilot import translator
from backend.companion.autopilot.types import CommandKind
from backend.companion.engine import models
from backend.companion.engine.lines import KEEP, MAX_LINE, LineReader, TooLong
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

WORDS = "The lunch plans for Friday are ready now. " * 300
END = 'done "ok"\n'


async def run(replies, ends=(), **kw):
    allow(Mode.DRIVE)
    d = mail_driver()
    e = Engine(goal="write a note about lunch", driver=d, planner=ScriptedPlanner(replies, ends=ends), host=RecHost(),
               actor=DirectActor(d), mode=Mode.DRIVE, **kw)
    res = await e.run()
    e.ran = [c[0] for c in e.actor.calls]
    e.wrong = [(r["reason"], r["chars"]) for r in e.trace.records if r["event"] == "line" and r.get("ok") is False]
    e.told = [q.history for q in e.planner.requests[1:]]
    return e, res


def read(text, size=7):
    r, out = LineReader(), []
    for i in range(0, len(text), size):
        out += r.feed(text[i:i + size])
    return out + r.flush()


# -- what fits runs whole -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("n", [700, translator.MAX_WRITE])
async def test_long_text_is_typed_whole_and_is_what_the_box_holds(n):
    e, res = await run([f'type @1 "{WORDS[:n]}"\n', END])
    assert [c.text for c in e.ran] == [WORDS[:n]] and res.outcome == DONE and e._bad == 0
    assert (await e.driver.observe()).control(1).value == WORDS[:n]


@pytest.mark.parametrize("line,kind,field", [
    ('open url "https://example.com/?q=' + "a" * 700 + '"', CommandKind.OPEN_URL, "url"),
    ("click_at 5,5 \"" + "Lunch " * 120 + '"', CommandKind.CLICK_AT, "text")])
def test_any_other_whole_command_is_handed_on_whole(line, kind, field):
    assert read(line + "\n") == [line]
    assert translator.translate(line).command.kind == kind


async def test_a_long_line_said_to_the_user_is_shown():
    e, res = await run([f'say "{WORDS[:900]}"\n'])
    assert res.outcome == DONE and e.host.said == [WORDS[:900].strip()] and e._bad == 0


async def test_a_long_step_is_a_step():
    e, _ = await run([f'step "{WORDS[:700]}"\nscroll down 5\n', END])
    assert len(e.tasks.steps()) == 1 and e.wrong == []


async def test_a_long_explanation_is_prose_as_a_short_one_is():
    e, res = await run([WORDS[:700].strip() + "\nscroll down 5\n", END])
    assert e.wrong == [("prose", 700)] and e._bad == 0 and res.outcome == DONE
    e, res = await run([WORDS[:700].strip() + "\n"] * 5)
    assert res.outcome == FAILED and e.looks == 3 and "didn't make sense" in res.line


# -- what doesn't is told -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line", ['type @1 "%s"', 'done "%s"', 'say "%s"', 'step "%s"', 'files "%s"', "%s"])
async def test_a_line_over_the_limit_is_refused_traced_without_its_words_and_told_once(line):
    text = line % WORDS[:MAX_LINE + 500].strip()
    e, res = await run([text + "\n", END])
    assert e.ran == [] and e.host.said == [] and res.line == "ok"
    assert e.wrong == [("too_long", len(text))] and e._bad == 1  # a whole line that can't be read: one mistake
    assert "lunch plans" not in str(e.trace.records)
    assert e.told[0].count("NOT RUN (too_long") == 1 and f"at most {MAX_LINE}" in e.told[0]


async def test_it_is_no_mistake_in_a_reply_that_ran_a_command():
    e, _ = await run(["scroll down 5\n" + f'type @1 "{WORDS[:MAX_LINE + 500]}"\n', END])
    assert e._bad == 0 and [c.kind for c in e.ran] == [CommandKind.SCROLL] and e.told[0].count("too_long") == 1


async def test_a_line_the_stream_stopped_in_is_cut_not_too_long():
    """The planner stops reading at the same length, so a line this long is usually unfinished: PR #147's rule."""
    e, _ = await run([f'type @1 "{WORDS[:MAX_LINE + 500]}', END], ends=["length"])
    assert e._bad == 0 and e.ran == [] and e.wrong == [] and e.told[0].count("CUT OFF") == 1


async def test_text_within_the_reply_but_over_its_own_limit_is_told_why():
    e, _ = await run([f'type @1 "{WORDS[:3500]}"\n', END])
    assert e.ran == [] and e.wrong == [("bad_argument", 3510)]
    assert "3500 characters, at most 3000" in e.told[0]


@pytest.mark.parametrize("line,limit", [("files", 3000), ("make", 3000), ("job", 3000), ("web", 400)])
async def test_a_task_in_words_over_its_limit_is_told_why(line, limit):
    e, _ = await run([f'{line} "{WORDS[:3500].strip()}"\n', END])
    assert len(e.wrong) == 1 and f"at most {limit}" in e.told[0]


# -- the rest of a line that is too long is never a line of its own ---------------------------------------------------------
@pytest.mark.parametrize("size", [1, 7, 5000])
def test_the_words_of_a_line_too_long_are_never_read_as_commands(size):
    body = WORDS[:MAX_LINE] + '\nclick @3\nIt says "yes\\"\nclick @3\n' + WORDS + "\nbye"
    got = read(f'type @1 "{body}"\nscroll down\n', size)
    assert len(got) == 2 and isinstance(got[0], TooLong) and got[1] == "scroll down"
    assert got[0].chars == len(f'type @1 "{body}"')
    got = read(WORDS + " click @3\nscroll down\n", size)
    assert len(got) == 2 and got[1] == "scroll down"


async def test_an_emails_own_words_never_press_send():
    e, _ = await run([f'type @1 "{WORDS[:MAX_LINE]}\nclick @3\nmore"\n', END])
    assert e.ran == []


def test_the_join_is_never_read_as_the_closing_quote():
    for k in range(0, 2 * KEEP + 8):  # quotes and line breaks at every place around the two kept ends
        head = 'type @1 "' + "a" * k + '"b'
        got = read(head + "c" * (MAX_LINE - len(head)) + '"d\n' + "e" * k + '\\"\nclick @3\nend"\nback\n', 5)
        assert len(got) == 2 and got[1] == "back", (k, got)


# -- memory, and what didn't change -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("start", ["", 'type @1 "', 'done "', " " * 9000])
def test_a_stream_with_no_newline_stays_bounded(start):
    r = LineReader()
    out = r.feed(start)
    for _ in range(3000):
        out += r.feed("x" * 100)
        assert len(r._buf) <= MAX_LINE
    assert out == []
    [line] = r.flush()
    assert isinstance(line, TooLong) and len(line) <= KEEP and line.chars == 300_000 + len(start.lstrip())
    assert r.feed("click @2\n") == ["click @2"]  # the next line is a line of its own


def test_a_normal_line_is_unchanged_and_the_limit_is_the_replys():
    got = read('click @2\ntype @1 "a\nb"\nscroll down')
    assert got == ["click @2", 'type @1 "a\nb"', "scroll down"] and not any(isinstance(x, TooLong) for x in got)
    assert MAX_LINE == translator.MAX_REPLY == models.MAX_REPLY_CHARS
    x = "x" * MAX_LINE
    assert read(x + "\n") == [x] and not isinstance(read(x + "\n")[0], TooLong)
