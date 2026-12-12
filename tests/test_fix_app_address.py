"""Part F (fix/app-address): `Start-Process "spotify:search:F1 theme"` and `open 'spotify:…'` are app addresses, not app
names. A known web equivalent (sites.py; today Spotify's search, track, album, artist, playlist, show, episode) opens as
its https page; any other scheme is refused with a code line (a custom scheme can start programs); never "isn't
installed". Drive paths (C:\\…) are unaffected. An app that isn't installed but has a site opens on the web."""

from __future__ import annotations

import pytest

from backend.companion import sites
from backend.companion.terminal.parse import parse

H, W = "/Users/demo", "C:\\Users\\demo"


def one(dialect: str, line: str):
    tag = "bash" if dialect == "b" else "powershell"
    rnd = parse(f"```{tag}\n{line}\n```", home=H if dialect == "b" else W, win=dialect == "p", log=False)
    assert len(rnd.commands) == 1, (line, rnd.commands)
    return rnd.commands[0]


SPOTIFY = [
    ("spotify:search:F1 theme", "https://open.spotify.com/search/F1%20theme"),
    ("spotify:track:4uLU6hMCjMI75M1A2tKUQC", "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"),
    ("spotify:album:1DFixLWuPkv3KT3TnV35m3", "https://open.spotify.com/album/1DFixLWuPkv3KT3TnV35m3"),
    ("spotify:artist:0OdUWJ0sBjDrqHygGUXeCF", "https://open.spotify.com/artist/0OdUWJ0sBjDrqHygGUXeCF"),
    ("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M", "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"),
    ("spotify:show:5CfCWKI5pZ28U0uOzXkDHe", "https://open.spotify.com/show/5CfCWKI5pZ28U0uOzXkDHe"),
    ("spotify:episode:512ojhOuo1ktJprKbVcKyQ", "https://open.spotify.com/episode/512ojhOuo1ktJprKbVcKyQ"),
    ("spotify:user:demo:playlist:37i9dQZF1DXcBWIGoYBM5M", "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"),
]


@pytest.mark.parametrize("addr, url", SPOTIFY)
def test_spotify_addresses_open_their_web_page(addr, url):
    assert sites.app_address(addr) == ("spotify", url)


@pytest.mark.parametrize("dialect, line", [
    ("p", 'Start-Process "spotify:search:F1 theme"'), ("p", "Start-Process 'spotify:search:F1 theme'"),
    ("p", 'Start-Process -FilePath "spotify:search:F1 theme"'), ("p", 'start "spotify:search:F1 theme"'),
    ("p", 'Invoke-Item "spotify:search:F1 theme"'),
    ("b", "open 'spotify:search:F1 theme'"), ("b", 'open "spotify:search:F1 theme"'),
    ("b", "open -a Spotify 'spotify:search:F1 theme'"),
])
def test_both_shells_open_the_web_page_for_a_spotify_address(dialect, line):
    c = one(dialect, line)
    assert c.verb == "open_url" and c.args["url"] == "https://open.spotify.com/search/F1%20theme", (line, c)


@pytest.mark.parametrize("dialect, line", [
    ("p", 'Start-Process "zoommtg://zoom.us/join?confno=1"'), ("p", "Start-Process ms-settings:display"),
    ("p", 'Invoke-Item "steam://run/440"'), ("b", "open zoommtg://zoom.us/join"), ("b", "open 'steam://run/440'"),
    ("b", "open x-apple.systempreferences:com.apple.preference.security"),
])
def test_any_other_scheme_is_refused_with_a_code_line(dialect, line):
    c = one(dialect, line)
    assert c.status == "never" and "can start a program" in c.reason and "isn't installed" not in c.reason, (line, c)


@pytest.mark.parametrize("line, verb", [('Start-Process "C:\\Users\\demo\\Music\\song.mp3"', "open"),
                                        ('Start-Process "D:\\x\\report.pdf"', "open"),
                                        ("Start-Process notepad", "launch_app")])
def test_drive_paths_and_app_names_are_unaffected(line, verb):
    assert one("p", line).verb == verb


def test_an_app_with_a_web_version_is_found():
    assert sites.web_for_app("Spotify") == ("Spotify", "https://open.spotify.com")
    assert sites.web_for_app("spotify.exe") == ("Spotify", "https://open.spotify.com")
    assert sites.web_for_app("Calculator") is None


@pytest.mark.parametrize("os_name", ["mac", "win"])
def test_an_app_that_isnt_installed_but_has_a_site_opens_on_the_web(monkeypatch, os_name):
    from backend.companion.platform import apps
    from backend.companion.terminal import run as run_mod

    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: None)
    from types import SimpleNamespace

    o = run_mod.Outcome(cmd=SimpleNamespace(verb="launch_app"))

    class RC:
        pass
    rc = RC()
    rc.os_name = os_name

    class Cmd:
        args = {"app": "Spotify"}
    run_mod._x_launch(Cmd(), rc, o)
    assert [s.op for s in o.steps] == ["open_url"] and o.steps[0].args["url"] == "https://open.spotify.com"
    # F268 (Chetan, 12 Dec 2026): it now asks first, on a card written by code (tests/test_fix_apps_to_files.py)
    assert o.steps[0].card == "Spotify isn't installed as an app. Open open.spotify.com in your browser instead?"


def test_an_app_that_isnt_installed_and_has_no_site_still_says_so(monkeypatch):
    from backend.companion.platform import apps
    from backend.companion.terminal import run as run_mod
    from types import SimpleNamespace

    from backend.companion.platform.files import FilesError

    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: None)

    class RC:
        os_name = "mac"

    class Cmd:
        args = {"app": "Quokkapad"}
    with pytest.raises(FilesError, match="isn't installed"):
        run_mod._x_launch(Cmd(), RC(), run_mod.Outcome(cmd=SimpleNamespace(verb="launch_app")))
