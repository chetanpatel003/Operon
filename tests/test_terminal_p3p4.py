"""Step h: P3 (apps and processes) and P4 (storage). Every change here asks
first with words written by code; nothing really launches, quits, installs
or changes a default app (tests/conftest.py records instead). Startup items
and caches live in Files' temp home. The OS rules: macOS LaunchAgents only
in ~/Library/LaunchAgents with the updater warning; the macOS Trash is
refused with where to empty it; Windows startup items in HKCU Run and the
Startup folder only."""

from __future__ import annotations

import asyncio
import io
import os

import pytest

from backend.companion import profiles, session
from backend.companion.platform import apps, files as F, system
from backend.companion.terminal import engine, facts
from backend.companion.terminal.parse import parse
from backend.companion.terminal.run import RunCtx, expand
from conftest import OPENED
from files_harness import Cards, Host, Turn, approve, make_tree, quiet, reset, script_model

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def home():
    from backend.companion import terminal

    from pathlib import Path

    h = Path(terminal.home())
    make_tree(h, {"Library/LaunchAgents/com.slack.helper.plist": "<plist/>",
                  "Library/LaunchAgents/com.google.keystone.agent.plist": "<plist/>",
                  "Library/Caches/com.app.one/blob": "x" * 100, "Library/Caches/com.app.two/blob": "y" * 50,
                  "Applications/Tool.app/Contents/Info.plist": "<plist/>",
                  "Downloads/keep.txt": "k", "projects/web/node_modules/a.js": "1", "projects/api/node_modules/b.js": "2"})
    return h


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(apps, "_mac_apps", lambda: {"spotify": "/Applications/Spotify.app",
                                                    "googlechrome": "/Applications/Google Chrome.app"})
    monkeypatch.setattr(apps, "_brew", lambda: "/opt/homebrew/bin/brew")
    monkeypatch.setattr(apps, "_winget", lambda: "winget.exe")


def go(text, home, replies, monkeypatch, cards=("confirm",) * 4, dialect="bash"):
    c = Cards(monkeypatch, answers=list(cards))
    calls = script_model(monkeypatch, replies)
    t = Turn(text, "")
    t.files_home, t.files_dialect = str(home), dialect
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t, t.done(), c


def card_text(t):
    return [e.get("summary") for e in t.of("confirm")]


# -- P3 ---------------------------------------------------------------------------------------------------------------
def test_open_an_app(home, monkeypatch, said, installed):
    t, rec, _ = go("open spotify", home, ["```bash\nopen -a Spotify\n```\ndone"], monkeypatch)
    assert OPENED == [["/usr/bin/open", "-a", "/Applications/Spotify.app"]] and said == ["Opened Spotify."]
    assert t.of("confirm") == []  # tier 1


def test_an_app_that_isnt_installed(home, monkeypatch, said, installed):
    go("open the photo with Photoshop", home, ["```bash\nopen -a Photoshop\n```"], monkeypatch)
    assert said == ["Photoshop isn't installed."] and OPENED == []  # F268: the spec's line (PR A)


@pytest.mark.parametrize("answer", ["confirm", "cancel"])
def test_quit_asks_with_the_unsaved_work_warning(home, monkeypatch, said, installed, answer):
    class App:
        def localizedName(self):
            return "Spotify"
    monkeypatch.setattr(apps, "_mac_running", lambda app: [App()])
    t, rec, _ = go("quit spotify", home, ["```bash\npkill Spotify\n```\ndone"], monkeypatch, cards=[answer])
    assert card_text(t) == ["Quit Spotify? Unsaved work in it may be lost."]
    if answer == "confirm":
        assert said == ["Quit Spotify."] and OPENED[0][0] == "terminate" and OPENED[0][2] == "False"
    else:
        assert OPENED == []


def test_force_quit_says_unsaved_work_will_be_lost(home, monkeypatch, said, installed):
    class App:
        def localizedName(self):
            return "zoom.us"
    monkeypatch.setattr(apps, "_mac_running", lambda app: [App()])
    t, *_ = go("force quit zoom", home, ["```bash\nkillall -9 zoom.us\n```"], monkeypatch)
    assert card_text(t) == ["Force quit zoom.us? Unsaved work in it will be lost."] and OPENED[0][2] == "True"


