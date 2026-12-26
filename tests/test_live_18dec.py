"""Bugs the live run of 18 Dec 2026 found, each as it happened on the user's PC."""
import os
import types
import asyncio
import time

import pytest

from backend.agents import jobs
from backend.companion.engine import direct, instant
from backend.companion.engine.lines import LineReader, answer
from backend.companion.engine.loop import live_question
from backend.companion.platform import media

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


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
    for never in ("ctrl+alt+delete", "cmd+alt+escape", "ctrl+cmd+q", "win+l", "ctrl+", "+c", "F13", ""):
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


# -- "summarise the pdf", "what's on my screen" (18 Dec, evening: 13 s, then a silent wait) ---------------------------
def _engine(goal, replies, **kw):
    from tests.engine_fakes import DirectActor
    from backend.companion.engine.loop import Engine
    from tests.test_engine_e6_live import drive, mail_driver

    drive()
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        said: list = []

        async def say(self, t):
            self.said.append(t)

        def ink(self, shape):
            pass

    pl = ScriptedPlanner(replies)
    h = Host()
    h.said = []
    d = mail_driver()
    return Engine(goal=goal, driver=d, planner=pl, host=h, mode=Mode.DRIVE, live=True, actor=DirectActor(d), **kw), pl, h


async def test_a_reply_that_cant_be_read_is_asked_again_at_once():
    e, pl, _ = _engine("what's on my screen", ["Here; is $(what) I see", 'done "A PDF about cricket."'])
    res = await asyncio.wait_for(e.run(), 5)
    assert res.outcome == "done" and "cricket" in res.line and len(pl.requests) == 2
    assert "COULD NOT BE READ" in pl.requests[1].history


async def test_saying_or_pointing_ends_the_task():
    e, pl, h = _engine("what's on my screen", ['say "A PDF about the cover drive"'])
    assert (await asyncio.wait_for(e.run(), 5)).outcome == "done" and "cover drive" in h.said[0]
    e, pl, h = _engine("point at the file menu", ['point 100,40 "File"'])
    res = await asyncio.wait_for(e.run(), 5)
    assert res.outcome == "done" and "File" in res.line


def test_which_questions_are_about_the_open_document():
    from backend.companion.engine.open_doc import asks, path_of, watches

    for g in ("summarise the pdf", "summarize this document for me", "what does this report say?", "key points of the article",
              "who wrote this paper", "explain the contract in simple words"):
        assert asks(g), g
    for g in ("what's on my screen", "open the pdf", "make a summary as a pdf", "summarise the latest pdf in downloads",
              "play some music", "email the report to Sam", "highlight the main points in this document"):
        assert not asks(g), g
    assert path_of("file:///C:/Users/me/My%20notes.pdf") == "C:/Users/me/My notes.pdf"
    assert path_of("file:///Users/me/a.pdf") == "/Users/me/a.pdf"
    assert path_of("https://x.com/a.pdf") == path_of("file://server/share/a.pdf") == ""
    assert watches("tell me when the download finishes") and not watches("what's on my screen")


def _pdf(*pages):
    """A small real PDF, one line of text a page."""
    n, objs = len(pages), []
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs += ["<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Kids[{kids}]/Count {n}>>",
             "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    for i, t in enumerate(pages):
        body = f"BT /F1 12 Tf 72 700 Td ({t}) Tj ET"
        objs += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents {5 + 2 * i} 0 R>>",
                 f"<</Length {len(body)}>>stream\n{body}\nendstream"]
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at)
    return (out + f"trailer\n<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{x}\n%%EOF\n").encode()


async def test_the_open_pdf_is_read_whole_and_sent_without_a_picture(tmp_path, monkeypatch):
    from backend.companion.engine import open_doc

    f = tmp_path / "cover drive.pdf"
    f.write_bytes(_pdf("Page one is about timing.", "Page two is about the wrists."))

    class Plat:
        def browser_page(self, w):
            return {"url": "file:///" + str(f).replace("\\", "/").replace(" ", "%20").lstrip("/")}

    monkeypatch.setattr("backend.companion.platform.get", lambda: Plat())
    text = open_doc.read({"title": "cover drive.pdf - Microsoft Edge"}, "t")
    assert "timing" in text and "wrists" in text
    monkeypatch.setattr(open_doc, "read", lambda w, t, live=False: text)
    e, pl, _ = _engine("summarise the pdf", ['done "Timing and wrists."'])
    assert (await asyncio.wait_for(e.run(), 5)).line == "Timing and wrists."
    assert "wrists" in pl.requests[0].document and pl.requests[0].image is None


def test_every_kind_of_list_becomes_the_cards_bullets():
    from backend.companion.engine.lines import tidy

    assert tidy("**Key points**\n- Timing\n* Wrists\n– Balance") == "Key points\n• Timing\n• Wrists\n• Balance"
    assert tidy("Key points: • Timing • Wrists • Balance") == "Key points:\n• Timing\n• Wrists\n• Balance"
    assert tidy("1. Open Word\n2. Type") == "1. Open Word\n2. Type"
    assert tidy("It costs 5 - 7 dollars; 2 * 3 = 6.") == "It costs 5 - 7 dollars; 2 * 3 = 6."
    assert answer('done "Three points:\n- "Timing" first\n- Wrists"') == 'Three points:\n• "Timing" first\n• Wrists'


