"""An order to do something reaches the lane that can do it, whatever its subject (no topic list), and what the
acting lane does with an app address or an app that isn't installed is the same on macOS and Windows."""

from __future__ import annotations

import sys

import pytest

from backend.companion import router, sites
from backend.companion.platform import media
from backend.companion.terminal import instant, parse, switches, words


def lane(text, **kw):
    kw.setdefault("voice", True)
    return router.route(router.Request(text=text, **kw))


# -- the router: the shape of the sentence, not its subject ---------------------------------------------------------
ORDERS = [
    # music and video, said many ways (the first group is what a real session asked)
    "Play something else.", "Play my liked songs.", "Play the same song again.", "Forward the music.",
    "I want you to play the red disc on the beat.", "Subscribe to some channel on YouTube.",
    "So switch to the other screen.",
    "Can you pause the video?", "please skip this song", "now mute the laptop", "rewind 10 seconds",
    # subjects nobody listed
    "Play my gym playlist on Gaana.", "Order a pizza from Dominos.", "Book a cab to the airport.",
    "Unsubscribe from the newsletter.", "Buy a phone case.", "Share the trailer on WhatsApp.",
    "Follow Rohit Sharma on Instagram.", "Download the Zoom installer.", "Rename the draft to final.",
    "I want only the second screen. So can you switch the entire display to the second screen?",
]


@pytest.mark.parametrize("text", ORDERS)
def test_an_order_goes_to_the_lane_that_can_act(text):
    r = lane(text)
    assert r.profile == "files", (r.profile, r.rule)


@pytest.mark.parametrize("text", ORDERS)
def test_an_order_is_acted_on_even_just_after_a_look(text):
    assert lane(text, has_history=True, since_look_s=5).profile == "files"


@pytest.mark.parametrize("text", [
    "Write me a poem about rain.", "Explain this error.", "What is the weather today?", "Tell me a joke.",
    "How do I play music on my laptop?", "Click the blue button.", "Scroll down.", "Summarise this page.",
    "What's on my screen?", "Why is my laptop slow?", "Who wrote Hamlet?"])
def test_things_that_are_not_orders_route_as_before(text):
    assert lane(text).rule != "words:command"


@pytest.mark.parametrize("text", [
    "Like this video.", "Send this to Priya.", "Open this.", "Delete that.", "Subscribe to this channel.",
    "Share these photos."])
def test_an_order_that_points_at_the_screen_stays_with_look_and_guide(text):
    assert lane(text).rule != "words:command"


def test_autopilot_takes_a_web_task_first_when_it_is_on():
    assert lane("subscribe to mkbhd on youtube", autopilot=True).profile == "autopilot"
    assert lane("play something else", autopilot=True).profile == "files"  # nothing for it to drive on a website


def test_a_goodbye_is_not_a_screen_question():
    for text in ("It's alright, thanks.", "Okay, it's all right, thanks.", "no worries, thanks"):
        sc = router.shortcut(router.Request(text=text, voice=True))
        assert sc is not None and sc.name == "bye", text


def test_the_verbs_are_a_closed_set_with_no_site_or_product():
    for banned in ("spotify", "youtube", "netflix", "amazon", "flipkart", "myntra"):
        assert banned not in words._CMD.pattern.lower()


# -- the acting lane: addresses and apps that aren't installed --------------------------------------------------------
def parsed(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home={"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}[dialect],
                       dialect=dialect, win=dialect == "powershell").commands


@pytest.mark.parametrize("dialect,line", [
    ("powershell", 'Start-Process "spotify:search:F1 theme"'), ("bash", "open 'spotify:search:F1 theme'")])
def test_an_app_address_opens_the_page_that_does_the_same(dialect, line):
    (c,) = parsed(line, dialect)
    assert (c.status, c.verb) == ("ok", "open_url"), c.reason
    assert str(getattr(c.args["url"], "text", c.args["url"])) == "https://open.spotify.com/search/F1%20theme"


@pytest.mark.parametrize("dialect,line", [
    ("powershell", 'Start-Process "weird-app:do-something"'), ("bash", "open 'weird-app:do-something'")])
def test_an_unknown_address_is_never_run_and_never_called_not_installed(dialect, line):
    (c,) = parsed(line, dialect)
    assert c.status != "ok" and c.verb != "launch_app"
    assert "installed" not in (c.reason or "")


def test_a_drive_path_is_still_a_path():
    (c,) = parsed('Start-Process "C:\\Windows\\notepad.exe"', "powershell")
    assert c.status == "ok" and c.verb in ("launch_app", "launch_app_elsewhere")


def test_address_helpers():
    assert sites.from_uri("spotify:search:F1 theme") == "https://open.spotify.com/search/F1%20theme"
    assert sites.from_uri("spotify:track:4uLU6hMCjMI75M1A2tKUQC").endswith("/track/4uLU6hMCjMI75M1A2tKUQC")
    assert sites.from_uri("javascript:alert(1)") == "" and sites.from_uri("C:\\x") == "" and sites.from_uri("Notepad") == ""
    assert sites.is_address("spotify:search:x") and not sites.is_address("Notepad") and not sites.is_address("C:\\x")
    assert sites.web_equivalent("Netflix")[1].startswith("https://www.netflix.com")
    assert sites.web_equivalent("Spotify")[1] == "https://open.spotify.com"
    assert sites.web_equivalent("Finder") is None


# -- media: the same controls on both systems --------------------------------------------------------------------------
@pytest.mark.parametrize("dialect", ("bash", "powershell"))
@pytest.mark.parametrize("word", ("previous", "prev", "back"))
def test_previous_track_parses_on_both(dialect, word):
    (c,) = parsed(f"oculiz media {word}", dialect)
    assert (c.status, c.verb) == ("ok", "media_previous") and switches.pack_of("media_previous") == "P8"


@pytest.mark.parametrize("text", ["play the previous song", "previous track", "go back a song", "previous"])
def test_previous_is_an_instant_media_ask(text):
    ask = instant.match(text)
    assert ask is not None and (ask.kind, ask.value) == ("media", "previous")


def test_mac_tells_spotify_first_then_music():
    script = media._mac_script("previous")
    assert script.index('"Spotify"') < script.index('"Music"') and "previous track" in script
    assert media._mac_script("play_pause").count("playpause") == 2 and script.endswith('return "closed"')


@pytest.mark.skipif(sys.platform != "win32", reason="Windows message")
def test_windows_sends_the_previous_track_command(monkeypatch):
    import ctypes

    sent = []
    monkeypatch.setattr(ctypes.windll.user32, "GetForegroundWindow", lambda: 1234, raising=False)
    monkeypatch.setattr(ctypes.windll.user32, "SendMessageTimeoutW",
                        lambda hwnd, msg, w, l, flags, timeout, res: sent.append((hwnd, msg, l >> 16)) or 1, raising=False)
    assert media._win_send("previous") is True and sent == [(1234, 0x0319, 12)]
