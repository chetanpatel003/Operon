"""Bugs the live run of 18 Dec 2026 found, each as it happened on the user's PC."""
import asyncio
import time

import pytest

from backend.agents import jobs
from backend.companion.engine import direct, instant
from backend.companion.engine.lines import LineReader, answer
from backend.companion.engine.loop import live_question
from backend.companion.platform import media


def _read(text, size=7):
    r, out = LineReader(), []
    for i in range(0, len(text), size):
        out += r.feed(text[i:i + size])
    return out + r.flush()


def test_a_list_in_an_answer_is_one_answer():
    reply = 'done "Trains tomorrow:\n• 12310 Rajdhani, 17:10\n• 12394 Sampoorn Kranti, 17:30"\n'
    [line] = _read(reply)
    assert answer(line) == "Trains tomorrow:\n• 12310 Rajdhani, 17:10\n• 12394 Sampoorn Kranti, 17:30"


def test_quotes_code_marks_and_length_never_break_an_answer():
    assert answer('done "It means "Where is it?" (kahan hai; $5 & up)"') == 'It means "Where is it?" (kahan hai; $5 & up)'
    assert answer('done "Say \\"hello\\""') == 'Say "hello"'
    long = "a word " * 200
    assert answer(_read(f'done "{long}"\n')[0]) == long.strip()


def test_commands_are_still_one_line_each():
    assert _read('say "On it"\nclick @2 "Play"\ndone "Playing."\n') == ['say "On it"', 'click @2 "Play"', 'done "Playing."']
    assert _read('say "broken\nclick @2\n') == ['say "broken', "click @2"]  # only the answer runs over lines
    assert answer("click @2") == "" and answer('type @3 "done"') == ""


@pytest.mark.parametrize("q,live", [
    ("when is the next india match?", True), ("list trains from delhi to patna tomorrow with timings", True),
    ("weather in pune today", True), ("latest news headlines in india", True),
    ("cheapest flights from delhi to mumbai tomorrow", True), ("who is ratan tata", False),
    ("open the news on bbc", False), ("what's the price in this cell", False), ("book a flight to goa", False),
    ("compare flight prices and make a sheet", False), ("play match point on netflix", False)])
def test_what_is_only_a_live_question(q, live):
    assert live_question(q) is live


def test_the_card_gets_plain_text():
    md = ("**India** play [Sri Lanka](https://x.test/a).\n\n| Train | Time |\n| --- | --- |\n| 12310 | 17:10 |\n\n"
          "Sources:\nhttps://www.espn.com/a\nhttps://bbc.co.uk/b")
    out = jobs.card_text(md)
    assert "**" not in out and "|" not in out and "](" not in out and "• 12310 · 17:10" in out
    assert "Sources:" in out and "espn.com" in out
    assert jobs.card_text("Rain at 5.\nSources: imd.gov.in\n\nSources:\nhttps://imd.gov.in/x").count("Sources:") == 1


def test_the_card_search_keeps_its_not_available_line(monkeypatch):
    async def none(q, card=False):
        return jobs.SEARCH_UNAVAILABLE

    monkeypatch.setattr(jobs, "_oculiz_search", none)
    monkeypatch.setattr(jobs, "search_provider", lambda: "oculiz_ai")
    assert asyncio.run(jobs.search("x", card=True)) == jobs.SEARCH_UNAVAILABLE


class _P:
    def __init__(self, id, status):
        self.id, self.status = id, status

    def can(self, _what):
        return True


def test_forward_goes_to_the_player_just_used(monkeypatch):
    ps = [_P("Spotify.exe", "Paused"), _P("MSEdge", "Paused")]
    monkeypatch.setattr(media, "_used", {"id": "MSEdge", "at": time.monotonic()})
    assert media._pick(ps, "Spotify.exe", "forward").id == "MSEdge"
    assert media._pick(ps, "Spotify.exe", "play").id == "MSEdge"
    ps[0].status = "Playing"
    assert media._pick(ps, "Spotify.exe", "forward").id == "Spotify.exe"  # what is playing is still meant first


@pytest.mark.parametrize("words,kind,what", [
    ("open my downloads folder", "folder", "Downloads"), ("open downloads", "folder", "Downloads"),
    ("open the pictures folder", "folder", "Pictures"), ("open my videos", "folder", "Movies"),
    ("make it full screen", "window", "full screen"), ("full screen", "window", "full screen"),
    ("exit full screen", "window", "leave full screen"), ("maximize", "window", "maximize")])
def test_folders_and_full_screen_are_done_at_once(words, kind, what):
    [c] = direct.match(words)
    assert (c.kind, c.what) == (kind, what)


def test_a_folder_named_after_something_else_is_not_one_of_these():
    for words in ("open my goa trip folder", "open music", "open desktop"):
        got = direct.match(words)
        assert not got or got[0].kind != "folder", words


def test_text_to_write_may_have_lines():
    from backend.companion.autopilot import translator

    [line] = _read('type @34 "To do:\n- Print the deck\n- Call "Ravi" first"\n')[:1]
    assert translator.translate('type @34 "To do:\n- Print the deck"').command.text == "To do:\n- Print the deck"
    assert translator.translate(r'type @34 "a\nb"').command.text == "a\nb"
    assert line.startswith("type @34") and "Call" in line
    assert not translator.translate('select @3 "a\nb"').ok and not translator.translate("click @2\nclick @3").ok