def test_the_engines_haiku_calls_think_lightly_and_keep_their_instructions(tmp_path):
    """worker/src/index.js forModel: the everyday engine calls are light and cached, the second try is not light."""
    import json
    import subprocess
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "worker/src/index.js").read_text(encoding="utf-8")
    a, b = src.index("function forModel("), src.index("async function callModel(")
    f = tmp_path / "t.mjs"
    f.write_text('const ENGINE_KINDS=["engine","engine_quick","engine_hard"], ENGINE_HARD_KIND="engine_hard";\n' + src[a:b] + """
const body={messages:[{role:"system",content:"x".repeat(9000)},{role:"user",content:"my screen"}],max_tokens:900};
const go=(m,k)=>forModel({AI_FIRST_EFFORT:"low"},m,body,k);
console.log(JSON.stringify([go("anthropic/claude-haiku-5.5","engine"),go("anthropic/claude-haiku-5.5","engine_hard"),go("google/g","engine")]))
""", encoding="utf-8")
    light, hard, other = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert light["reasoning"]["effort"] == "low" and "reasoning" not in hard and "reasoning" not in other
    assert light["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert light["messages"][1]["content"] == "my screen" and isinstance(other["messages"][0]["content"], str)


def test_the_engines_everyday_haiku_calls_can_have_thinking_off(tmp_path):
    """Live, 22 Dec: { effort: low, exclude: true } still thought 175-490 hidden tokens before each plan (first word
    4-7 s). AI_FIRST_EFFORT "low; engine=off" sends { enabled: false } on the engine's everyday calls only."""
    import json
    import subprocess
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "worker/src/index.js").read_text(encoding="utf-8")
    a, b = src.index("function forModel("), src.index("async function callModel(")
    f = tmp_path / "t.mjs"
    f.write_text('const ENGINE_KINDS=["engine","engine_quick","engine_hard"], ENGINE_HARD_KIND="engine_hard";\n' + src[a:b] + """
const body={messages:[{role:"system",content:"x".repeat(9000)},{role:"user",content:"q"}],max_tokens:900};
const go=(e,m,k)=>forModel({AI_FIRST_EFFORT:e},m,body,k);
const h="anthropic/claude-haiku-5.5";
console.log(JSON.stringify([go("low; engine=off",h,"engine"),go("low; engine=off",h,"engine_quick"),
  go("low; engine=off",h,"engine_hard"),go("low; engine=off",h,"answer"),go("Low ; Engine=Medium",h,"engine"),go("",h,"engine")]))
""", encoding="utf-8")
    eng, quick, hard, outside, medium, unset = json.loads(
        subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert eng["reasoning"] == {"enabled": False} and quick["reasoning"] == {"enabled": False}
    assert "reasoning" not in hard  # the second try thinks as the model does
    assert outside["reasoning"] == {"effort": "low", "exclude": True}  # outside the engine: unchanged
    assert medium["reasoning"] == {"effort": "medium", "exclude": True}
    assert "reasoning" not in unset
    assert eng["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}  # still cached


def test_the_deployed_setting_turns_the_engines_thinking_off():
    from pathlib import Path

    toml = (Path(__file__).resolve().parents[1] / "worker/wrangler.toml").read_text(encoding="utf-8")
    assert 'AI_FIRST_EFFORT = "low; engine=off"' in toml


def test_a_line_of_an_answer_may_end_in_a_quoted_word():
    [line] = _read('done "On your screen:\n• A PDF called "Cover Drive"\n• A button, "Print"\n• Page 1 of 2"\n')
    assert answer(line) == 'On your screen:\n• A PDF called "Cover Drive"\n• A button, "Print"\n• Page 1 of 2'
    [line] = _read('done "All set."\nclick @2\nkey "Enter"\n')  # nothing after the end is carried out
    assert answer(line) == "All set."
    [line] = _read('done "Do this:\n1. Open "File"\n2. Click "Print""')
    assert answer(line).endswith('2. Click "Print"')


def test_a_stale_model_list_never_keeps_a_question_waiting(monkeypatch):
    import threading

    from backend import ai_models, oculiz_account

    asked = threading.Event()

    def slow():
        asked.set()
        time.sleep(0.5)
        return False

    monkeypatch.setattr(oculiz_account, "signed_in", slow)
    monkeypatch.setattr(ai_models, "_status", {"at": 0.0, "status": {"x": {"ok": True}}, "resets_at": 0})
    t0 = time.monotonic()
    assert ai_models.refresh_status()["status"] and time.monotonic() - t0 < 0.3
    assert asked.wait(2)


# -- live, 19 Dec: the installed build ------------------------------------------------------------------------------
def test_a_writing_page_is_told_from_a_web_page():
    from backend.companion import uia

    assert uia._doc_editable(True, False, True)  # Notepad
    assert not uia._doc_editable(True, True, True)  # a web page, a PDF: read-only
    assert not uia._doc_editable(True, False, False)  # no value of its own


def test_typing_on_a_page_adds_at_the_cursor_and_only_once(monkeypatch):
    """The page's value is never set (that replaces what the user wrote), and no second way writes it again."""
    from backend.companion import act as act_mod
    from backend.companion import escalate
    from backend.companion.platform import fingerprint

    page = {"kind": "edit", "name": "Text editor", "rect": [0, 0, 900, 700], "enabled": True, "page": True}
    ways = []

    class Host:
        def look(self, prep=None):
            return escalate.Look(controls=[dict(page)], windows=(1,), front=1)

        def value_at(self, x, y):
            return "old line"  # the text never shows up

    async def act(turn, host, action, **kw):
        ways.append(action.way)
        return act_mod.Result("ok", {"sent": True})

    class Tr:
        def step(self, *a, **k):
            return {}

    monkeypatch.setattr(act_mod, "act", act)
    turn = type("T", (), {"tr": Tr(), "prep": None, "emit": lambda self, e: None})()
    asyncio.run(escalate.run_step(turn, Host(), fingerprint.fingerprint(page), "set_value", value="new"))
    assert "press" not in ways and len(ways) == 1


def test_text_added_to_a_page_counts_as_typed():
    from backend.companion import escalate
    from backend.companion.platform import fingerprint

    page = {"kind": "edit", "name": "Text editor", "rect": [0, 0, 900, 700], "enabled": True, "page": True}
    look = escalate.Look(controls=[page], windows=(1,), front=1)
    got = escalate.judge(look, look, fingerprint.fingerprint(page), "set_value", "• Agenda\n• Notes", "Title\r• Agenda\r• Notes\r")
    assert got.result == escalate.DONE and got.reason == "value"


def test_an_old_change_never_takes_a_bare_undo():
    from backend.companion import tasks

    store = tasks.Store()
    assert not store.fresh_undo()
    store._undos.append(tasks.Undo("copy", {"text": "x"}, "the copy"))
    assert store.fresh_undo()
    store._undos[:] = [tasks.Undo("copy", {"text": "x"}, "the copy", at=time.time() - 3600)]
    assert not store.fresh_undo()


def test_opening_a_file_and_asking_a_question_end_there():
    from backend.companion.engine import loop

    assert loop.just_open("open the latest pdf from my downloads folder") and loop.just_open("please open my downloads")
    for more in ("open word and write a letter", "open the latest pdf and summarise it", "summarise the pdf"):
        assert not loop.just_open(more)
    assert loop.just_asked("which country hosts the next olympics") and loop.live_question("who won the last cricket world cup")
    for other in ("what's on my screen", "open the site of the next olympics", "how do i write this in excel"):
        assert not loop.just_asked(other)


def _sight_driver(monkeypatch, at=None, focus=None):
    """The real desktop driver's two new decisions, with only the operating system stood in for."""
    from backend.companion import platform
    from backend.companion.autopilot.desktop import driver as drv

    sent = []

    class P:
        def element_at(self, x, y, full=False):
            return at

        def focused(self):
            return focus

        def value_of(self, element):  # the platform's own name for it (value_at was never there)
            return "".join(t for k, t in sent if k in ("type", "keys"))

        def input(self, what, **kw):
            sent.append((what, kw.get("text", "")))
            return True

    class Gate:
        async def run(self, cmd, ctl, app, send):
            return await send()

    d = drv.DesktopDriver.__new__(drv.DesktopDriver)
    d._raw, d.at_point = {}, ""
    d.scope = type("S", (), {"window": {"pid": 7}, "app": "Canvas"})()
    d._front_is_this_app = lambda pid: True
    d._gate = lambda *a: Gate()

    async def nap(s):
        return None

    d._sleep = nap
    monkeypatch.setattr(platform, "get", lambda: P())
    return d, sent


def test_a_click_goes_by_what_the_ai_sees(monkeypatch):
    for name in ("Text editor", "Pane 4", "", "Toolbar"):
        d, _ = _sight_driver(monkeypatch, at={"kind": "control", "name": name, "rect": [0, 0, 9, 9]})
        assert asyncio.run(d._point_check(5, 5, "Empty writing area")) == ""
    for name in ("Send", "Delete", "Pay now"):  # the one thing a wrong aim must never press
        d, _ = _sight_driver(monkeypatch, at={"kind": "button", "name": name, "rect": [0, 0, 9, 9]})
        assert asyncio.run(d._point_check(5, 5, "Empty writing area")) and d.at_point == name
    d, _ = _sight_driver(monkeypatch, at={"kind": "edit", "name": "Password", "password": True, "rect": [0, 0, 9, 9]})
    assert asyncio.run(d._point_check(5, 5, "Empty writing area")) == "secure_field"


def test_typing_where_the_cursor_is(monkeypatch):
    from backend.companion.autopilot import translator
    from backend.companion.autopilot.types import ActResult

    cmd = translator.translate('type "one\ntwo"').command
    assert cmd.ref is None and cmd.text == "one\ntwo"
    done = lambda ok, changed=None, reason="": ActResult(ok, changed=changed, reason=reason)
    for focus in (None, {"kind": "control", "name": "", "rect": [0, 0, 9, 9]}, {"kind": "edit", "name": "Chat", "rect": [0, 0, 9, 9]}):
        d, sent = _sight_driver(monkeypatch, focus=focus)
        assert asyncio.run(d._type_here(cmd, done)).ok and sent == [("type", "one\ntwo")]
    for focus in ({"kind": "edit", "name": "x", "password": True}, {"kind": "edit", "name": "Card number"},
                  {"kind": "button", "name": "OK"}, {"kind": "control", "name": "Inbox", "read_only": True}):
        d, sent = _sight_driver(monkeypatch, focus=focus)
        assert not asyncio.run(d._type_here(cmd, done)).ok and sent == []


def test_background_never_types_where_the_users_cursor_is():
    from backend.companion.autopilot import translator
    from backend.companion.engine import safety
    from backend.companion.engine.modes import Mode

    cmd = translator.translate('type "hello"').command
    assert safety.base_rules(cmd, None, None, Mode.BACKGROUND).rule == "background_no_pointer"
    assert safety.base_rules(cmd, None, None, Mode.DRIVE) is None


def _assess(line, name="Text editor", where="Notepad", goal="open notepad and write a to-do list for a client meeting"):
    from backend.companion.autopilot import translator
    from backend.companion.autopilot.types import Control, Lane, Observation
    from backend.companion.engine import safety
    from backend.companion.engine.modes import Mode

    box = Control(ref=1, role="textbox", name=name)
    obs = Observation(lane=Lane.DESKTOP, controls=(box,), title=where, where=where, window_id=1, ts=0.0)
    cmd = translator.translate(line).command
    return asyncio.run(safety.Safety().assess(cmd, box if cmd.ref else None, obs, Mode.DRIVE, goal))


def test_the_ai_may_write_what_it_was_asked_to():
    assert _assess('type @1 "To-do: client meeting\\n- Confirm the time"').action == "allow"
    assert _assess('type "To-do: client meeting"').action == "allow"  # where the cursor is
    assert _assess('type @1 "good cafes nearby"', name="Address and search bar", goal="find me a cafe").action == "allow"


def test_a_made_up_fact_is_asked_for_and_a_terminal_asks():
    from backend.companion.engine.loop import PLANNER_MISTAKES

    for line, name in (('type @1 "a@b.com"', "To"), ('type @1 "Rahul Sharma"', "Full name"), ('type @1 "98765 43210"', "Contact")):
        got = _assess(line, name=name, goal="fill in this form for me")
        assert got.action == "deny" and got.rule in PLANNER_MISTAKES, (line, got)
    assert _assess('type @1 "dir"', name="", where="Windows PowerShell", goal="show my files").action == "confirm"


def test_a_click_into_a_text_box_presses_no_key(monkeypatch):
    """Return there writes a line, or sends the message."""
    from backend.companion import act as act_mod
    from backend.companion import escalate
    from backend.companion.platform import fingerprint

    box = {"kind": "edit", "name": "Type a message", "rect": [0, 0, 400, 40], "enabled": True}
    did = []

    class Host:
        def look(self, prep=None):
            return escalate.Look(controls=[dict(box)], windows=(1,), front=1, focused=dict(box))

        def focused(self):
            return dict(box)

        def perform(self, c, what, *a):
            did.append(what)
            return True

        def input(self, what, **kw):
            did.append(what)
            return True

    class Tr:
        def step(self, *a, **k):
            return {}

    async def act(turn, host, action, **kw):
        return await act_mod._by_way(turn, host, action)

    monkeypatch.setattr(act_mod, "act", act)
    turn = type("T", (), {"tr": Tr(), "prep": None, "emit": lambda self, e: None})()
    out = asyncio.run(escalate.run_step(turn, Host(), fingerprint.fingerprint(box), "click"))
    assert out.result == escalate.DONE and did == ["focus"]


def test_long_text_is_not_read_as_missing():
    from backend.companion.engine.verify import Expect

    def check(want, shown):
        c = type("C", (), {"role": "textbox", "name": "Body", "secure": False, "value": shown})()
        return Expect("typed", "x", want, "textbox", "Body").check(type("O", (), {"controls": [c]})())

    long = "Client meeting: agenda, numbers, questions and next steps"
    assert check(long, long[:32]) is True
    assert check(long, "Something else that was there bef") is None  # added after the user's own words
    assert check("hello", "hell") is False


def test_delete_in_text_is_the_drivers_to_judge_and_redo_is_redo():
    from backend.companion import intent
    from backend.companion.engine import instant

    got = _assess('key "Delete"')
    assert got.action == "allow" and got.rule == "fast:plain_key"
    assert instant.match("redo").commands[0].key == "cmd+shift+z"
    assert not intent._RETRY.match("redo") and intent._RETRY.match("try again")


def test_done_is_asked_about_only_when_nobody_saw_the_result():
    from backend.companion.engine import quick
    from backend.companion.engine.loop import DONE, Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost, mail_driver
    from tests.test_engine_t1 import allow

    def run(*replies):
        allow(Mode.DRIVE)
        d, qd = mail_driver(), quick.ScriptedQuick({quick.STEP_DONE: False})
        plan = ScriptedPlanner(list(replies))
        res = asyncio.run(Engine(goal="write a", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), quick=qd).run())
        return res, [q for q, _ in qd.asked if q == quick.STEP_DONE], plan

    res, asked, plan = run('type @1 "a"\n', 'done "ok"\n')  # it looked after typing: believed
    assert res.outcome == DONE and not asked and len(plan.requests) == 2


def test_enter_in_the_type_box_never_confirms_a_card():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend/companion.js").read_text(encoding="utf-8")
    i = js.index("window.OculizConfirm.keyAnswer(e.key, confirmCard.kind)")
    assert "typeOpen && e.target === els.typeinput" in js[i - 700:i]


def test_what_was_opened_comes_to_the_front(monkeypatch):
    from backend.companion import platform
    from backend.companion.engine import surface

    calc, down = {"hwnd": 1, "title": "Calculator"}, {"hwnd": 2, "title": "Downloads - File Explorer"}
    shown, looks = [], []

    class P:
        def windows(self):
            looks.append(1)
            return type("W", (), {"front": calc, "stack": [calc] + ([down] if len(looks) > 2 else [])})()

        def show_window(self, w):
            shown.append(w["hwnd"])
            return True

    monkeypatch.setattr(platform, "get", lambda: P())
    assert surface.bring("C:\\Users\\me\\Downloads", sleep=lambda s: None) and shown == [2]
    assert not surface.bring("report.pdf", within=0) and shown == [2]


def test_a_sum_goes_to_a_calculator_whatever_button_has_the_focus(monkeypatch):
    from backend.companion.autopilot import translator
    from backend.companion.autopilot.types import ActResult

    done = lambda ok, changed=None, reason="": ActResult(ok, changed=changed, reason=reason)
    d, sent = _sight_driver(monkeypatch, focus={"kind": "button", "name": "Clear"})
    assert asyncio.run(d._type_here(translator.translate('type "2340*0.15="').command, done)).ok
    assert sent == [("keys", "2340*0.15=")]  # real key presses since 23 Dec (the clipboard stays)


def test_a_video_that_does_not_start_is_not_called_playing(monkeypatch):
    from backend.companion.engine import loop

    monkeypatch.setattr(loop, "START_TRIES", 2)
    eng = loop.Engine.__new__(loop.Engine)
    eng.stopped = lambda: False
    eng.trace = type("T", (), {"event": lambda self, *a, **k: None})()
    old = {"found": True, "status": "Playing", "title": "Old"}
    for now, want in ((dict(old), False), ({"found": False}, False), ({"found": True, "status": "Paused", "title": "New"}, False),
                      ({"found": True, "status": "Playing", "title": "New"}, True)):
        monkeypatch.setattr(loop, "MEDIA", lambda app, site, n=now: n)
        assert asyncio.run(eng._started("youtube", old)) is want, now


def test_a_folder_windows_moved_is_found_where_it_is(monkeypatch, tmp_path):
    import os
    import sys

    from backend.companion import folders

    home, real = tmp_path / "me", tmp_path / "me" / "OneDrive" / "Desktop"
    real.mkdir(parents=True)
    (home / "Documents").mkdir()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(p).replace("~", str(home)))
    monkeypatch.setattr(folders, "known_folder", lambda n: str(real) if n.lower() == "desktop" else "")
    inside = os.path.join(str(home), "Desktop", "a.xlsx")
    assert folders.where_kept(inside, str(home)) == os.path.join(str(real), "a.xlsx")
    assert folders.where_kept(os.path.join(str(home), "Documents"), str(home)) == os.path.join(str(home), "Documents")
    assert folders.where_kept(os.path.join(str(home), "Nothing"), str(home)) == os.path.join(str(home), "Nothing")
    assert folders.where_kept(inside, str(tmp_path / "other")) == inside


