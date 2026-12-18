"""The background lane (engine/direct.py): this computer's settings and facts, its windows and its players, done from the
user's words with no model call, no window raised and no mouse or keyboard. Made-up names throughout."""

from __future__ import annotations

import pytest

from backend.companion.engine import direct, instant
from backend.companion.engine.direct import Call, Outcome
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine import modes
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import ScriptedPlanner

ONE = {
    "how much ram is being consumed": Call("info", "ram"),
    "how much space do I have left on my C drive?": Call("info", "disk"),
    "kitna ram use ho raha hai": Call("info", "ram"),
    "what's using the most ram": Call("info", "top_ram"),
    "what's my battery at": Call("info", "battery"),
    "turn dark mode on": Call("set", "dark_mode", "on"),
    "switch to light mode": Call("set", "dark_mode", "off"),
    "increase volume": Call("set", "volume", "up"),
    "increase the volume by 20%": Call("set", "volume", "+20"),
    "set volume to 35": Call("set", "volume", "35"),
    "brightness 60%": Call("set", "brightness", "60"),
    "hey oculiz, can you please mute": Call("set", "mute", "on"),
    "turn on bluetooth": Call("set", "bluetooth", "on"),
    "snap chrome to the left": Call("window", "left", "", "chrome"),
    "snap this window to the right": Call("window", "right"),
    "maximize powerpoint": Call("window", "maximize", "", "powerpoint"),
    "minimise everything": Call("window", "minimize", "", "*"),
    "next song": Call("media", "next"),
    "forward 30 seconds": Call("media", "forward", "30"),
    "skip ahead 1 minute in vlc": Call("media", "forward", "60", "vlc"),
    "rewind 10 seconds": Call("media", "back", "10"),
    "go to 1:20": Call("media", "seek", "80"),
    "pause vlc": Call("media", "pause", "", "vlc"),
    "what's playing": Call("media", ""),
    "play my quarkle playlist": Call("spotify", "playlist", "quarkle"),
    "play my liked songs": Call("spotify", "playlist", "liked songs"),
    "queue lumora dreams": Call("spotify", "queue", "lumora dreams"),
}


@pytest.mark.parametrize("words, call", ONE.items())
def test_one_command(words, call):
    assert direct.match(words) == [call]


def test_several_at_once_all_understood_or_none():
    assert direct.match("turn dark mode on, set brightness to 70 and pause the music") == [
        Call("set", "dark_mode", "on"), Call("set", "brightness", "70"), Call("media", "pause")]
    assert direct.match("snap chrome left and word right") == [
        Call("window", "left", "", "chrome"), Call("window", "right", "app", "word")]
    assert direct.match("mute and reply to Sam") is None  # the planner does all of it


@pytest.mark.parametrize("words", [
    "how much ram do i need for gaming", "what is dark mode", "how do i turn on dark mode", "free up memory",
    "how much space is my downloads folder taking", "go back", "skip", "stop", "next slide", "play lumora dreams",
    "make the title bold and the chart bigger", "send the email to the right person", "turn off the lights",
    "open gmail and summarise the latest email", "set the font size to 20", "write an essay on ram", "restart"])
def test_what_is_not_for_this_lane(words):
    assert direct.match(words) is None


def test_moving_a_thing_in_a_document_never_moves_a_window_by_its_title(monkeypatch):
    """"move the title to the left" names no app: no window whose title has the word "title" is moved; the planner
    decides."""
    from backend.companion.platform import arrange

    moved = []
    monkeypatch.setattr(arrange, "windows", lambda: [{"hwnd": 5, "pid": 6, "process": "quill", "app": "quill",
                                                      "title": "My title page - Quill", "minimized": False}])
    monkeypatch.setattr(arrange, "arrange", lambda w, where: moved.append((w["hwnd"], where)) or True)
    out = direct._run_window(direct.match("move the title to the left")[0])
    assert not out.ok and out.unsure and not moved
    assert direct._run_window(direct.match("snap quill left")[0]).ok and moved == [(5, "left")]


