"""PR G (feature/app-commands; Chetan, 15 Dec 2026, contract change approved in the builder's session): key
combinations from one table with a tier each, keys and shortcuts in any front app (DesktopDriver), and the front
browser's tabs and windows from Files by the browser's own AppleScript. Fakes only: no real app, key or osascript."""

from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path

import pytest

from backend.companion import act, platform
from backend.companion.autopilot import errors, keys, translator
from backend.companion.autopilot.types import COMBO_UNDO, KEY_COMBOS, KEYS, Command, CommandKind
from tests.test_desktop_driver import Turn as _Turn

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parents[1]


# -- the table -------------------------------------------------------------------------------------------------------------
def test_the_shell_takes_every_combination_in_the_table_and_the_two_key_lists_agree():
    from backend.companion.platform.base import BROWSER_KEYS, is_combo

    rust = (ROOT / "src-tauri" / "src" / "shell_socket.rs").read_text(encoding="utf-8")
    block = rust[rust.index("pub const BROWSER_KEYS"):]
    rows = re.sub(r"//.*", "", block[block.index("= [") + 2: block.index("];") + 1])
    assert sorted(ast.literal_eval(rows)) == sorted(BROWSER_KEYS)
    assert all(is_combo(c) for c in KEY_COMBOS) and set(COMBO_UNDO.values()) <= set(KEY_COMBOS)


@pytest.mark.parametrize("combo", ["cmd+alt+escape", "ctrl+cmd+q", "cmd+shift+q", "cmd+option+esc", "ctrl+alt+delete"])
def test_never_combinations_are_not_keys(combo):
    assert combo not in KEYS
    got = translator.translate(f'key "{combo}"')
    assert not got.ok and got.reason == errors.BAD_ARGUMENT and "only the user" in got.detail


def test_the_tiers():
    assert keys.tier_of("cmd+t") == "safe" and keys.tier_of("cmd+w") == "reversible" and keys.tier_of("cmd+q") == "asks"
    assert keys.undo_of("cmd+w") == "cmd+shift+t" and keys.undo_of("cmd+t") == ""


# -- the rules (keys.check) ----------------------------------------------------------------------------------------------
def _run(key, focus=keys.OTHER, answer=True, unsaved=False):
    asked = []

    async def f():
        return focus

    async def ask(text):
        asked.append(text)
        return answer

    async def uns():
        return unsaved
    why = asyncio.run(keys.check(key, "Keynote", f, ask, uns))
    return why, asked


def test_a_safe_combo_runs_with_no_card():
    assert _run("cmd+t") == ("", [])


@pytest.mark.parametrize("answer,why", [(True, ""), (False, errors.DECLINED)])
def test_an_asks_combo_always_shows_a_code_card(answer, why):
    got, asked = _run("cmd+q", answer=answer)
    assert got == why and asked == ["Quit Keynote?"]


def test_cmd_w_asks_only_with_unsaved_changes():
    assert _run("cmd+w") == ("", [])
    got, asked = _run("cmd+w", unsaved=True, answer=False)
    assert got == errors.DECLINED and asked == ["Close this Keynote window? It has unsaved changes."]


def test_no_combination_with_a_secure_field_focused():
    assert _run("cmd+v", focus=keys.SECURE)[0] == errors.SECURE_FIELD


@pytest.mark.parametrize("focus,why,cards", [(keys.TEXT, errors.NOT_SUPPORTED, 0), (keys.SECURE, errors.SECURE_FIELD, 0),
                                              (keys.OTHER, "", 0), (keys.UNKNOWN, "", 1)])
def test_single_keys_by_focus(focus, why, cards):
    got, asked = _run("k", focus=focus)
    assert got == why and len(asked) == cards


# -- keys in any front app (DesktopDriver) -------------------------------------------------------------------------------
class Turn(_Turn):
    def __init__(self, answer="confirm"):
        super().__init__()
        self.answer = answer

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm" and self.answer:
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], self.answer)


APP = {"hwnd": 31, "pid": 3131, "app": "Keynote", "process": "keynote", "bundle_id": "com.apple.iWork.Keynote",
       "title": "Pitch", "rect": [0, 30, 1400, 900], "layer": 0}


@pytest.fixture
def mac(monkeypatch):
    from tests.test_uix_own_browser import FakeBrowser

    p = FakeBrowser()
    p.front = dict(APP)
    p.focus = {"kind": "button", "name": "Play"}
    p.focused = lambda: p.focus
    prev = platform.install(p)
    yield p
    platform.install(prev)