def test_the_ais_own_words_are_never_sent_unseen():
    from backend.companion.autopilot.types import Command, CommandKind, Control
    from backend.companion.engine import quick
    from backend.companion.engine.asked_send import Wrote, sends_unseen
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost, mail_driver
    from tests.test_engine_t1 import allow

    enter, box = Command(CommandKind.KEY, key="Enter"), lambda name, h=40, role="edit": Control(1, role, name, box=(0, 0, 400, h))
    assert sends_unseen(enter, Wrote("On my way"), "WhatsApp") and sends_unseen(enter, Wrote("x", box("")), "Slack")
    assert sends_unseen(Command(CommandKind.KEY, key="cmd+enter"), Wrote("x", box("")), "Outlook")
    assert not sends_unseen(enter, None, "WhatsApp") and not sends_unseen(enter, Wrote("x"), "Microsoft Word")
    assert not sends_unseen(enter, Wrote("x", box("", 600)), "Some editor")
    assert not sends_unseen(enter, Wrote("x", box("Address and search bar")), "Google Chrome")

    allow(Mode.DRIVE)
    d, host = mail_driver(), RecHost()
    asked = []

    async def confirm(card):
        asked.append(card)
        return False

    host.confirm = confirm
    asyncio.run(Engine(goal="reply to Sam", driver=d, planner=ScriptedPlanner(['type @2 "I quit"\nkey "Enter"\n', 'done "ok"\n']),
                       host=host, actor=DirectActor(d), quick=quick.ScriptedQuick({quick.RISK: 0.0})).run())
    assert len(asked) == 1 and asked[0].startswith('Send "I quit"')


def test_a_key_pressed_a_number_of_times_runs_at_once():
    from backend.companion.engine import instant

    for words, key, n in (("press backspace 5 times", "Backspace", 5), ("hit tab twice", "Tab", 2),
                          ("press delete three times", "Delete", 3), ("press enter", "Enter", 1)):
        got = instant.match(words)
        assert got is not None and [c.key for c in got.commands] == [key] * n, words


def test_a_quote_closed_before_a_list_is_not_shown():
    from backend.companion.engine.lines import answer

    got = answer('done "It has four items:"\n- One\n- Two "best" plan\n- Three"')
    assert got == 'It has four items:\n• One\n• Two "best" plan\n• Three'


def test_a_file_opens_in_the_app_named_on_windows(monkeypatch, tmp_path):
    from backend.companion.platform import apps, office

    book = tmp_path / "Cafe budget.xlsx"
    book.write_bytes(b"x")
    shown, started = [], []
    monkeypatch.setattr(office, "installed", lambda p: True)
    monkeypatch.setattr(office, "show", lambda p: shown.append(p) or True)
    monkeypatch.setattr(apps.proc, "start", lambda argv: started.append(argv))
    assert apps.win_open_with(str(book), "excel")["app"] == "Excel" and shown == [str(book)]
    exe = tmp_path / "notepad++.exe"
    exe.write_bytes(b"x")
    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: str(exe))
    assert apps.win_open_with(str(book), "notepad++")["path"] == str(book) and started == [[str(exe), str(book)]]
    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: "shell:AppsFolder\\Some.App")
    import pytest
    from backend.companion.platform.files import FilesError

    with pytest.raises(FilesError):
        apps.win_open_with(str(book), "some app")


def test_a_document_with_a_live_cursor_is_a_place_to_type(monkeypatch):
    from backend.companion import uia

    class T2:
        def __init__(self, active):
            self.active = active

        def QueryInterface(self, _):
            return self

        def GetCaretRange(self):
            return (self.active, object())

    class El:
        def __init__(self, ct, pattern):
            self.CurrentControlType, self._p = ct, pattern

        def GetCurrentPattern(self, pid):
            return self._p if pid == uia._TEXT_PATTERN2 else None

    monkeypatch.setitem(uia._state, "mod", type("M", (), {"IUIAutomationTextPattern2": object})())
    assert uia._caret_live(El(uia._DOCUMENT, T2(1)))            # Word's page
    assert not uia._caret_live(El(uia._DOCUMENT, T2(0)))        # a document without a cursor
    assert not uia._caret_live(El(uia._DOCUMENT, None))         # a web page (no such pattern)
    assert not uia._caret_live(El(50000, T2(1)))                # not a document at all


def test_a_settings_page_is_opened_by_its_arrow_never_its_switch():
    from backend.companion.autopilot.types import Control
    from backend.companion.platform import settings_pages

    for state in ({"on"}, {"off"}):
        switch, arrow = Control(1, "button", "Night light", state=frozenset(state)), Control(2, "button", "Night light")
        assert settings_pages.on_screen([switch, arrow], "Night light") is arrow
        assert settings_pages.on_screen([switch], "Night light") is None