def test_oculiz_never_quits_itself():
    with pytest.raises(F.FilesError):
        apps.quit("Oculiz")


@pytest.mark.parametrize("dialect,line,argv", [
    ("bash", "brew install --cask vlc", ["/opt/homebrew/bin/brew", "install", "--cask", "vlc"]),
    ("powershell", "winget install VideoLAN.VLC",
     ["winget.exe", "install", "--exact", "--id", "VideoLAN.VLC", "--scope", "user", "--silent",
      "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]),
])
def test_install_asks_then_runs_brew_or_winget(home, monkeypatch, said, installed, computer, dialect, line, argv):
    t, *_ = go("install vlc", home, [f"```{dialect}\n{line}\n```\ndone"], monkeypatch, dialect=dialect)
    tool = "Homebrew" if dialect == "bash" else "winget"
    pkg = "vlc" if dialect == "bash" else "VideoLAN.VLC"
    assert card_text(t) == [f"Install {pkg} with {tool}? It downloads and installs software. You can uninstall it later."]
    assert computer.ran == [argv] and OPENED == [] and said == [f"Installed {pkg} with {tool}."]
    assert "sudo" not in argv and "--scope" in argv if dialect == "powershell" else True  # never UAC, never sudo


def test_update_all(home, monkeypatch, said, installed, computer):
    t, *_ = go("update all my apps", home, ["```bash\nbrew upgrade\n```\ndone"], monkeypatch)
    assert card_text(t) == ["Update your Homebrew apps with Homebrew? It downloads and installs updates."]
    assert computer.ran == [["/opt/homebrew/bin/brew", "upgrade"]]


def test_a_package_name_with_shell_bits_is_refused():
    with pytest.raises(F.FilesError):
        apps.install("vlc; rm -rf ~")


@pytest.mark.mac_only  # a .app in /Applications or ~/Applications; on Windows uninstalling is winget's (uninstall_pkg)
def test_uninstall_only_from_applications(home):
    with pytest.raises(F.FilesError, match="only uninstall apps in your Applications"):
        apps.uninstall_app("/System/Applications/Mail.app", "t1")
    with pytest.raises(F.FilesError):
        apps.uninstall_app(str(home / "Downloads" / "keep.txt"), "t1")


@pytest.mark.mac_only  # a .app in ~/Applications; on Windows uninstalling is winget's (uninstall_pkg)
def test_uninstall_from_user_applications_and_undo(home, monkeypatch):
    out = apps.uninstall_app(str(home / "Applications" / "Tool.app"), "t9")
    assert out["op"] == "app_trash" and not (home / "Applications" / "Tool.app").exists()
    assert F.undo([out], "t9") == {"restored": 1, "skipped": 0} and (home / "Applications" / "Tool.app").exists()


def test_startup_list_and_remove_with_the_updater_warning(home, monkeypatch, said, installed):
    t, *_ = go("what starts when my computer starts", home, ["```bash\noculiz startup list\n```\ndone"], monkeypatch)
    assert said == ["2 things start when you log in: com.google.keystone.agent, com.slack.helper."]
    said.clear()
    t, *_ = go("stop slack from starting at login", home, ["```bash\noculiz startup remove slack\n```\ndone"],
               monkeypatch)
    assert card_text(t) == ["Stop slack from starting when you log in? This may stop that app's "
                            "background updater."]
    assert said == ["com.slack.helper won't start when you log in."]
    assert not (home / "Library/LaunchAgents/com.slack.helper.plist").exists()
    u = session.STATE.tasks.pop_undo()
    assert F.undo(u.args["journal"], u.args["task_id"])["restored"] == 1
    assert (home / "Library/LaunchAgents/com.slack.helper.plist").exists()


def test_startup_never_reaches_system_launch_agents():
    src = open(apps.__file__).read().split('"""', 2)[2]  # the code, not the module's own description
    assert "/Library/LaunchAgents" not in src.replace("~/Library/LaunchAgents", "")
    assert "LaunchDaemons" not in src and "reg.exe" not in src and "HKEY_LOCAL_MACHINE" not in src


def test_default_app_and_undo(home, monkeypatch, said, installed):
    t, *_ = go("make Chrome open my PDFs", home, ["```bash\noculiz default-app pdf Chrome\n```\ndone"], monkeypatch)
    assert card_text(t) == ["Open .pdf files with Google Chrome from now on?"]  # F100: the app's real name
    assert said == ["Files ending .pdf now open with Google Chrome."]
    assert OPENED == [["ls_set", "public.test.pdf", "com.test.app"]]
    u = session.STATE.tasks.pop_undo()
    F.undo(u.args["journal"], u.args["task_id"])
    assert OPENED[-1] == ["ls_set", "public.test.pdf", "com.test.old"]


def test_download_asks_and_lands_in_downloads(home, monkeypatch, said, installed):
    approve(home / "Downloads")

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: R(b"%PDF-1.4 hi"))
    t, *_ = go("download this pdf https://example.com/a.pdf", home,
               [f"```bash\ncurl -L -o {home.as_posix()}/Downloads/a.pdf https://example.com/a.pdf\n```\ndone"],
               monkeypatch)  # / paths: in a bash script a Windows home's backslashes are escapes
    assert card_text(t) == ["Download a.pdf from example.com into your Downloads folder?"]
    assert (home / "Downloads/a.pdf").read_bytes() == b"%PDF-1.4 hi" and said == ["Downloaded a.pdf into Downloads (11 bytes)."]


def test_download_is_https_only(home):
    with pytest.raises(F.FilesError, match="https only"):
        apps.download("http://example.com/a.pdf", str(home / "Downloads"), "a.pdf", "t")


# -- P4 ---------------------------------------------------------------------------------------------------------------
@pytest.mark.mac_only  # ~/Library/Caches; on Windows the caches folder is %LOCALAPPDATA%\Temp (system.cache_roots)
def test_clear_caches_asks_and_undo_puts_them_back(home, monkeypatch, said):
    t, *_ = go("clear my caches", home, ["```bash\nrm -rf ~/Library/Caches/*\n```\ndone"], monkeypatch)
    assert len(card_text(t)) == 1 and card_text(t)[0].startswith("Move 150 bytes of caches (~/Library/Caches) to Oculiz's trash? Apps may be "
                                      "slower the first time.")
    assert os.listdir(home / "Library/Caches") == [] and said == ["Moved 150 bytes of caches to Oculiz's trash."]
    u = session.STATE.tasks.pop_undo()
    assert F.undo(u.args["journal"], u.args["task_id"])["restored"] == 2
    assert sorted(os.listdir(home / "Library/Caches")) == ["com.app.one", "com.app.two"]


def test_caches_only_inside_the_caches_folder(home):
    with pytest.raises(F.FilesError, match="caches folder itself"):
        system.trash_cache(str(home / "Downloads" / "keep.txt"), "t")


def test_mac_trash_is_refused_with_where_to_empty_it(home, monkeypatch, said):
    t, *_ = go("empty the trash", home, ["```bash\nrm -rf ~/.Trash/*\n```"], monkeypatch)
    assert said == ["macOS blocks this; empty it from the Trash in your Dock."] and t.of("confirm") == []
    assert "Full Disk Access" not in open(system.__file__).read()


def test_windows_recycle_bin_card(monkeypatch):
    monkeypatch.setattr(system, "_recycle", lambda: {"bytes": 2_100_000_000, "items": 12})
    rc = RunCtx("t", r"C:\Users\sam", "win")
    c = parse("```powershell\nClear-RecycleBin -Force\n```", home=r"C:\Users\sam", dialect="powershell", win=True).commands[0]
    o = expand(c, rc)
    assert facts.card(o, rc) == ("Empty the Recycle Bin? 2.1 GB (12 items) will be deleted for good. "
                                 "This can't be undone.")


def test_developer_junk_needs_its_folder_and_asks(home, monkeypatch, said):
    t, *_ = go("delete node_modules folders in my projects folder", home,
               ["```bash\nrm -rf ~/projects/*/node_modules\n```\ndone"], monkeypatch,
               cards=["allow_once", "confirm", "confirm"])
    kinds = [e.get("kind") for e in t.of("confirm")]
    assert kinds[0] == "folder"
    assert not (home / "projects/web/node_modules").exists() and not (home / "projects/api/node_modules").exists()