def test_select_all_is_a_key():
    from backend.companion.autopilot import translator

    assert translator.translate('key "cmd+a"').command.key == "cmd+a"


def test_a_few_new_digits_are_a_changed_screen():
    import base64
    import io

    from PIL import Image, ImageDraw

    from backend.companion.autopilot.types import Screenshot
    from backend.companion.engine.frames import FrameGate

    def shot(draw):
        im = Image.new("RGB", (1920, 1080), (32, 32, 32))
        draw(ImageDraw.Draw(im))
        b = io.BytesIO()
        im.save(b, "PNG")
        return Screenshot(b64=base64.b64encode(b.getvalue()).decode(), px=im.size, origin=(0, 0), scale=1.0)

    g = FrameGate()
    assert g.pick(shot(lambda d: None)) is not None
    assert g.pick(shot(lambda d: d.rectangle((600, 500, 601, 518), fill="white"))) is None  # a caret
    assert g.pick(shot(lambda d: d.rectangle((1300, 90, 1400, 130), fill="white"))) is not None  # 351


def test_a_number_pad_needs_no_risk_call():
    from types import SimpleNamespace as S

    from backend.companion.autopilot.types import Command, CommandKind
    from backend.companion.engine.safety import fast_allow

    ok = S(allowed=True, reason_code="", tier=None)
    b = lambda name: S(role="button", name=name, secure=False)  # noqa: E731
    click = Command(CommandKind.CLICK, ref=3)
    assert fast_allow(click, b("Multiply by"), None, ok) == "number_pad" and fast_allow(click, b("Five"), None, ok)
    for name in ("Send", "Delete", "Pay now", "Clear all history", "OK"):
        assert fast_allow(click, b(name), None, ok) == "", name


def test_keys_by_any_usual_name():
    from backend.companion.autopilot import translator
    from backend.companion.autopilot.keys import canonical

    for said, key in (("ctrl+c", "cmd+c"), ("Ctrl+V", "cmd+v"), ("ctrl+x", "cmd+x"), ("ctrl+z", "cmd+z"), ("ctrl+y", "cmd+shift+z"),
                      ("Del", "Delete"), ("Delete", "Delete"), ("backspace", "Backspace"), ("shift+ArrowLeft", "shift+left"),
                      ("ctrl+shift+right", "alt+shift+right"), ("ctrl+tab", "ctrl+tab"), ("alt+left", "cmd+["),
                      ("ctrl+shift+end", "cmd+shift+end"), ("Return", "Enter"), ("left", "ArrowLeft")):
        assert canonical(said) == key, said
        assert translator.translate(f'key "{said}"').command.key == key
    for never in ("ctrl+alt+delete", "alt+f4", "cmd+alt+escape", "ctrl+cmd+q", "win+l", "cmd+shift+3", "ctrl+", "+c", "F1", ""):
        assert canonical(never) == "", never


def test_editing_said_plainly_is_one_key():
    for words, key in (("select all", "cmd+a"), ("copy this", "cmd+c"), ("copy", "cmd+c"), ("cut it", "cmd+x"),
                       ("paste it here", None), ("paste here", "cmd+v"), ("redo", "cmd+shift+z"), ("make it bold", "cmd+b"),
                       ("press delete", "Delete"), ("press the delete key", None), ("press ctrl+c", "cmd+c"),
                       ("hit backspace", "Backspace"), ("copy the second row", None)):
        got = instant.match(words)
        if key is None:
            assert got is None or got.kind != "press", words
        else:
            assert got.kind == "press" and got.commands[0].key == key, words


@pytest.mark.parametrize("app,focus,asks", [("Notepad", "text", False), ("Excel", "other", False),
                                            ("File Explorer", "other", True), ("Outlook", "other", True),
                                            ("File Explorer", "text", False), ("Chrome", "", True)])
def test_delete_edits_text_and_asks_before_it_removes_a_thing(app, focus, asks):
    from backend.companion.autopilot import errors, keys

    cards = []

    async def f():
        return focus

    async def ask(text):
        cards.append(text)
        return False

    why = asyncio.run(keys.check("Delete", app, f, ask))
    assert bool(cards) is asks and why == (errors.DECLINED if asks else "")


def test_every_mouse_action_is_read():
    from backend.companion.autopilot import translator
    from backend.companion.autopilot.types import CommandKind as K

    for line, kind, more in (('click @3', K.CLICK, {"button": "left", "count": 1}),
                             ('click @3 right', K.CLICK, {"button": "right"}),
                             ('click @3 double', K.CLICK, {"count": 2}),
                             ('click @3 triple', K.CLICK, {"count": 3}),
                             ('click @3 shift', K.CLICK, {"mods": ("shift",)}),
                             ('click_at 100,200 "b.txt" ctrl', K.CLICK_AT, {"mods": ("ctrl",)}),
                             ('drag 100,200 400,200 "Total sales"', K.DRAG, {"x2": 400, "y2": 200}),
                             ('hover 10,20 "File"', K.HOVER, {}), ("scroll down 5 at 300,400", K.SCROLL, {"amount": 5}),
                             ("scroll right 2", K.SCROLL, {"direction": "right"})):
        c = translator.translate(line).command
        assert c is not None and c.kind == kind, line
        assert all((tuple(getattr(c, k)) if k == "mods" else getattr(c, k)) == v for k, v in more.items()), (line, c)