def test_writing_apps_are_known_by_their_program_names_too():
    from backend.companion.autopilot import keys

    for app in ("WINWORD.EXE", "POWERPNT.EXE", "EXCEL.EXE", "soffice.bin", "mspaint.exe", "Microsoft Word", "Notepad.exe"):
        assert keys.is_editor(app), app
    for app in ("WhatsApp.exe", "Slack", "msedge.exe", "Telegram", "Outlook"):
        assert not keys.is_editor(app), app


def test_a_file_name_with_a_space_left_unquoted_is_still_one_name():
    import os
    from backend.companion.terminal import parse

    home = os.path.expanduser("~")
    r = parse.parse("```powershell\nGet-ChildItem ~/Desktop, ~/Documents, ~/Downloads -Recurse -Filter *cafe budget*.xls*"
                    " | Invoke-Item\n```", home=home, dialect="powershell", win=True)
    assert [c.args["path"].text.replace("\\", "/").rsplit("/", 1)[-1] for c in r.commands] == ["Desktop", "Documents", "Downloads"]
    assert {c.args["name"] for c in r.commands} == {"*cafe budget*.xls*"}
    r = parse.parse("```powershell\nGet-ChildItem -Filter *.pdf ~/Documents -Recurse\n```", home=home,
                    dialect="powershell", win=True)  # a folder after the filter is still a folder
    assert [c.args["path"].text[-9:] for c in r.commands] == ["Documents"] and r.commands[0].args["name"] == "*.pdf"


def test_the_allowance_check_has_time_and_cards_name_pointer_actions():
    from backend.companion import gate, scope

    assert scope.TIMEOUT_S >= 5  # a Haiku reply at 2.03 s must not empty the task's allowance list
    assert gate.summary("drag", {}, "It has been a pleasure", "").startswith("Drag across ") and "It has been a pleasure" in gate.summary("drag", {}, "It has been a pleasure", "")
    assert gate.summary("drag", {}, "", "") != "drag"


def test_a_click_is_placed_by_the_picture_the_ai_saw_not_the_full_size_one():
    import base64
    import io as _io

    from PIL import Image

    from backend.companion.autopilot.types import Command, CommandKind, Observation, Screenshot
    from backend.companion.engine import frames
    from backend.companion.engine.loop import on_screen

    buf = _io.BytesIO()
    Image.new("RGB", (1280, 720)).save(buf, "PNG")
    full = Screenshot(b64=base64.b64encode(buf.getvalue()).decode(), px=(1280, 720), origin=(0.0, 0.0), scale=1.0)
    small = frames.downscale(full)
    assert small.px == (1024, 576)
    from backend.companion.autopilot.types import Lane

    obs = Observation(lane=list(Lane)[-1], controls=(), image=full)
    cmd = Command(CommandKind.CLICK_AT, x=351, y=223, text="Client")
    got = on_screen(cmd, obs, small)
    assert (round(got.x, 1), round(got.y, 1)) == (438.8, 278.8)  # 351 / 0.8, 223 / 0.8: where "Client" is


def test_a_drag_in_the_app_in_use_is_covered_like_a_click():
    from backend.companion import gate, scope

    assert gate.targets("drag", {"x": 1, "y": 2, "x2": 3, "y2": 4}, "Word") == [("click", "Word")]
    sc = scope.Scope((scope.ScopeRule("click", ""),), set_at=1.0)
    tools = ("drag", "click_at", "click")
    d = gate.decide("drag", {"x": 1, "y": 2}, tier="reversible", tools=tools, scope=sc, app="Word",
                    label="It has been a pleasure")
    assert d.verdict == gate.PASS
    d = gate.decide("drag", {"x": 1, "y": 2}, tier="irreversible", tools=tools, scope=sc, app="Word", label="Trash")
    assert d.verdict == gate.ASK  # a drop that deletes still asks


def test_a_later_turn_s_words_widen_the_task_like_a_first_turn_s(monkeypatch):
    import asyncio

    from backend.companion import scope

    class Rec:
        id, added = "t1", []

        def add_user_rules(self, rules):
            self.added += list(rules)
            return len(rules)

    async def ask(goal):
        return scope.parse('{"rules": [{"action": "click", "on": ""}]}')

    monkeypatch.setattr(scope, "_ask", ask)
    monkeypatch.setattr(scope, "from_rules", lambda goal: None)
    rec = Rec()

    async def go():
        scope.widen_later(rec, "drag to select the words It has been a pleasure")
        await scope._pending.pop(rec.id)

    asyncio.run(go())
    assert [(r.action, r.on) for r in rec.added] == [("click", "")]


def test_a_drag_that_starts_on_selected_text_clicks_first_so_it_selects(monkeypatch):
    import asyncio
    import types

    from backend.companion import platform
    from backend.companion.autopilot.desktop.driver import DesktopDriver
    from backend.companion.autopilot.types import Command, CommandKind

    sent = []

    def sender(what, done, **args):
        async def go():
            sent.append(what)
            return types.SimpleNamespace(ok=True, reason="")
        return go

    def sender_click(done, x, y):
        async def go():
            sent.append("click")
            return types.SimpleNamespace(ok=True, reason="")
        return go

    class Gate:
        async def run(self, command, ctl, app, send):
            return await send()

    for selected, want in ((True, ["click", "drag"]), (False, ["drag"])):
        sent.clear()
        monkeypatch.setattr(platform, "get", lambda s=selected: types.SimpleNamespace(
            in_text_selection=lambda x, y: s, input=lambda kind, **a: True))
        me = types.SimpleNamespace(scope=types.SimpleNamespace(window={"pid": 7}, app="Word"),
                                   _front_is_this_app=lambda pid: True, _in_window=lambda x, y: True,
                                   _sender=sender, _sender_click=sender_click, _gate=lambda *a: Gate())

        async def no_problem(*a, **k):
            return ""

        me._ends_check, me._sleep, me._halted = no_problem, no_problem, lambda: ""
        async def plain(*a):
            return {"kind": "edit", "editable": True}

        me._at = plain
        me._moved_here, me._frame = lambda x, y: True, lambda: None  # no picture to compare with
        me.signals = types.SimpleNamespace(expect=lambda *a: None, done_acting=lambda: None)
        cmd = Command(CommandKind.DRAG, x=10, y=10, x2=50, y2=10, text="It has been")
        assert asyncio.run(DesktopDriver._drag(me, cmd, lambda *a, **k: None)).ok
        assert sent == want


def test_a_video_asked_for_plays_from_its_start_and_its_window_comes_forward(monkeypatch):
    import types

    from backend.companion import platform
    from backend.companion.engine import surface
    from backend.companion.play import from_start

    assert from_start("https://www.youtube.com/watch?v=abc") == "https://www.youtube.com/watch?v=abc&t=0s"
    assert from_start("https://www.youtube.com/watch?v=abc&t=95s").endswith("t=95s")
    assert from_start("https://open.spotify.com/track/x") == "https://open.spotify.com/track/x"

    shown = []
    wins = [{"hwnd": 1, "process": "WindowsTerminal.exe", "title": "shell"},
            {"hwnd": 2, "process": "msedge.exe", "title": "Lofi - YouTube"},
            {"hwnd": 3, "process": "msedge.exe", "title": "Other - Edge"}]
    fake = types.SimpleNamespace(windows=lambda: types.SimpleNamespace(stack=wins),
                                 show_window=lambda w: shown.append(w["hwnd"]) or True)
    monkeypatch.setattr(platform, "get", lambda: fake)
    before = {w["hwnd"]: w["title"] for w in wins}  # the new tab shows the same title: nothing changed
    clock = iter([0.0, 0.0, 5.0, 5.0])
    assert surface.bring_changed(before, lambda p: "msedge" in p.lower(), sleep=lambda s: None,
                                 clock=lambda: next(clock))
    assert shown == [2]  # Edge's top-most window, where the link opened


def test_a_screenshot_goes_to_the_desktop_where_this_computer_keeps_it(monkeypatch, tmp_path):
    """Live, 19 Dec: "take a screenshot" said "I'm not allowed in shahb": home + "Desktop" wasn't there (OneDrive)."""
    from backend.companion import folders

    home = tmp_path / "home"
    real = tmp_path / "home" / "OneDrive" / "Desktop"
    real.mkdir(parents=True)
    monkeypatch.setattr(folders.sys, "platform", "win32")
    monkeypatch.setattr(folders.os.path, "expanduser", lambda p: str(home) + p[1:] if p.startswith("~") else p)
    monkeypatch.setattr(folders, "known_folder", lambda n: str(real) if n.lower() == "desktop" else "")
    from backend.companion.terminal import run

    rc = types.SimpleNamespace(home=str(home), cwd=str(home), pm=os.path)
    assert run.abs_path("~/Desktop", rc) == str(real)


def test_a_file_opens_in_a_store_app_through_windows_open_with(monkeypatch, tmp_path):
    """Live, 19 Dec: "open meeting notes in notepad" was refused: Windows 11's Notepad has no program file to start.
    Windows' own Open with list opens it in any registered app; Notepad++ is never taken for Notepad."""
    from backend.companion.platform import apps

    notes = tmp_path / "notes.txt"
    notes.write_text("x")
    asked = []
    listed = {"notepad": "Notepad", "notepad++": "Notepad++", "winword": "Word"}

    def open_with(path, ext, want):
        asked.append((ext, sorted(want)))
        return next((listed[k] for k in sorted(want) if k in listed), "")

    monkeypatch.setattr(apps, "_shell_open_with", open_with)
    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: "shell:AppsFolder\\Microsoft.WindowsNotepad!App")
    assert apps.win_open_with(str(notes), "notepad") == {"path": str(notes), "app": "Notepad"}
    assert apps.win_open_with(str(notes), "Notepad++")["app"] == "Notepad++"
    assert asked[1] == (".txt", ["notepad++"])  # its own name only: never widened to plain Notepad
    assert apps.win_open_with(str(notes), "WINWORD.EXE")["app"] == "Word"


