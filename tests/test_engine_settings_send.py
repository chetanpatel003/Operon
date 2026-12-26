"""Settings pages opened or clicked through only when asked for; a message sent on the user's own words, and only when
the screen proves it is that message to that person. Made-up names throughout."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine import asked_send, direct, modes
from backend.companion.engine.asked_send import Message
from backend.companion.engine.direct import Call, Outcome
from backend.companion.engine.instant import Memory, match
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import PlannerError, ScriptedPlanner
from backend.companion.platform import recipes, settings_pages
from tests.engine_fakes import DirectActor, RecHost


@pytest.fixture
def acting():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


# -- changes: in the background, never a page ---------------------------------------------------------------------------------
@pytest.mark.parametrize("words, value", [
    ("use only my monitor as screen", "second_only"), ("monitor only", "second_only"), ("turn off my laptop screen", "second_only"),
    ("use only my laptop screen", "pc_only"), ("turn off the monitor", "pc_only"),
    ("duplicate display", "duplicate"), ("mirror my screen", "duplicate"),
    ("extend display", "extend"), ("use both screens", "extend"), ("set display to extend", "extend")])
def test_which_screens_are_used(words, value):
    assert direct.match(words) == [Call("set", "display", value)]


@pytest.mark.parametrize("words", ["duplicate this slide", "extend the deadline to friday", "duplicate", "use only bullet points",
                                   "open camera", "open storage", "open chrome settings", "open word", "go to google"])
def test_other_things_are_not_settings(words):
    assert direct.match(words) is None


def _record(on: bool) -> bytes:
    head = bytearray(b"CB\x01\x00" + bytes(6) + b"\x10\x20\x30\x40\x05" + bytes(3) + (b"\x15" if on else b"\x13") + bytes(4))
    return bytes(head) + (b"\x10\x00" if on else b"") + b"\xd0\x0a\x02" + bytes(12)


def test_night_light_record_goes_on_and_off_and_back():
    off = _record(False)
    on = recipes.night_light_data(off, "on")
    assert recipes.night_light_data(off) == "off" and recipes.night_light_data(on) == "on"
    again = recipes.night_light_data(on, "off")
    assert len(on) == len(off) + 2 and again[:10] == off[:10] and again[15:] == off[15:]
    assert recipes.night_light_data(on, "on") == on


@pytest.mark.parametrize("data", [b"", b"CB\x01\x00", b"XX\x01\x00" + bytes(40), b"CB\x01\x00" + bytes(40)])
def test_a_night_light_record_it_does_not_know_is_left_alone(data):
    with pytest.raises(recipes.RecipeError):
        recipes.night_light_data(data, "on")


# -- pages: only when asked for ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("words, page", [
    ("open display settings", "display"), ("open personalisation", "personalisation"), ("open wifi", "Wi-Fi"),
    ("go to bluetooth settings", "Bluetooth"), ("open control panel", "Control Panel"), ("open settings", "Settings"),
    ("show me the battery settings", "power")])
def test_a_page_that_is_asked_for(words, page):
    inst = match(words, memory=Memory())
    assert inst.kind == "settings" and inst.text == page


def test_bare_names_mean_a_page_only_inside_settings():
    assert settings_pages.match("go to storage") is None
    assert settings_pages.match("go to storage", inside=True) == "storage"


def _settings_window():
    return FakeDriver([
        Screen("home", [FakeControl("listitem", "System"), FakeControl("listitem", "Accounts")],
               where="Settings", title="Settings", on={"System": "system"}),
        Screen("system", [FakeControl("listitem", "System"), FakeControl("button", "Display Monitors, brightness"),
                          FakeControl("button", "Sound Volume levels")], where="Settings", title="Settings",
               on={"Display Monitors, brightness": "display"}),
        Screen("display", [FakeControl("listitem", "System"), FakeControl("slider", "Brightness")], where="Settings", title="Settings"),
    ], lane=Lane.DESKTOP)


async def test_with_settings_in_front_it_is_clicked_through(acting, monkeypatch):
    opened = []

    async def do(call, named):
        opened.append(call)
        return Outcome(True, "Opened.")

    d = _settings_window()
    d.scope = SimpleNamespace(window={"app": "System Settings"})
    actor = DirectActor(d)
    eng = Engine(goal="go to display settings", driver=d, planner=ScriptedPlanner([], fail=PlannerError("busy")), host=RecHost(), actor=actor, mode=Mode.DRIVE,
                 instant=match("go to display settings", memory=Memory()), direct=do)
    res = await eng.run()
    assert res.outcome == DONE and not opened
    assert [c[0].kind for c in actor.calls] == [CommandKind.CLICK, CommandKind.CLICK]


async def test_a_name_that_is_not_there_opens_by_its_address(acting):
    opened = []

    async def do(call, named):
        opened.append(call)
        return Outcome(True, "Opened display settings.")

    d = FakeDriver([Screen("s", [FakeControl("listitem", "Anzeige")], where="Einstellungen", title="Einstellungen")], lane=Lane.DESKTOP)
    d.scope = SimpleNamespace(window={"app": "System Settings"})
    eng = Engine(goal="go to display settings", driver=d, planner=ScriptedPlanner([], fail=PlannerError("busy")), host=RecHost(), actor=DirectActor(d),
                 mode=Mode.DRIVE, instant=match("go to display settings", memory=Memory()), direct=do)
    res = await eng.run()
    assert res.outcome == DONE and opened == [Call("page", "display")]


# -- sending ---------------------------------------------------------------------------------------------------------------------
def typed(text, name="Type to Tarun Mehra", role="textbox"):
    return asked_send.Typed(text, Control(1, role, name, box=(300, 700, 400, 40)))


def chat(value="hi", box="Type to Tarun Mehra", extra=()):
    return Observation(Lane.DESKTOP, (Control(1, "textbox", box, frozenset({"focused"}), value, (300, 700, 400, 40)),
                                      Control(2, "button", "Send", box=(720, 700, 40, 40)), *extra), where="WhatsApp")


CLICK = Command(CommandKind.CLICK, ref=2)
ASK = "send a hi to tarun on whatsapp"


def _read(obs, text="hi", cmd=CLICK, box="Type to Tarun Mehra"):
    return asked_send.reading(cmd, obs.control(2), obs, typed(text, box))


def test_the_request_is_the_yes():
    msg = _read(chat())
    assert msg == Message("hi", "Tarun Mehra") and asked_send.asked(ASK, msg)
    enter = asked_send.reading(Command(CommandKind.KEY, key="Enter"), None, chat(), typed("hi"))
    assert enter == msg


@pytest.mark.parametrize("words", [
    "send a hi to neha on whatsapp",               # another person's chat is open
    "open whatsapp and find tarun",                # nobody said to send
    "draft a hi to tarun on whatsapp",
    "write hi to tarun but don't send it",
    "send a hello to tarun on whatsapp",           # not the words in the box
    "type hi to tarun and ask me before you send",
])
def test_anything_else_asks(words):
    assert not asked_send.asked(words, _read(chat()))


def test_a_name_inside_the_message_is_not_the_person():
    msg = Message("tell tarun hi", "Tarun Mehra")
    assert not asked_send.asked("send tell tarun hi to neha", msg)


def test_two_people_of_that_name_ask_unless_the_words_tell_them_apart():
    two = frozenset({"tarun mehra yesterday ok see you", "tarun office 10 20 sent"})
    msg = _read(chat())
    assert not asked_send.asked(ASK, msg, two)
    assert asked_send.asked("send a hi to Tarun Mehra on whatsapp", msg, two)


def test_a_box_that_changed_or_an_unknown_chat_asks():
    old = _read(chat(value="hi there old draft"))  # shown on the card as it stands, never the yes
    assert old.text == "hi there old draft" and not old.own and not asked_send.asked("send hi there old draft to tarun mehra", old)
    unknown = _read(chat(box="Type a message"), box="Type a message")
    assert unknown.to == "" and not asked_send.asked(ASK, unknown)


def test_only_a_send_is_covered():
    obs = chat()
    for name in ("Pay", "Delete chat", "Send payment", "Send money"):
        assert asked_send.reading(CLICK, Control(2, "button", name), obs, typed("hi")) is None


def _whatsapp(box_name):
    return FakeDriver([Screen("s", [
        FakeControl("textbox", box_name, state=frozenset({"focused"}), box=(300, 700, 400, 40)),
        FakeControl("button", "Send", box=(720, 700, 40, 40))], where="WhatsApp", title="WhatsApp")], lane=Lane.DESKTOP)


@pytest.mark.parametrize("box, person", [("Type to Tarun Mehra", "Tarun Mehra"), ("Type to Neha Rao", "Neha Rao")])
async def test_through_the_engine(acting, box, person):
    """23 Dec: the one card is at Send, even when the request named the message and the person; it says what goes
    and to whom (the chat that is really open)."""
    d, host = _whatsapp(box), RecHost()
    actor = DirectActor(d)
    await Engine(goal=ASK, driver=d, planner=ScriptedPlanner(['type @1 "hi"\nclick @2\n', 'done "Sent"\n']), host=host,
                 actor=actor, mode=Mode.DRIVE).run()
    assert host.cards == [f'Send "hi" to {person}?']


# -- the spelling and the place of things, as this Windows and WhatsApp show them --------------------------------------------
def test_british_names_and_control_panel_links():
    rail = [Control(1, "listitem", "Personalisation"), Control(2, "listitem", "Bluetooth & devices")]
    assert settings_pages.on_screen(rail, "Personalization").ref == 1
    links = [Control(1, "link", "Network and Internet"), Control(2, "link", "Hardware and Sound"), Control(3, "button", "Sound")]
    assert settings_pages.on_screen(links, "Sound", loose=True).ref == 2
    assert settings_pages.is_settings({"process": "explorer.exe", "title": "Network and Internet"}) == "control"
    assert settings_pages.is_settings({"process": "explorer.exe", "title": "Downloads"}) == ""


def _plain(header, sender=""):
    extra = [Control(3, "button", header, box=(420, 40, 200, 30)), Control(4, "button", "Minimise", box=(900, 0, 40, 30))]
    if sender:
        extra.append(Control(5, "text", sender, box=(440, 300, 100, 20)))
    return chat(box="Type a message", extra=extra)


def test_the_header_proves_who_when_the_box_does_not():
    offered = frozenset({"tarun mehra yesterday ok"})
    read = lambda obs: asked_send.reading(CLICK, obs.control(2), obs, typed("hi", "Type a message"), offered)
    assert read(_plain("Tarun Mehra")).to == "Tarun Mehra"
    assert read(_plain("Weekend plans", sender="Tarun Mehra")).to == ""  # a group he wrote in: the card asks


def test_a_page_and_a_change_together_and_page_down_stays_a_key():
    got = match("open the settings and turn on dark mode", memory=Memory())
    assert got.kind == "direct" and got.commands == (Call("page", "Settings"), Call("set", "dark_mode", "on"))
    assert match("page down", memory=Memory()).commands[0].key == "PageDown"


# -- one request, one undo; a song on its own has a next ----------------------------------------------------------------------
def test_the_settings_of_one_request_are_undone_together():
    from backend.companion.tasks import Store, Undo

    st = Store()
    for what, turn in (("dark mode", "t1"), ("the volume", "t2"), ("the sound's mute", "t2"), ("brightness", "t2")):
        st.push_undo(Undo("setting", {}, what, turn=turn))
    last = st.pop_undo()
    assert [u.what for u in st.same_request(last)] == ["the sound's mute", "the volume"]


@pytest.mark.parametrize("after, radio", [(["spotify:track:AA"] * 3, True), ([], True), (["spotify:track:BB"], False)])
def test_next_after_a_song_played_alone_is_its_radio(monkeypatch, after, radio):
    from backend.companion.platform import spotify

    ran = []
    monkeypatch.setattr(spotify, "_json", lambda *a: {"currently_playing": {"uri": "spotify:track:AA"},
                                                      "next_tracks": [{"uri": u} for u in after]})
    monkeypatch.setattr(spotify, "_call", lambda *a, **k: (ran.append(a), (0, ""))[1])
    assert spotify.radio_next() is radio
    assert ran == ([("play", "spotify:station:track:AA")] if radio else [])


# -- as the real WhatsApp shows it (live, 18 Dec) -----------------------------------------------------------------------------
def test_the_box_loses_its_name_once_there_is_text_in_it():
    msg = _read(chat(box=""), box="Type a message to Tarun Mehra")
    assert msg == Message("hi", "Tarun Mehra") and asked_send.asked(ASK, msg)


def test_rows_carry_the_time_and_the_last_message():
    rows = Observation(Lane.DESKTOP, (Control(1, "dataitem", "Tarun Mehra Yesterday Prompt de diya hai"), Control(2, "dataitem", "Tarun Mehra Yesterday"),
                                      Control(3, "dataitem", "Weekend Bros 16:11 Tarun Mehra is also in this group")))
    got = frozenset(asked_send.people(rows, ASK))
    assert got == {"tarun mehra yesterday prompt de diya hai", "tarun mehra yesterday"}
    assert asked_send.asked(ASK, Message("hi", "Tarun Mehra"), got)
    assert not asked_send.asked(ASK, Message("hi", "Tarun's birthday"), got)


def test_enter_in_a_search_box_searches():
    enter = Command(CommandKind.KEY, key="Enter")
    assert asked_send.searches(enter, typed("Tarun", "Search or start a new chat"))
    assert not asked_send.searches(enter, typed("hi")) and not asked_send.searches(enter, None)


@pytest.mark.parametrize("words, app", [
    ("send a hi to tarun on whatsapp", "WhatsApp"), ("whatsapp tarun saying I'm late", "WhatsApp"),
    ("message neha on slack saying hello", "Slack"), ("open the chat with Tarun in telegram", "Telegram"),
    ("how do I mute someone on whatsapp", None), ("what is slack", None), ("tell me the latest on whatsapp", None),
    ("send hi to tarun on whatsapp web in my browser", None), ("play a song on spotify", None), ("put the totals in a table", None)])
def test_the_app_that_is_named(words, app):
    from backend.companion import sites

    got = sites.service_named(words)
    assert (got and got[0]) == app
    if app == "WhatsApp":
        assert got[1] == "https://web.whatsapp.com"


@pytest.mark.parametrize("here, opened", [(True, ("app", "WhatsApp")), (False, ("url", "https://web.whatsapp.com"))])
async def test_the_app_opens_first_or_its_site_in_the_browser(acting, monkeypatch, here, opened):
    from backend.companion.engine import loop

    did = []

    class Opener:
        async def open_app(self, name, named=False):
            did.append(("app", name))
            return "ok"

        async def open_url(self, url, named=False):
            did.append(("url", url))
            return "ok"

    monkeypatch.setattr(loop, "APP_HERE", lambda name: here)
    d = NoWindow()  # bug 44: with a window in front the planner looks at it first (test_app_first_after_source.py)
    host = RecHost()
    await Engine(goal=ASK, driver=d, planner=ScriptedPlanner(['done "ok"\n']), host=host, actor=DirectActor(d), mode=Mode.DRIVE,
                 opener=Opener()).run()
    assert did == [opened] and not host.cards


# -- the words were in the box already (a request that was stopped, then asked again) ------------------------------------
def test_the_box_beside_the_send_button_is_read():
    msg = asked_send.reading(CLICK, chat().control(2), chat(), None)
    assert msg == Message("hi", "Tarun Mehra") and asked_send.asked(ASK, msg)
    other = chat(value="hi can you lend me money")
    assert not asked_send.asked(ASK, asked_send.reading(CLICK, other.control(2), other, None))
    empty = chat(value="")
    assert asked_send.reading(CLICK, empty.control(2), empty, None) is None
    # Enter with nothing typed this task: the card shows the box's words, and they are never the yes
    enter = asked_send.reading(Command(CommandKind.KEY, key="Enter"), None, chat(), None)
    assert enter is None or not asked_send.asked(ASK, enter)


@pytest.mark.parametrize("words, mode", [("only use the laptop display", "pc_only"), ("just use my monitor", "second_only"),
                                         ("use only my laptop screen", "pc_only"), ("only use this pivot table", None)])
def test_only_and_use_in_either_order(words, mode):
    got = direct.match(words)
    assert (got and [c.value for c in got if c.what == "display"] or [None]) == [mode]


# -- live, 18 Dec: an app that isn't open, a page that opened behind, what was already tried -----------------------------
NOTEPAD = {"hwnd": 9, "pid": 8, "process": "notepad.exe", "app": "notepad", "title": "Untitled - Notepad", "minimized": False}


@pytest.mark.parametrize("words, opened", [("snap notepad left", ["notepad"]), ("open notepad on the left", ["notepad"]),
                                           ("minimize notepad", []), ("put notepad on the left", [])])
async def test_an_app_that_is_not_open_is_opened_then_placed(monkeypatch, words, opened):
    from backend.companion.autopilot.desktop import driver
    from backend.companion.platform import apps, arrange

    wins, did = [], []

    async def launch(turn, host, name, **kw):
        did.append(name)
        wins.append(NOTEPAD)
        return ""

    monkeypatch.setattr(driver, "launch_app", launch)
    monkeypatch.setattr(apps, "find_app", lambda n, *a: "x" if n.lower() == "notepad" else None)
    monkeypatch.setattr(arrange, "windows", lambda: list(wins))
    monkeypatch.setattr(arrange, "arrange", lambda w, where: True)
    monkeypatch.setattr(direct, "_in_a_canvas", lambda: True)
    call = direct.match(words)[0]
    out = await direct.run(call, object(), None)
    assert did == opened and out.ok is bool(opened)
    if words.startswith("put"):  # it may be a thing in a document: the planner decides, and is told how
        assert out.unsure and 'pc "snap Notepad left"' in out.line


def test_a_page_in_a_new_browser_window_behind_is_found():
    from types import SimpleNamespace

    from backend.companion.engine import entry

    claude = {"hwnd": 1, "pid": 2, "app": "claude", "process": "claude.exe", "title": "Claude - new text"}
    edge = {"hwnd": 3, "pid": 4, "app": "msedge", "process": "msedge.exe", "title": "lofi girl - YouTube"}
    t = SimpleNamespace(engine_titles={1: "Claude"})
    assert entry._opened_behind(t, [claude, edge]) is edge  # a new window; another app's new title is not a page
    t.engine_titles[3] = "lofi girl - YouTube"
    assert entry._opened_behind(t, [claude, edge]) is None  # it was like that before


def test_what_song_is_this_needs_no_ai():
    for w in ("what song is this", "what song is on", "what track is that", "what's playing"):
        assert [c.kind for c in direct.match(w)] == ["media"], w


# -- live, 18 Dec: YouTube's results are video links, not "Play ..." buttons (7 s of looking for one) --------------------
def _links(*names):
    from types import SimpleNamespace

    return [SimpleNamespace(ref=i, role="link", name=n, state=()) for i, n in enumerate(names, 1)]


SHAPE = ("Ed Sheeran - Shape of You (Karaoke Version) 4 minutes, 2 seconds", "Ed Sheeran",
         "Ed Sheeran - Shape of You (Official Music Video) 4 minutes, 24 seconds", "Shape of You 3 minutes, 53 seconds")


def test_the_video_asked_for_is_found_among_the_results():
    from backend.companion.engine.loop import video_link, videos

    c = _links(*SHAPE)
    assert len(videos(c)) == 3
    assert video_link(c, "shape of you").ref == 3  # YouTube's order, and not the karaoke one
    assert video_link(c, "shape of you by ed sheeran").ref == 3
    assert video_link(c, "shape of you karaoke").ref == 1  # it was asked for
    assert video_link(c, "perfect") is None


def test_a_channels_name_is_left_to_the_planner():
    from backend.companion.engine.loop import video_link

    c = _links("Lofi Girl", "Mix - Lofi Girl", "Lofi Girl - Snowman (Music Video) 3 minutes, 16 seconds")
    assert video_link(c, "lofi girl") is None


# -- live, 18 Dec: a small Settings window. The page's own title was pressed, and what was further down wasn't found ------
def _ctl(ref, role, name, box):
    from types import SimpleNamespace

    return SimpleNamespace(ref=ref, role=role, name=name, box=box, state=(), secure=False, value=None)


async def test_the_way_to_a_page_skips_its_own_title_and_scrolls():
    from types import SimpleNamespace

    from backend.companion.autopilot.types import CommandKind
    from backend.companion.engine.loop import Engine

    top = [_ctl(1, "button", "Close Settings", (1233, 1, 46, 32)), _ctl(7, "text", "Settings", (739, 17, 351, 16)),
           _ctl(8, "button", "Personalisation", (666, 41, 234, 43))]
    themes = _ctl(9, "button", "Themes Install, create, manage", (680, 300, 500, 60))
    taskbar = _ctl(10, "button", "Taskbar Taskbar behaviours, system pins", (680, 320, 500, 60))
    looks = {"top": top + [themes], "down": top + [taskbar]}
    at, did = ["top"], []
    assert settings_pages.here(looks["top"]) == "Personalisation"
    assert settings_pages.here(top + [_ctl(11, "button", "Taskbar", (901, 45, 96, 37))]) == "Taskbar"

    async def look():
        return SimpleNamespace(controls=looks[at[0]])

    async def command(cmd, t0, **kw):
        did.append(cmd.ref if cmd.kind == CommandKind.CLICK else cmd.kind.value)
        if cmd.kind == CommandKind.SCROLL:
            at[0] = "down"

    me = SimpleNamespace(_look=look, _command=command, stopped=lambda: False,
                         trace=SimpleNamespace(event=lambda *a, **k: None))
    assert await Engine._page_by_clicks(me, SimpleNamespace(path=("Personalisation", "Taskbar")))
    assert did == ["scroll", 10]  # never @8


async def test_the_end_of_a_page_stops_the_scrolling():
    from types import SimpleNamespace

    from backend.companion.engine.loop import Engine

    did = []

    async def look():
        return SimpleNamespace(controls=[_ctl(7, "text", "Settings", (739, 17, 351, 16))])

    async def command(cmd, t0, **kw):
        did.append(cmd.kind.value)

    me = SimpleNamespace(_look=look, _command=command, stopped=lambda: False,
                         trace=SimpleNamespace(event=lambda *a, **k: None))
    assert not await Engine._page_by_clicks(me, SimpleNamespace(path=("Taskbar",)))
    assert did == ["scroll"]


@pytest.mark.parametrize("front, opens", [("claude.exe", True), ("powerpnt.exe", False), ("msedge.exe", False)])
async def test_put_settings_there_opens_it_unless_a_document_is_in_front(monkeypatch, front, opens):
    from backend.companion.autopilot.desktop import driver
    from backend.companion.platform import apps, arrange

    wins = [{"hwnd": 1, "pid": 2, "process": front, "app": front[:-4], "title": "x", "minimized": False}]
    did = []

    async def launch(turn, host, name, **kw):
        did.append(name)
        wins.append(NOTEPAD)
        return ""

    monkeypatch.setattr(driver, "launch_app", launch)
    monkeypatch.setattr(apps, "find_app", lambda n, *a: "x")
    monkeypatch.setattr(arrange, "windows", lambda: list(wins))
    monkeypatch.setattr(arrange, "arrange", lambda w, where: True)
    out = await direct.run(direct.match("put notepad in the top right corner")[0], object(), None)
    assert out.ok is opens and bool(did) is opens
