"""Bug 74: in a text over several lines, a line that ended in a quote mark closed the text, and the lines after it, the
user's own words, ran as commands: an email with 'He said "yes"' could press Send. Scripted planner, no model."""

import random

import pytest

from backend.companion.autopilot import translator
from backend.companion.engine.lines import LineReader
from tests.test_engine_long_lines import END, read, run

CLICK = 'click @3 "Send"'
TEXTS = {
    "a quoted word": f'Hi Sam,\nHe said "yes"\n{CLICK}\nThanks',
    "two quoted words on a line": f'"Yes" and "no"\n{CLICK}\nThanks',
    "a quote over two lines": f'She said "come\nto lunch"\n{CLICK}\nThanks',
    "inches": f'Sizes:\na screen of 24"\n{CLICK}\nThanks',
    "inches twice": f'24"\n32"\n{CLICK}\nkey "Enter"\nThanks',
    "a quote opened at a line's end": f'She said "\ncome to lunch\n"\n{CLICK}\nThanks',
    "on the first line": f'He said "yes"\n{CLICK}\nThanks',
    "inches on the first line": f'A 24"\n{CLICK}\nThanks',
}
AFTER = 'key "Tab"\nscroll down\n'


@pytest.mark.parametrize("size", [1, 7, 5000])
@pytest.mark.parametrize("head", ['type @2 "', 'type "'])
@pytest.mark.parametrize("name", TEXTS)
def test_the_whole_text_is_typed_and_only_the_real_commands_follow(name, head, size):
    got = read(f'{head}{TEXTS[name]}"\n{AFTER}', size)
    assert got[1:] == ['key "Tab"', "scroll down"]
    assert translator.translate(got[0]).command.text == TEXTS[name]


@pytest.mark.parametrize("verb", ["make", "files", "job", "web"])
@pytest.mark.parametrize("name", TEXTS)
def test_a_brief_in_words_is_whole_too(name, verb):
    got = read(f'{verb} "{TEXTS[name]}"\nscroll down\n')
    assert got == [f'{verb} "{TEXTS[name]}"', "scroll down"]


@pytest.mark.parametrize("name", TEXTS)
async def test_through_the_engine_nothing_in_the_text_is_pressed(name):
    e, _ = await run([f'type @2 "{TEXTS[name]}"\n', END])
    assert [c.kind.value for c in e.ran] == ["type"] and e.ran[0].text == TEXTS[name]


# -- a text that really ended: its commands still run ------------------------------------------------------------------------
@pytest.mark.parametrize("first", ['type @2 "5211"', 'type "A 24""', 'type @2 "a\nb 24"', 'type @2 "Sizes:\n24"\n32""',
                                   'type @2 "a\n"', 'type "He said "hi"'])
def test_the_commands_after_a_text_that_ended_run_once_the_reply_is_whole(first):
    got = read(f'{first}\nclick @3 "Send"\nkey "Enter"\nThat sends it.\n')
    assert got[1:] == ['click @3 "Send"', 'key "Enter"', "That sends it."]


def test_a_label_with_an_inch_mark_after_a_text_is_a_command_not_its_end():
    assert read('type "5211"\nclick @3 "Dell 24" Monitor"\n') == ['type "5211"', 'click @3 "Dell 24" Monitor"']


def test_a_remark_after_the_closing_quote_is_never_typed_and_the_next_commands_run():
    """Live, from the logs: the remark's line took the click after it along with it."""
    remark = 'type @1 "Orbix lamp" — but no controls readable; use click_at on the box.'
    got = read(remark + '\n\nclick_at 530,46 "Search mail"\ntype "Orbix lamp"\nkey "Enter"')
    assert got == [remark, 'click_at 530,46 "Search mail"', 'type "Orbix lamp"', 'key "Enter"']
    assert translator.translate(remark).command.text == "Orbix lamp"


@pytest.mark.parametrize("reply, lines", [
    ('type @1 "never closed\nclick_at 530,46 "Search mail"\nkey "Enter"\n', 1),  # nothing after it runs either
    ('type @1 "a\nHe said "yes"\nkey "Enter"\n', 2),
])
def test_a_text_that_isnt_closed_is_refused_never_typed_with_what_follows(reply, lines):
    got = read(reply)
    assert translator.translate(got[0]).command is None and len(got) == lines


def test_text_that_plainly_ended_is_handed_on_at_once():
    for text in ('type @2 "hello"', 'type @2 ""', 'type "2340*0.15="', 'type @2 "a\nb"'):
        assert LineReader().feed(text + "\n") == [text]
    r = LineReader()
    assert r.feed('type @2 "5211"\nkey "Enter"\n') == []  # a number may be inches: the next words tell
    assert r.feed('done "') == ['type @2 "5211"', 'key "Enter"']  # ... or the reply's done, as soon as it starts


def test_two_texts_one_after_the_other_stay_two():
    assert read('type @1 "a 24"\ntype @2 "c\nd"\nkey "Tab"\n') == ['type @1 "a 24"', 'type @2 "c\nd"', 'key "Tab"']
    assert read('type @1 "1"\ntype @2 "2"\ntype @3 "3"\n') == ['type @1 "1"', 'type @2 "2"', 'type @3 "3"']


def test_a_reply_cut_off_runs_nothing_whose_place_isnt_known():
    r = LineReader()
    assert r.feed(f'type @2 "a 24"\n{CLICK}\n') == []
    whole, tail = r.cut()
    assert whole == [] and tail.startswith("type @2")


def test_a_reply_reads_the_same_however_it_arrives_and_nothing_is_lost():
    rnd = random.Random(74)
    rows = ['type @1 "a', 'type @2 "24"', 'type "hi"', 'b"', 'said "yes"', '24"', '32""', CLICK, 'key "Enter"', "Thanks", "",
            'make "x', 'step "one"', '"', 'say "a "b""', 'done "ok"']
    for i in range(3000):
        text = "\n".join(rnd.choice(rows[:-1]) for _ in range(rnd.randint(1, 8))) + rnd.choice(["", "\n", '\ndone "ok"'])
        got = read(text, 1)
        assert got == read(text, 5) == read(text, 9999), text
        assert "".join("".join(got).replace("\\", "").split()) == "".join(text.split()), text