def test_a_question_about_a_file_is_decided_from_its_meaning_not_a_word_list(monkeypatch):
    """Live, 19 Dec: "what's in it" right after a find was refused 4 times (P2's fixed word list) and said "Done."
    One separate quick question decides; offline, the word list is the answer, so nothing is read on a guess."""
    import asyncio

    from backend.companion.engine import quick
    from backend.companion.terminal import engine

    st = types.SimpleNamespace(may_read=None, rc=types.SimpleNamespace(home="C:\\Users\\u"))
    steps = []
    turn = types.SimpleNamespace(user_text="what's in it", files_earlier=["C:\\Users\\u\\Documents\\notes.txt"],
                                 tr=types.SimpleNamespace(step=lambda *a: steps.append(a)))
    cmd = types.SimpleNamespace(text='Get-Content "~/Documents/notes.txt"')
    yes = quick.ScriptedQuick({quick.ABOUT_CONTENTS: True})
    monkeypatch.setattr(engine, "QUICK", lambda: yes)
    assert asyncio.run(engine._may_read(turn, st, cmd)) is True
    assert "EARLIER: ~/Documents/notes.txt" in yes.asked[0][1].replace("\\", "/") and "REQUEST: what's in it" in yes.asked[0][1]
    asyncio.run(engine._may_read(turn, st, cmd))
    assert len(yes.asked) == 1  # once a turn

    st.may_read = None
    monkeypatch.setattr(engine, "QUICK", lambda: quick.ScriptedQuick({quick.ABOUT_CONTENTS: RuntimeError("offline")}))
    assert asyncio.run(engine._may_read(turn, st, cmd)) is False  # offline: the fixed list, which says no
    turn.user_text = "what does it say"
    assert asyncio.run(engine._may_read(turn, st, cmd)) is True  # the list's own words need no question


def test_a_find_says_where_it_found_the_file_and_the_answer_is_never_cut():
    from backend.companion.terminal.engine import _closing

    reads = [("miss", "No notes test found in OneDrive/Desktop."), ("read", "Found notes test.txt in Documents."),
             ("miss", "No notes test found in Downloads."), ("words", "It's in Documents\\Oculiz Test.")]
    assert _closing([], reads) == ["Found notes test.txt in Documents.", "It's in Documents\\Oculiz Test."]
    nowhere = [("miss", "No x found in Desktop."), ("miss", "No x found in Downloads.")]
    assert _closing([], nowhere) == ["No x found in Desktop.", "No x found in Downloads."]


async def test_a_job_files_has_no_built_in_way_for_goes_to_the_screen_unsaid():
    """Live, 19 Dec: "open meeting notes in notepad": Files told the user to open it with File, Open themselves.
    Now Files hands it back (outcome "unable": why, what it tried) and the engine does it on the screen; nothing is
    said until the task's own end. In a mode that may not use the screen, Files says its line as before."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)

    class Files:
        def __init__(self):
            self.calls = []

        async def run(self, what, work=False, screen=False):
            self.calls.append(screen)
            return {"outcome": "unable", "said": [], "ended": "unable", "why": "Notepad doesn't take a file from me.",
                    "tried": 'oculiz open-with "~/Documents/notes.txt" Notepad'}

    class Host:
        def __init__(self):
            self.said = []

        async def say(self, text):
            self.said.append(text)

        async def ask(self, *a):
            return None

    f, plan = Files(), ScriptedPlanner(['files "open notes.txt in Notepad"\n', 'done "Opened it."\n'])
    e = Engine(goal="open notes in notepad", driver=NoWindow(), planner=plan, host=Host(), mode=Mode.DRIVE,
               actor=object(), files=f)
    await e.run()
    assert f.calls == [True] and e._screen_instead
    told = " ".join(e._answers)
    assert "NO BUILT-IN WAY" in told and "~/Documents/notes.txt" in told and "File, Open" in told
    assert [r["phase"] for r in e.trace.records if r["event"] == "files"][-1] == "screen_instead"


async def test_files_hands_back_only_when_the_engine_may_use_the_screen():
    from backend.companion.terminal import engine as term

    said = []

    async def say(turn, host, line):
        said.append(line)

    steps = []
    turn = types.SimpleNamespace(files_screen=True, tr=types.SimpleNamespace(step=lambda *a: steps.append(a)))
    st = term.TurnState.__new__(term.TurnState)
    st.failed, st.ended = False, ""
    cmd = types.SimpleNamespace(text='oculiz open-with "~/notes.txt" Notepad')
    import pytest

    mp = pytest.MonkeyPatch()
    mp.setattr(term, "_say", say)
    try:
        await term._fail(turn, None, st, "not_yet", "Notepad doesn't take a file from me.", cmd)
        assert said == [] and st.ended == "unable" and turn.files_unable["tried"] == cmd.text
        turn.files_screen = False  # Background, dry run, or the screen was already tried: said as before
        st2 = term.TurnState.__new__(term.TurnState)
        st2.failed, st2.ended, st2.said, st2.read_said, st2.notes, st2.tail, st2.unreadable, st2.found = \
            False, "", [], [], [], [], 0, []
        await term._fail(turn, None, st2, "not_yet", "Notepad doesn't take a file from me.", cmd)
        assert said == ["Notepad doesn't take a file from me."]
        await term._fail(turn, None, st2, "missing", "No such file.", cmd)  # only "no built-in way" is handed back
        assert said[-1] == "No such file."
    finally:
        mp.undo()


def test_keys_before_oculiz_acts_are_the_user_working_not_a_takeover():
    """Live, 19 Dec: typing in another app stopped 3 requests 5 s in, before Oculiz had done anything. Before its first
    action a key or the mouse is the user using their computer; once it acts, either is a takeover."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)

    class Signals:
        def __init__(self):
            self.why, self.carried = "key", 0

        def carry_on(self):
            self.carried += 1
            self.why = ""

        def _read(self):
            return (0.0, 0.0)

    class Driver(NoWindow):
        def __init__(self):
            super().__init__()
            self.signals = Signals()

        def stop_requested(self):
            return False

        def pause_requested(self):
            return bool(self.signals.why)

    d = Driver()
    e = Engine(goal="x", driver=d, planner=ScriptedPlanner([]), host=None, mode=Mode.DRIVE, actor=object())
    assert e.stopped() is False and d.signals.carried == 1  # nothing acted yet: carry on
    d.signals.why, e.acted, e._driven = "key", 1, 1
    assert e.stopped() is True  # Oculiz is acting: the user's key is a takeover


def test_an_open_is_not_driving_so_the_mouse_moving_while_the_model_thinks_is_not_a_takeover():
    """Live, 20 Dec: "open anjali tiwari's chat on whatsapp" opened the app (acted 1), the model took 4.6 s to answer,
    the mouse moved 970 px, and the task stopped on takeover:mouse before one click. Three requests in a row. Only a
    command sent to the screen (click, type, key, scroll) makes the pointer Oculiz's."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)

    class Signals:
        def __init__(self):
            self.why, self.carried = "mouse", 0

        def carry_on(self):
            self.carried += 1
            self.why = ""

        def _read(self):
            return (1319.0, 137.0)

    class Driver(NoWindow):
        def __init__(self):
            super().__init__()
            self.signals = Signals()

        def stop_requested(self):
            return False

        def pause_requested(self):
            return bool(self.signals.why)

    d = Driver()
    e = Engine(goal="x", driver=d, planner=ScriptedPlanner([]), host=None, mode=Mode.DRIVE, actor=object())
    e.acted = 1  # the app was opened (opener), nothing sent to the screen
    assert e.stopped() is False and d.signals.carried == 1
    for n in ("_opens",):
        setattr(e, n, 1)
    d.signals.why = "mouse"
    assert e.stopped() is False  # still only the open
    d.signals.why, e._driven = "mouse", 1  # now a click went out
    assert e.stopped() is True


def test_each_command_through_the_actor_counts_as_driving():
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "backend" / "companion" / "engine" / "loop.py").read_text("utf-8")
    assert re.search(r"res = await self\.actor\(cmd, ctl, self\._obs, confirmed\)\n\s+self\.acted \+= 1\n\s+self\._driven \+= 1", src)
    assert "if not self._driven and" in src


def test_a_follow_up_knows_what_oculiz_just_answered():
    """Live, 19 Dec: "what transition would suit this deck" -> "A subtle Fade…", then "add it to all slides" asked
    which one ("I don't have the suggestion from the last task"). The planner now gets the last exchange."""
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    e = Engine(goal="add it to all slides", driver=NoWindow(), planner=ScriptedPlanner([]), host=None,
               mode=Mode.DRY_RUN, last_exchange={"words": "what transition would suit this deck",
                                                "reply": "A subtle Fade suits this deck best."})
    ctx = e._context()
    assert 'the user said "what transition would suit this deck"' in ctx and "A subtle Fade suits this deck best." in ctx
    assert "JUST BEFORE" not in Engine(goal="x", driver=NoWindow(), planner=ScriptedPlanner([]), host=None,
                                       mode=Mode.DRY_RUN)._context()


def test_an_app_typed_with_a_slip_is_still_the_app_the_user_named():
    """Live, 19 Dec: "opne the calcultor" asked 'Open the app "Calculator"? That app isn't one you asked for.'"""
    from backend.companion.autopilot.scope import TaskScope, app_said

    assert app_said("Calculator", "opne the calcultor") and app_said("Notepad", "open notpead")
    assert app_said("Excel", "open exel") and app_said("Spotify", "play it on spotfy")
    assert not app_said("Notepad", "open my notes") and not app_said("Mail", "open my emails")
    assert not app_said("Zoom", "open room")  # under 4 letters of slack: 4-letter names must be exact
    assert TaskScope(request="opne the calcultor").names_app("Calculator")