def _desktop(turn=None):
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    return DesktopDriver(turn or Turn(), dict(APP), poll=False, watch=False)


def presses(p):
    return [i["key"] for i in p.inputs if i.get("what") == "key"]


async def test_a_shortcut_goes_to_the_front_app(mac):
    d = _desktop()
    r = await d.act(Command(CommandKind.KEY, key="cmd+t"))
    assert r.ok and presses(mac) == ["cmd+t"] and mac.inputs[-1]["pid"] == 3131
    await d.close()


FINDER = dict(APP, pid=999, hwnd=99, app="Finder")


@pytest.mark.parametrize("key", ["cmd+t", "Enter", "k", "cmd+q"])
async def test_never_to_an_app_that_isnt_in_front(mac, key):
    """The task's window is asked for first; when another app stays in front, nothing at all reaches the shell and no
    card is shown. off_window, not not_supported: the engine then names the window in the way (_in_the_way)."""
    mac.front, asked = dict(FINDER), []
    mac.show_window = lambda w: asked.append(w["hwnd"]) or True  # it says yes, and Finder is still in front
    t = Turn()
    d = _desktop(t)
    r = await d.act(Command(CommandKind.KEY, key=key))
    assert mac.inputs == [] and asked == [APP["hwnd"]] and t.of("confirm") == []
    assert not r.ok and r.reason == errors.OFF_WINDOW
    await d.close()


async def test_a_key_goes_once_its_app_is_back_in_front(mac):
    mac.front = dict(FINDER)
    mac.show_window = lambda w: setattr(mac, "front", dict(APP)) or True
    d = _desktop()
    r = await d.act(Command(CommandKind.KEY, key="cmd+t"))
    assert r.ok and presses(mac) == ["cmd+t"] and mac.inputs[-1]["pid"] == APP["pid"]
    await d.close()


async def test_a_letter_never_types_into_a_text_field_in_an_app(mac):
    mac.focus = {"kind": "edit", "name": "Notes"}
    d = _desktop()
    r = await d.act(Command(CommandKind.KEY, key="k"))
    assert not r.ok and r.reason == errors.NOT_SUPPORTED and presses(mac) == []
    await d.close()


async def test_an_asks_combo_in_an_app_shows_its_card_first(mac):
    t = Turn(answer="cancel")
    d = _desktop(t)
    r = await d.act(Command(CommandKind.KEY, key="cmd+q"))
    assert not r.ok and r.reason == errors.DECLINED and presses(mac) == []
    assert [c["summary"] for c in t.of("confirm")] == ["Quit Keynote?"]
    await d.close()


async def test_cmd_w_with_unsaved_changes_asks(mac):
    mac.front = dict(APP, title="Pitch — Edited")
    t = Turn(answer="cancel")
    d = _desktop(t)
    r = await d.act(Command(CommandKind.KEY, key="cmd+w"))
    assert not r.ok and presses(mac) == []
    assert t.of("confirm")[0]["summary"] == "Close this Keynote window? It has unsaved changes."
    await d.close()


async def test_a_reversible_combo_keeps_its_undo_and_undo_sends_it(mac, monkeypatch):
    kept = []
    monkeypatch.setattr(act, "_keep_undo", lambda turn, kind, args, what, action: kept.append((kind, args)))
    d = _desktop()
    assert (await d.act(Command(CommandKind.KEY, key="cmd+w"))).ok
    assert kept == [("key", {"key": "cmd+shift+t", "pid": 3131})]

    class Host:
        def input(self, kind, **a):
            return mac.input(kind, **a)
    res = await act.run(d.turn, Host(), act.Action("key", {"key": "cmd+shift+t", "pid": 3131}, undoing=True),
                        "reversible")
    assert res.ok and presses(mac)[-1] == "cmd+shift+t"
    await d.close()


# -- Files: the front browser's tabs -------------------------------------------------------------------------------------
@pytest.fixture
def osa(monkeypatch, mac):
    from backend.companion.platform import proc

    ran = []

    class Out:
        returncode, stdout, stderr = 0, "ok", ""

    def call(argv, **k):
        ran.append(argv)
        return Out()
    monkeypatch.setattr(proc, "call", call)
    return ran


CHROME = {"hwnd": 7, "pid": 70, "app": "Google Chrome", "bundle_id": "com.google.Chrome", "title": "t",
          "rect": [0, 36, 1470, 920], "layer": 0}