def test_the_planners_line_uses_the_same_grammar():
    assert direct.planner_line('pc "snap Quill left"') == [Call("window", "left", "", "quill")]
    assert direct.planner_line('pc "sell my car"') is None


def test_instant_commands_that_were_there_before_keep_their_lane():
    assert instant.match("pause the music").kind == "media"
    assert instant.match("scroll down").kind == "scroll"
    assert instant.match("set volume to 35").kind == "direct"


# -- in the engine ---------------------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _hands():
    """The user let Oculiz act."""
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


class Host:
    def __init__(self):
        self.said = []

    async def say(self, text):
        self.said.append(text)

    async def ask(self, *a):
        return None


def engine(goal, do, planner=None, **kw):
    inst = instant.match(goal)
    return Engine(goal=goal, driver=NoWindow(), planner=planner or ScriptedPlanner([]), host=Host(), mode=Mode.DRIVE,
                  instant=inst, direct=do, actor=object(), **kw)


async def test_the_words_are_done_with_no_model_call():
    ran, plan = [], ScriptedPlanner([])

    async def do(call, named):
        ran.append((call, named))
        return Outcome(True, f"{call.what} done.")

    res = await engine("dark mode on and volume 30", do, plan).run()
    assert res.outcome == DONE and res.line == "dark_mode done. volume done."
    assert ran == [(Call("set", "dark_mode", "on"), True), (Call("set", "volume", "30"), True)]
    assert not plan.requests and res.looks == 0


async def test_a_failure_is_said_and_a_missing_app_goes_to_the_planner():
    async def no(call, named):
        return Outcome(False, "The volume can't be changed here.")

    res = await engine("set volume to 30", no).run()
    assert (res.outcome, res.line) == (FAILED, "The volume can't be changed here.")

    async def unsure(call, named):
        return Outcome(False, "I don't see quill open.", unsure=True)

    plan = ScriptedPlanner(['done "Open Quill first."\n'])
    res = await engine("snap quill left", unsure, plan).run()
    assert plan.requests and res.line == "Open Quill first."


async def test_the_planners_pc_line_runs_and_what_happened_is_said():
    async def do(call, named):
        assert named is False  # the planner's words, not the user's
        return Outcome(True, "Volume is at 20%.")

    plan = ScriptedPlanner(['pc "volume 20"\ndone "ok"\n'])
    res = await engine("make this a lot calmer for my ears", do, plan).run()
    assert (res.outcome, res.line) == (DONE, "Volume is at 20%.")


async def test_a_song_on_spotify_plays_in_the_background(monkeypatch):
    from backend.companion.platform import spotify

    monkeypatch.setattr(spotify, "available", lambda: True)

    async def do(call, named):
        assert call == Call("spotify", "track", "lumora dreams")
        return Outcome(True, "Playing Lumora Dreams on Spotify.")

    class Player:
        async def find(self, *a, **k):
            raise AssertionError("no paid lookup when the Spotify app can do it")

    res = await engine("play lumora dreams on spotify", do, player=Player()).run()
    assert (res.outcome, res.line) == (DONE, "Playing Lumora Dreams on Spotify.")


def test_spotify_takes_only_spotify_addresses_and_the_closest_name():
    from backend.companion.platform import spotify

    items = [{"uri": "spotify:track:aaa", "name": "Lumora Nights", "artists": ["Vell"]},
             {"uri": "spotify:track:bbb", "name": "Lumora Dreams", "artists": ["Vell"]},
             {"uri": "https://example.com", "name": "Lumora Dreams", "artists": []}]
    assert spotify.best("lumora dreams by vell", items)["uri"] == "spotify:track:bbb"
    assert spotify.best("zzz qqq", items) is None
    with pytest.raises(spotify.SpotifyError):
        spotify._run("play", "spotify:../../x")