async def test_pointing_at_something_in_a_background_office_file_brings_its_window_first():
    """Live, 19 Dec: "show me where the bold button is in excel" said "I can't see Excel's ribbon": pointing needs the
    window, and the engine now decides that itself (as it already did for clicks), not the model writing `screen`."""
    from backend.companion.autopilot.types import CommandKind
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    e = Engine(goal="show me the bold button", driver=NoWindow(), planner=ScriptedPlanner([]), host=None,
               mode=Mode.GUIDE, office=types.SimpleNamespace(app="Excel"))
    went = []

    async def to_screen(why):
        went.append(why)

    e._to_the_screen = to_screen
    e.no_window = True
    await e._screen_first(CommandKind.POINT)
    assert went == ["point"]
    e.mode = Mode.DRY_RUN
    await e._screen_first(CommandKind.POINT)
    assert went == ["point"]  # a dry run never brings a window forward


async def test_moving_to_a_window_moves_the_actions_too():
    """Live, 19 Dec: after an Office file's window came forward, every click, key and scroll failed "not_supported":
    only the view had moved to the new driver, the actor still held the old one."""
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    closed = []

    class Old(NoWindow):
        async def close(self):
            closed.append(True)

    actor = types.SimpleNamespace(driver=None)
    old, new = Old(), types.SimpleNamespace(no_window=False, scope=None)
    e = Engine(goal="x", driver=old, planner=ScriptedPlanner([]), host=None, mode=Mode.DRIVE, actor=actor)
    actor.driver = old
    await e._use_window(new)
    assert e.driver is new and actor.driver is new and e.no_window is False and closed == [True]


def test_a_screenshot_asked_for_is_one_new_file_with_no_folder_card(monkeypatch, tmp_path):
    """Live, 19 Dec: "take a screenshot" asked "Let Oculiz work in Desktop?". The plan now names the one new file;
    the rule for a new file the user asked for covers exactly that file."""
    from backend.companion import act as act_mod
    from backend.companion.platform import media
    from backend.companion.terminal import engine

    desk = tmp_path / "Desktop"
    desk.mkdir()
    (desk / media.screenshot_name()).write_bytes(b"x")  # one already there with that name
    path = media.screenshot_path(str(desk))
    assert path.endswith(".png") and not os.path.exists(path) and os.path.dirname(path) == str(desk)
    monkeypatch.setattr(engine, "user_folders", lambda: {engine.folders.normalise(str(desk))})
    a = act_mod.Action("term_make", {"op": "screenshot", "path": path})
    assert engine._new_document(a, path)
    assert engine.asked_new_document("screenshot", path, "take a screenshot")
    assert not engine.asked_new_document("screenshot", path, "what's on my screen")


def test_lines_written_as_separate_strings_are_lines_without_their_quotes():
    from backend.companion.engine.lines import answer

    got = answer('done "To change it:" "1. Right-click the desktop." "2. Open Background (it\'s on the left)." "3. Pick one."')
    assert got == "To change it:\n1. Right-click the desktop.\n2. Open Background (it's on the left).\n3. Pick one."
    assert answer('done "He said \\"yes\\" twice."') == 'He said "yes" twice.'  # quotes in words stay


def test_a_video_oculiz_started_is_moved_back_to_its_start(monkeypatch):
    """Live, 19 Dec: a clicked result resumed 2 h 44 min in (the site's history). Whatever started it, a play request
    plays from the start; "resume" keeps the place."""
    import asyncio

    from backend.companion.engine import loop
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    sought = []
    monkeypatch.setattr(loop, "FROM_START", lambda app: sought.append(app) or {"ok": True})
    e = Engine(goal="play some lofi music on youtube", driver=NoWindow(), planner=ScriptedPlanner([]), host=None,
               mode=Mode.DRIVE)
    asyncio.run(e._from_the_start("youtube", {"at": 9863.0}))
    asyncio.run(e._from_the_start("youtube", {"at": 3.0}))  # it really started: left alone
    assert sought == ["youtube"]
    e.goal = "resume the lofi video"
    asyncio.run(e._from_the_start("youtube", {"at": 9863.0}))
    assert sought == ["youtube"]


def test_the_offline_risk_floor_judges_the_control_not_the_request():
    """Live, 19 Dec: an OK on Word's error message asked "Click OK in WINWORD?" because the request said "sending"."""
    import asyncio

    from backend.companion.engine import quick

    off = quick.OfflineQuick()
    ok = 'ACTION: click button "OK"\nIN: WINWORD\nGOAL: write a thank-you note to Priya for sending the invoice'
    send = 'ACTION: click button "Send"\nIN: Outlook\nGOAL: write a note to Priya'
    drop = 'ACTION: drag "report.docx"\nDROP ON: "Recycle Bin"\nIN: Explorer\nGOAL: tidy up'
    assert asyncio.run(off.ask(quick.RISK, ok)) < 0.6
    assert asyncio.run(off.ask(quick.RISK, send)) >= 0.6
    assert asyncio.run(off.ask(quick.RISK, 'click "Delete"')) >= 0.6  # no ACTION line: the whole text
    assert asyncio.run(off.ask(quick.RISK, drop)) >= 0.6  # Windows calls its bin "Recycle Bin" (the Mac: Trash)


def test_the_planner_knows_where_the_request_was_made_after_another_window_comes_forward():
    """Live, 19 Dec: "copy this note into a new notepad tab" asked in Word; with Notepad in front the AI copied
    Notepad's own text as "this note"."""
    from backend.companion.autopilot.types import Observation
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    e = Engine(goal="copy this note into a new notepad tab", driver=NoWindow(), planner=ScriptedPlanner([]), host=None,
               mode=Mode.DRIVE)
    e._asked_in = ("WINWORD", "Document1 - Word")
    e._obs = Observation(lane="desktop", controls=[], where="WINWORD", title="Document1 - Word")
    assert "ASKED WHILE LOOKING AT" not in e._context()
    e._obs = Observation(lane="desktop", controls=[], where="Notepad", title="Untitled - Notepad")
    assert 'ASKED WHILE LOOKING AT: WINWORD - Document1 - Word' in e._context()


def test_strings_one_a_line_lose_their_quotes():
    """Live, 19 Dec (round 3): the steps came one quoted string a line."""
    from backend.companion.engine.lines import answer

    got = answer('done "To change it on Windows 11:"\n"1. Right-click the desktop."\n"2. Click Background."\n'
                 '"3. Pick one."')
    assert got == "To change it on Windows 11:\n1. Right-click the desktop.\n2. Click Background.\n3. Pick one."
    assert answer('done "\\"Hello\\""') == '"Hello"'  # one line that is a quotation stays one


def test_an_asked_for_screenshot_s_file_is_a_target_the_new_file_rule_sees(monkeypatch, tmp_path):
    from backend.companion import act as act_mod
    from backend.companion.terminal import engine

    shot = act_mod.Action("term_read", {"op": "screenshot", "path": str(tmp_path / "Screenshot.png")})
    look = act_mod.Action("term_read", {"op": "find", "path": str(tmp_path)})
    assert engine._targets(shot) == [str(tmp_path / "Screenshot.png")]
    assert engine._targets(look) == []


def test_an_asked_for_screenshot_passes_the_folder_gate_without_a_card(monkeypatch, tmp_path):
    """Live, 19 Dec (round 3): end to end through the folder gate: no card, and only that one file is allowed."""
    import asyncio
    from types import SimpleNamespace

    from backend.companion import act as act_mod
    from backend.companion import folders
    from backend.companion.platform import media
    from backend.companion.terminal import engine as te

    desk = tmp_path / "Desktop"
    desk.mkdir()
    monkeypatch.setattr(folders, "known_folder", lambda n: str(desk) if n == "desktop" else "")
    path = media.screenshot_path(str(desk))
    shot = act_mod.Action("term_read", {"op": "screenshot", "path": path})
    st = SimpleNamespace(rc=SimpleNamespace(task_id="shot-1", cwd=""))
    assert asyncio.run(te._folders_for(SimpleNamespace(), None, [(None, [shot])], st)) is True
    assert folders.check(path, "shot-1").ok
    assert folders.check(str(desk / "other.txt"), "shot-1").reason == "not_approved"
    folders.forget_task("shot-1")


def test_words_about_what_the_model_was_given_are_never_said():
    """Live, 19 Dec (round 3): "The file's text is in the data above, so I can tell you what it says." """
    from backend.companion.terminal.engine import for_the_user

    got = for_the_user("The file's text is in the data above, so I can tell you what it says.\nIt's a short list of "
                       "meeting notes:\n- Call the supplier on Monday\n- Send the invoice to Priya")
    assert got == "It's a short list of meeting notes:\n- Call the supplier on Monday\n- Send the invoice to Priya"
    assert for_the_user("Above all, keep it short. The total is 171,200.") == "Above all, keep it short. The total is 171,200."
    assert for_the_user("It's invoice-2026-11.pdf, in Downloads.") == "It's invoice-2026-11.pdf, in Downloads."