@pytest.mark.parametrize("verb,needle", [("close", "close active tab of front window"),
                                         ("new", "make new tab"), ("reload", "reload active tab"),
                                         ("back", "go back active tab"), ("next", "set active tab index"),
                                         ("window_close", "close front window")])
def test_chrome_by_its_own_applescript(mac, osa, verb, needle):
    from backend.companion.platform import browser_tabs

    mac.front = dict(CHROME)
    out = browser_tabs.tab(verb)
    assert osa[-1][:2] == ["/usr/bin/osascript", "-e"] and needle in osa[-1][2] and 'application "Google Chrome"' in osa[-1][2]
    assert out["bundle"] == "com.google.Chrome" and out["verb"] == verb
    assert out["op"] == ("reopen_tab" if verb in ("close", "window_close") else "none")


def test_safari_back_uses_its_key_and_close_its_script(mac, osa):
    from backend.companion.platform import browser_tabs

    mac.front = dict(CHROME, bundle_id="com.apple.Safari", app="Safari")
    browser_tabs.tab("close")
    assert "close current tab of front window" in osa[-1][2]
    browser_tabs.tab("back")
    assert presses(mac)[-1] == "cmd+["


def test_arc_uses_keys(mac, osa):
    from backend.companion.platform import browser_tabs

    mac.front = dict(CHROME, bundle_id="company.thebrowser.Browser", app="Arc")
    browser_tabs.tab("close")
    assert osa == [] and presses(mac) == ["cmd+w"]


def test_goto_by_host_is_checked_and_keeps_the_host_only(mac, osa):
    from backend.companion.platform import browser_tabs
    from backend.companion.platform.files import FilesError

    mac.front = dict(CHROME)
    out = browser_tabs.tab("goto", "youtube.com")
    assert out["host"] == "youtube.com" and '"youtube.com"' in osa[-1][2]
    for bad in ('x" & do shell script "rm', "not a host", "../etc"):
        with pytest.raises(FilesError):
            browser_tabs.tab("goto", bad)


def test_no_browser_in_front_says_so(mac, osa):
    from backend.companion.platform import browser_tabs
    from backend.companion.platform.files import FilesError

    mac.front = dict(APP)
    with pytest.raises(FilesError) as e:
        browser_tabs.tab("close")
    assert e.value.code == "missing" and osa == []


def test_undo_reopens_a_closed_tab(mac, osa):
    from backend.companion.platform import files

    mac.front = dict(CHROME)
    out = files.undo([{"op": "reopen_tab", "bundle": "com.google.Chrome", "pid": 70}], "t1")
    assert out["restored"] == 1 and presses(mac) == ["cmd+shift+t"]


@pytest.mark.parametrize("line,verb", [("oculiz tab close", "tab_close"), ("oculiz tab previous", "tab_prev"),
                                       ("oculiz window close", "window_close"), ("oculiz tab goto 3", "tab_goto"),
                                       ("oculiz tab goto youtube.com", "tab_goto")])
def test_files_reads_the_tab_commands(line, verb, tmp_path):
    from backend.companion.terminal import parse

    rnd = parse.parse(f"```bash\n{line}\n```", home=str(tmp_path), log=False)
    assert rnd.commands and rnd.commands[0].verb == verb, rnd


# -- live, 22 Dec: "Send "hi"?" was confirmed on the engine's card, then the driver's own gate asked again for that Enter --
WA = dict(APP, app="WhatsApp", process="whatsapp", bundle_id="net.whatsapp.WhatsApp", title="WhatsApp")


async def test_the_users_yes_reaches_the_drivers_own_gate(mac):
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    mac.front = dict(WA)
    mac.focus = {"kind": "edit", "name": "Compose message"}
    t = Turn(answer="cancel")
    d = DesktopDriver(t, dict(WA), poll=False, watch=False)
    asked = await d.act(Command(CommandKind.KEY, key="Enter"))
    cards = len(t.of("confirm"))
    cmd = Command(CommandKind.KEY, key="Enter")
    d.confirm_next(cmd)  # the user's yes on the engine's card
    r = await d.act(cmd)
    assert not asked.ok and cards == 1  # nobody said yes: the send card asked (answered Cancel), nothing pressed
    assert r.ok and len(t.of("confirm")) == cards and presses(mac) == ["enter"]  # the confirmed one: no new card
    await d.close()