async def test_a_play_request_ending_any_way_starts_what_it_started_from_the_start(monkeypatch):
    """Live, 19 Dec (round 4): the lane's link was a dead stream and the planner clicked another video; the check sat
    on the lane's own path. Now it is where every play request ends."""
    from backend.companion.engine import loop
    from backend.companion.engine.loop import DONE, Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        async def say(self, text):
            pass

    sought = []
    monkeypatch.setattr(loop, "FROM_START", lambda app: sought.append(app) or {"ok": True})
    playing = {"found": True, "status": "Playing", "title": "Best of lofi", "at": 9863.0}
    monkeypatch.setattr(loop, "MEDIA", lambda action, app: playing)

    def eng():
        e = Engine(goal="play some lofi music on youtube", driver=NoWindow(), planner=ScriptedPlanner(['done "On."\n']),
                   host=Host(), mode=Mode.DRIVE)
        e._play_before = ("youtube", {"found": True, "status": "Paused", "title": "Something else"})
        return e

    assert (await eng().run()).outcome == DONE and sought == ["youtube"]
    e = eng()
    e._play_before = ("youtube", dict(playing))  # the same thing was already playing: not Oculiz's to move
    await e.run()
    assert sought == ["youtube"]
    e = eng()
    e._play_before = None  # not a play request
    await e.run()
    assert sought == ["youtube"]


async def test_a_done_after_only_opening_an_app_is_questioned_once():
    """Live, 19 Dec: "open a new word document and write a short thank-you note…" opened Word, saw an older note and
    said it had written it."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import DONE, Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        async def say(self, text):
            pass

    modes.set_consent(Mode.DRIVE, True)

    def eng(goal, replies):
        e = Engine(goal=goal, driver=NoWindow(), planner=ScriptedPlanner(replies), host=Host(), mode=Mode.DRIVE,
                   actor=object())
        e.acted = e._opens = 1  # Word was opened, nothing else
        return e

    e = eng("open a new word document and write a thank-you note", ['done "I wrote it."\n', 'done "It was already there."\n'])
    res = await e.run()
    assert res.outcome == DONE and res.line == "It was already there." and len(e.planner.requests) == 2
    assert "ONLY OPENED" in e.planner.requests[1].history
    e = eng("open a new word document and write a thank-you note", ['done "I wrote it."\n', 'done "x"\n'])
    e.acted, e._read_acts = 2, 1  # Word opened, then a wait for it: still nothing written (live, round 5)
    await e.run()
    assert len(e.planner.requests) == 2
    e = eng("open word", ['done "Word is open."\n'])  # opening was the whole request
    assert (await e.run()).line == "Word is open." and len(e.planner.requests) == 1


async def test_a_done_claiming_writing_with_no_text_put_in_is_questioned_once():
    """Live, 19 Dec (round 6): Word already held a note from an earlier task. Oculiz brought it forward, clicked a
    dialog's OK and said it had written the note. A click is work, so the only-opened check didn't see it."""
    from backend.companion.autopilot.types import CommandKind
    from backend.companion.engine import modes
    from backend.companion.engine.loop import DONE, TEXT_KINDS, WROTE_CLAIM, Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        async def say(self, text):
            pass

    modes.set_consent(Mode.DRIVE, True)

    def eng(goal, replies, text_acts=0):
        e = Engine(goal=goal, driver=NoWindow(), planner=ScriptedPlanner(replies), host=Host(), mode=Mode.DRIVE,
                   actor=object())
        e.acted, e._opens, e._read_acts, e._text_acts = 3, 1, 1, text_acts  # opened, waited, clicked OK
        return e

    e = eng("open a new word document and write a thank-you note to Priya",
            ['done "I opened a new document and wrote the note."\n', 'done "The note was already there."\n'])
    res = await e.run()
    assert res.outcome == DONE and res.line == "The note was already there." and len(e.planner.requests) == 2
    assert "PUT NO TEXT ANYWHERE" in e.planner.requests[1].history
    e = eng("write a thank-you note in word", ['done "I wrote the note."\n'], text_acts=1)  # text went in
    assert (await e.run()).line == "I wrote the note." and len(e.planner.requests) == 1
    e = eng("make the title bold", ['done "I made the title bold."\n'])  # no writing claimed
    assert (await e.run()).line == "I made the title bold." and len(e.planner.requests) == 1
    assert CommandKind.TYPE in TEXT_KINDS and CommandKind.KEY in TEXT_KINDS
    for said in ("I wrote it.", "I typed your name.", "I added a note at the end.", "I filled in the form.",
                 "The letter is written."):
        assert WROTE_CLAIM.search(said), said
    for said in ("I opened Word.", "I made it bold.", "I added a slide.", "Saved it to Documents."):
        assert not WROTE_CLAIM.search(said), said


async def test_an_open_request_with_nothing_opened_is_questioned_once():
    """Live, 19 Dec (round 7): "open my EV deck" with the deck open behind Word was answered in words."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import DONE, Engine, asks_to_open
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        async def say(self, text):
            pass

    modes.set_consent(Mode.DRIVE, True)
    e = Engine(goal="open my EV deck", driver=NoWindow(),
               planner=ScriptedPlanner(['done "It is already open in PowerPoint."\n', 'done "It is open."\n']),
               host=Host(), mode=Mode.DRIVE, actor=object())
    res = await e.run()
    assert res.outcome == DONE and len(e.planner.requests) == 2
    assert "NOTHING HAS BEEN OPENED" in e.planner.requests[1].history
    assert asks_to_open("open my EV deck") and asks_to_open("please bring up the budget")
    assert not asks_to_open("show me where the bold button is") and not asks_to_open("open word and write a note")
    assert not asks_to_open("what is open?")


def test_office_lock_files_are_never_search_results(tmp_path):
    from backend.companion import folders
    from backend.companion.platform import files

    (tmp_path / "EV deck test.pptx").write_bytes(b"x")
    (tmp_path / "~$EV deck test.pptx").write_bytes(b"x")
    assert folders.allow(str(tmp_path), always=False, task_id="lock-1")
    got = files.search(str(tmp_path), "lock-1", name="*EV*deck*test*.pptx")
    assert [r["name"] for r in got["entries"]] == ["EV deck test.pptx"]
    folders.forget_task("lock-1")


def test_an_app_that_is_only_minimised_is_already_open(monkeypatch):
    """Live, 19 Dec: Steam was minimised; the window stack leaves minimised windows out, so "open steam" launched it
    again, Steam stayed minimised and the task looked at nothing. A minimised window is open: it is restored."""
    from types import SimpleNamespace

    from backend.companion import platform
    from backend.companion.engine import entry
    from backend.companion.platform import arrange

    shown = []

    class P:
        def windows(self):
            return SimpleNamespace(stack=[])  # nothing of Steam's is on the screen

        def show_window(self, w):
            shown.append(w["hwnd"])
            return True

    monkeypatch.setattr(platform, "get", lambda: P())
    monkeypatch.setattr(arrange, "windows", lambda: [
        {"hwnd": 7, "pid": 70, "process": "steamwebhelper.exe", "app": "steamwebhelper", "title": "Steam",
         "minimized": True},
        {"hwnd": 8, "pid": 80, "process": "notepad.exe", "app": "notepad", "title": "notes - Notepad",
         "minimized": False}])
    turn = SimpleNamespace()
    host = entry.OpenHost(turn, None)
    assert host.use_open("Steam") and shown == [7] and turn.engine_opened_hwnd == 7 and turn.engine_reused
    assert not host.use_open("Spotify") and shown == [7]  # not open at all: launched as before


async def test_an_app_already_open_is_said_to_be_so_and_new_means_making_one():
    """Live, 19 Dec (round 7): Word was open with an unsaved Document1 from an earlier task; "open a new word document
    and write..." brought it forward and the AI took it for the new document."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        async def say(self, text):
            pass

    class Opener:
        reused = True

        async def open_url(self, url, named=False):
            return "ok"

        async def open_app(self, name, named=False):
            return "ok"

    modes.set_consent(Mode.DRIVE, True)
    for goal, new in (("open a new word document and write a note to Priya", True), ("open word and read the page", False)):
        e = Engine(goal=goal, driver=NoWindow(), planner=ScriptedPlanner(['open app "Word"\n', 'done "x"\n', 'done "y"\n',
                                                                          'done "z"\n']),
                   host=Host(), mode=Mode.DRIVE, actor=object(), opener=Opener())
        await e.run()
        later = "\n".join(r.history for r in e.planner.requests[1:])
        assert '"Word" WAS ALREADY OPEN' in later
        assert ("New command" in later) is new


async def test_an_answer_after_files_opened_the_file_is_kept():
    """Live, 19 Dec: "open my sales test spreadsheet and tell me which region sold the most" was answered right after
    Files opened it, and the answer was dropped as if Files had said all there was to say."""
    from backend.companion.engine import modes
    from backend.companion.engine.loop import DONE, Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.nowindow import NoWindow
    from backend.companion.engine.planner import ScriptedPlanner

    class Host:
        async def say(self, text):
            pass

    modes.set_consent(Mode.DRIVE, True)

    def run(goal, reply):
        e = Engine(goal=goal, driver=NoWindow(), planner=ScriptedPlanner([reply]), host=Host(), mode=Mode.DRIVE,
                   actor=object())
        e.acted = e._files_acted = 1  # Files found and opened it
        return e.run()

    res = await run("open my sales test spreadsheet and tell me which region sold the most",
                    'done "East sold the most, with 51,700."\n')
    assert res.outcome == DONE and res.line == "East sold the most, with 51,700."
    res = await run("open my sales test spreadsheet", 'done "I opened Sales test.xlsx."\n')
    assert res.outcome == DONE and not res.line  # Files already said it opened it


def test_some_or_a_bit_of_is_no_part_of_what_to_play():
    """Live, 19 Dec, twice: "some jazz" and "some lofi music" played tracks literally named "Some Jazz"/"Some Lofi"."""
    from backend.companion.engine.instant import Memory, match, play_query

    assert play_query("some lofi music") == "lofi music"
    assert play_query("some jazz") == "jazz"
    assert play_query("a bit of taylor swift") == "taylor swift"
    assert play_query("some songs by adele") == "songs by adele"
    assert play_query("some nights by fun") == "some nights by fun"  # a title, by an artist
    assert play_query("bohemian rhapsody") == "bohemian rhapsody"
    got = match("play some lofi music on spotify", memory=Memory())
    assert got is not None and got.kind == "play" and got.text == "lofi music" and got.site == "spotify"


def test_scrolling_as_people_say_it_out_loud():
    """Live ask, 19 Dec: "I say scroll down, it scrolls; I say continue scrolling, it goes on. Seamless." No AI call."""
    from backend.companion.engine.instant import Memory, match

    m, t = Memory(), [1000.0]

    def say(w, dt=3.0):
        t[0] += dt
        r = match(w, memory=m, now=t[0])
        if r is not None:
            m.note(r, t[0])
        return None if r is None else (r.kind, r.direction, r.count, r.commands[0].key if r.commands else "")

    assert say("scroll down") == ("scroll", "down", 1, "")
    assert say("keep scrolling")[:2] == ("scroll", "down")
    assert say("continue scrolling", 40)[:2] == ("scroll", "down")  # a spoken pause: the direction holds
    assert say("more")[:2] == ("scroll", "down")
    assert say("scroll back up")[:3] == ("scroll", "up", 1)
    assert say("up")[:2] == ("scroll", "up")
    assert say("go down a bit") == ("scroll", "down", 1, "")
    assert say("scroll down a lot")[2] == 5
    assert say("scroll to the top") == ("page", "up", 0, "Home")
    assert say("go to the bottom of the page") == ("page", "down", 0, "End")
    assert match("scroll to the top", memory=Memory()).browser_only  # Home in an editor moves the caret only
    fresh = Memory()
    for w in ("down", "up", "more", "keep going", "go on"):  # by itself it could mean anything
        assert match(w, memory=fresh, now=5000.0) is None, w
    assert say("more", 500) is None  # long after the last scroll
    assert match("go back", memory=Memory()).kind == "browser"


def test_a_question_about_the_screen_reads_the_whole_page_not_just_what_shows(monkeypatch):
    """Live, 19 Dec: a form said what Submit does above the fold; the answer said the screen didn't show it."""
    from backend.companion import platform
    from backend.companion.engine import open_doc

    for q in ("what will happen when i click submit?", "where is the submit button?", "what does this page say about refunds",
              "is it safe to accept these terms?", "summarise this article"):
        assert open_doc.about_screen(q) or open_doc.asks(q), q
    for q in ("open youtube", "click submit", "what's the capital of france", "can you scroll down", "type hello"):
        assert not open_doc.about_screen(q), q

    class P:
        def browser_page(self, window):
            return None

        def document_text(self, window, cap=12000):
            return "Workshop feedback\nWhen you press Submit, your answers are sent to the organisers." + "x" * 20000

    monkeypatch.setattr(platform, "get", lambda: P())
    got = open_doc.read({"hwnd": 5, "title": "Workshop feedback form - Edge"}, "t1", live=True)
    assert got.startswith("Workshop feedback\nWhen you press Submit") and got.endswith("say so)")
    assert len(got) <= open_doc.LIVE_CHARS + 80
    assert open_doc.read({"hwnd": 5, "title": "Workshop feedback form - Edge"}, "t1") == ""  # not a question: no read


async def test_a_plain_scroll_request_ends_after_the_planners_scrolling():
    """Live, 19 Dec: "scroll down a bit more" went to the AI, which scrolled 12 times in 47 s until the limit."""
    from backend.companion.engine import loop as engine_loop
    from backend.companion.engine.loop import DONE, Engine, just_scroll
    from backend.companion.engine import modes
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.test_engine_real_windows import DirectActor, RecHost, mail_driver

    for g in ("scroll down a bit more", "please scroll up", "keep scrolling down slowly", "page down twice"):
        assert just_scroll(g), g
    for g in ("scroll down until you see the prices", "scroll to the bottom", "scroll down and click Apply",
              "go to youtube", "open the downloads page", "move the file to documents"):
        assert not just_scroll(g), g

    modes.set_consent(Mode.DRIVE, True)
    d = mail_driver()
    plan = ScriptedPlanner(["scroll down\nscroll down\n"] * 12)
    res = await Engine(goal="scroll down a bit more", driver=d, planner=plan, host=RecHost(), mode=Mode.DRIVE,
                       actor=DirectActor(d)).run()
    assert res.outcome == DONE and len(plan.requests) == 1  # one reply's scrolling, then done


def test_naming_a_product_names_its_official_addresses_without_using_up_the_site_budget():
    """Live, 19 Dec: "open a new google doc and type ..." planned https://docs.new and was asked "docs.new isn't a site
    you asked for"."""
    from backend.companion.autopilot import scope

    s = scope.build("open a new google doc and type Oculiz test note")
    assert s.has_site("https://docs.new") and s.has_host("https://docs.new")
    assert s.has_site("https://docs.google.com/document/d/1") and s.has_host("https://docs.google.com/document/d/1")
    assert "docs.new" not in s.domains  # the same product: never counted toward the site budget
    s = scope.build("open google sheets, youtube and linkedin")
    assert {"google.com", "youtube.com", "linkedin.com"} <= set(s.domains) and s.room_for("https://sheets.new")
    assert not scope.build("open my docs").has_site("https://docs.google.com")  # "docs" alone is a folder
    assert not scope.build("open a doc").has_site("https://docs.new")


def test_browser_keys_work_in_a_browser_window_whose_page_is_not_read():
    """Live, 19 Dec: on Windows no browser page is read, so "scroll to the top" in Edge went to the AI (20 s)."""
    from backend.companion.autopilot.types import Lane, Observation
    from backend.companion.engine.instant import Memory, bind, match

    obs = Observation(lane=Lane.DESKTOP, controls=(), data_text="", title="Jobs | LinkedIn - Edge", where="",
                      window_id="1", ts=0.0)
    top = match("scroll to the top", memory=Memory())
    assert bind(top, obs) is None  # not a browser: the planner (Home moves an editor's caret)
    assert [c.key for c in bind(top, obs, browser=True)] == ["Home"]
    back = match("go back", memory=Memory())
    assert bind(back, obs, browser=True) is None  # "back" is a web-lane command


def test_the_document_read_whole_is_in_the_prompt_the_model_gets():
    """19 Dec: a reworded label lost its f, and the prompt carried "{req.document...}" instead of the page's words."""
    from backend.companion.autopilot.types import Lane, Observation
    from backend.companion.engine.planner import PlanRequest, build_prompt

    obs = Observation(lane=Lane.DESKTOP, controls=(), data_text="Email", title="Form", where="", window_id="1", ts=0.0)
    text = build_prompt(PlanRequest(goal="what will happen when i click submit?", observation=obs,
                                    document="When you press Submit, your answers are sent to the organisers."))
    assert "your answers are sent to the organisers" in text and "{req.document" not in text and "{FENCE}" not in text


def test_settings_said_as_people_say_them_run_on_this_computer_with_no_model():
    """Live, 19 Dec: "turn wifi back on", "set the brightness back to 100", "extend my displays again" and "turn it off"
    (after night light) went to the AI (2-6 s), and every settings request waited 2-3 s for the model's reading of
    its words; with Wi-Fi off, "turn on wifi" needed the network it was asked to bring back."""
    from backend.companion import scope
    from backend.companion.engine import direct as d

    said = {"turn wifi back on": ("wifi", "on"), "turn bluetooth back on": ("bluetooth", "on"),
            "set the brightness back to 100": ("brightness", "100"), "extend my displays again": ("display", "extend"),
            "set the volume back to 34": ("volume", "34"), "disconnect wifi": ("wifi", "off"),
            "reconnect to wifi": ("wifi", "on"), "connect to the wifi": ("wifi", "on")}
    for words, (name, value) in said.items():
        assert d.match(words) == [d.Call("set", name, value)], words
        assert scope.from_rules(words) == (scope.ScopeRule("setting", name),), words  # known at once: no model call
    assert d.match("go back") is None and scope.from_rules("open wifi settings") is None
    two = scope.from_rules("turn off wifi and turn on bluetooth")
    assert {r.on for r in two} == {"wifi", "bluetooth"}

    d._LAST_TOGGLE[:] = [None, 0.0]
    assert d.match("turn it off") is None  # nothing switched: "it" is for the planner
    d.remember(d.Call("set", "night_shift", "on"), True)
    assert d.match("turn it off") == [d.Call("set", "night_shift", "off")]
    d.remember(d.Call("media", "pause", ""), True)
    assert d.match("turn it off") is None  # the player was last: "it" is no longer the setting
    d._LAST_TOGGLE[:] = [None, 0.0]


def test_wifi_off_asked_for_in_the_users_words_is_the_yes():
    from backend.companion import act, scope

    off = act.Action("setting", {"name": "wifi", "value": "off"})
    assert act.tier_of(off, scope.Scope((scope.ScopeRule("setting", "wifi"),))) != act.IRREVERSIBLE
    assert act.tier_of(off, scope.Scope()) == act.IRREVERSIBLE  # the AI's own idea: it asks
    assert act.tier_of(off, None) == act.IRREVERSIBLE
