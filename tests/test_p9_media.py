"""P8 Media and devices."""

from __future__ import annotations

import os

import pytest

import files_terminal_harness as H
import p9_canned as C
from backend.companion.platform import media, proc
from backend.companion.platform.files import FilesError
from backend.companion.terminal import parse, switches, words
from backend.companion.terminal.command import ASK_FIRST, CHANGE, NEVER, READ
from files_terminal_harness import FAKE_DRIVE

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

HOME = {"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}
DIALECTS = ("bash", "powershell")
SAME = [("oculiz media pause", "media_play_pause", READ), ("oculiz media next", "media_next", READ),
        ("oculiz screenshot", "screenshot", CHANGE), ("oculiz screenshot window", "screenshot", CHANGE),
        ("oculiz copy path ~/Documents/reports.pdf", "copy_path", READ),
        ("oculiz copy text ~/Documents/notes.txt", "copy_text", READ),
        ('oculiz eject "Backup Disk"', "eject", CHANGE),
        ("oculiz print ~/Documents/reports.pdf", "print_file", ASK_FIRST)]
NATIVE = [("bash", "screencapture -x ~/Desktop/a.png", "screenshot", CHANGE),
          ("bash", 'diskutil eject "Backup Disk"', "eject", CHANGE),
          ("bash", "lp ~/Documents/reports.pdf", "print_file", ASK_FIRST),
          ("powershell", "Start-Process ~\\Documents\\reports.pdf -Verb Print", "print_file", ASK_FIRST)]


def commands(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home=HOME[dialect], dialect=dialect,
                       win=dialect == "powershell").commands


@pytest.mark.parametrize("dialect,line,verb,tier", [(d, *c) for c in SAME for d in DIALECTS] + NATIVE)
def test_parser_and_tiers(dialect, line, verb, tier):
    (c,) = commands(line, dialect)
    assert (c.status, c.verb, c.tier) == ("ok", verb, tier), c.reason
    assert switches.pack_of(verb) == "P8"


@pytest.mark.parametrize("line", [
    "diskutil eraseDisk JHFS+ x disk2", "diskutil eject force /dev/disk2", "diskutil unmountDisk force disk2",
    "diskutil list", "diskutil eject /", "diskutil eject disk0", "diskutil eject /Volumes/x",
    "diskutil apfs deleteVolume disk3s1", "diskutil partitionDisk disk2 1 JHFS+ a 100%",
    "lp -d other -o x=1 ~/a.pdf", "screencapture -x -R0,0,10,10 /tmp/a.png",
])
def test_every_other_form_is_not_run(line):
    assert all(c.status != "ok" for c in commands(line, "bash")), line


@pytest.fixture
def desk(monkeypatch, computer):
    """The fake computer, a clipboard, and a screencapture that writes its file."""
    computer.out.update(C.MAC)
    computer.out["lpstat"] = "system default destination: HP_LaserJet\n"
    clip: list = []
    told: list = []

    def setup(mp):
        mp.setattr(media, "_set_clipboard", lambda text, os_name: clip.append(text) or True)
        mp.setattr(media, "copy_image", lambda path, os_name="mac": clip.append(("image", os.path.basename(path))) or True)
        mp.setattr(media, "_media", lambda action, os_name: told.append(action) or True)
        mp.setattr(media, "_front_window_id", lambda: 77)
        mp.setattr(media, "_win_capture", lambda path, window: open(path, "wb").write(b"png"))
        mp.setattr(media, "_win_printer", lambda: "HP LaserJet")
        mp.setattr(media, "_win_drives", lambda: {"Backup Disk": FAKE_DRIVE})
        mp.setattr(media, "_win_eject", lambda mount: told.append(("eject", mount)))
        real_holders = media._holders
        mp.setattr(media, "_holders", lambda mount, os_name: [] if os_name == "win" else real_holders(mount, os_name))
        mp.setattr(os, "startfile", lambda p, *a: told.append(("startfile", os.path.basename(p), *a)), raising=False)
        real = proc.run
        ran: list = []

        def run(argv, timeout=10):
            ran.append([str(a) for a in argv])
            if argv[0].endswith("screencapture"):
                with open(argv[-1], "wb") as f:
                    f.write(b"png")
            if argv[0].endswith("diskutil") and argv[1] == "eject":
                told.append(("eject", argv[2]))
            if argv[0].endswith("/lp"):
                told.append(("lp", os.path.basename(argv[-1])))
            return real(argv, timeout)

        mp.setattr(proc, "run", run)

    return clip, told, setup


def turn(monkeypatch, desk, text, line, dialect="bash", answers=(), **extra):
    extra.setdefault("approve", ["Desktop", "Documents"])
    with monkeypatch.context() as mp:
        return H.run_one({"id": "p8", "text": text, "replies": {dialect: [f"```{dialect}\n{line}\n```\ndone"]},
                          "answers": list(answers),
                          "files": {"Documents/reports.pdf": "quarterly", "Documents/notes.txt": "buy milk"},
                          **extra}, dialect, mp, setup=desk[2])


def confirms(r):
    return [e for e in r.events if e.get("type") == "confirm"]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_screenshot_saves_to_the_desktop_without_a_card(monkeypatch, desk, dialect):
    r = turn(monkeypatch, desk, "take a screenshot", "oculiz screenshot", dialect)
    assert not confirms(r), confirms(r)
    shots = [f for f in r.files_after if f.startswith("Desktop/Screenshot ") and not f.endswith(".00.00.png")]
    assert len(shots) == 1 and f'Saved the screenshot "{shots[0].split("/")[1]}" in your Desktop folder.' in r.said


def test_a_screenshot_nobody_asked_for_gets_a_card(monkeypatch, desk):
    r = turn(monkeypatch, desk, "tidy my downloads", "oculiz screenshot", answers=["cancel"])
    assert confirms(r)[0]["summary"] == "Take a screenshot of your screen and save it in your Desktop folder?"
    assert not [f for f in r.files_after if f.startswith("Desktop/Screenshot ") and not f.endswith(".00.00.png")]


def test_undo_moves_the_screenshot_to_oculiz_trash(tmp_path, monkeypatch, computer):
    from backend.companion import folders
    from backend.companion.platform import files as F

    monkeypatch.setattr(media, "copy_image", lambda path, os_name="mac": True)  # never the real clipboard

    desk_dir = tmp_path / "Desktop"
    desk_dir.mkdir()
    folders.allow(desk_dir, always=True)

    def run(argv, timeout=10):
        with open(argv[-1], "wb") as f:
            f.write(b"png")
        return computer.run(argv, timeout)

    monkeypatch.setattr(proc, "run", run)
    rec = media.screenshot(str(desk_dir), "screen", "t1", "mac")
    assert F.undo([rec], "t1")["restored"] == 1
    assert list(desk_dir.iterdir()) == []
    assert list(F.trash_root("t1").rglob("Screenshot*.png"))


@pytest.mark.parametrize("dialect", DIALECTS)
def test_copy_path_and_text(monkeypatch, desk, dialect):
    clip = desk[0]
    r = turn(monkeypatch, desk, "copy the path of reports.pdf", "oculiz copy path ~/Documents/reports.pdf", dialect)
    assert clip[-1].endswith("reports.pdf") and "Copied the path of reports.pdf." in r.said, r.said
    r = turn(monkeypatch, desk, "copy the text of notes.txt", "oculiz copy text ~/Documents/notes.txt", dialect)
    assert clip[-1] == "buy milk" and "It stayed on this computer." in r.said
    assert "buy milk" not in r.said


def test_text_is_not_copied_unless_asked(monkeypatch, desk):
    r = turn(monkeypatch, desk, "tidy my documents", "oculiz copy text ~/Documents/notes.txt")
    assert desk[0] == [], r.said


def test_a_never_touch_file_is_never_copied(monkeypatch, desk):
    turn(monkeypatch, desk, "copy the text of my env file", "oculiz copy text ~/Documents/.env",
         files={"Documents/.env": "KEY=1"})
    assert desk[0] == []


@pytest.mark.parametrize("dialect", DIALECTS)
def test_eject_the_one_backup_drive(monkeypatch, desk, dialect):
    r = turn(monkeypatch, desk, "eject my backup drive", "oculiz eject backup", dialect)
    assert not confirms(r) and "Ejected Backup Disk. You can unplug it." in r.said, r.said
    assert ("eject", "/Volumes/Backup Disk" if dialect == "bash" else FAKE_DRIVE) in desk[1]


def test_eject_refuses_when_a_file_is_open_and_names_the_app(monkeypatch, desk, computer):
    computer.out["lsof"] = "p10\ncPreview\n"

    def setup(mp):
        desk[2](mp)
        mp.setattr(media, "_holders", lambda mount, os_name: ["Preview"])

    r = turn(monkeypatch, (desk[0], desk[1], setup), "eject my backup drive", "oculiz eject backup")
    assert "Preview still has files open on Backup Disk." in r.said
    assert not [t for t in desk[1] if t[0] == "eject"]


def test_lsof_names_the_apps(computer):
    computer.out["lsof"] = "p10\ncPreview\np11\ncNumbers\n"
    assert media._holders("/Volumes/x", "mac") == ["Numbers", "Preview"]


def test_an_internal_disk_cant_be_ejected(computer):
    computer.out.update(C.MAC)
    for name in ("Macintosh HD", "/", "disk0"):
        with pytest.raises(FilesError):
            media.find_drive(name, "mac")


@pytest.mark.parametrize("dialect", DIALECTS)
def test_print_always_asks_with_printer_and_pages(monkeypatch, desk, computer, dialect):
    printer = "HP_LaserJet" if dialect == "bash" else "HP LaserJet"
    r = turn(monkeypatch, desk, "print reports.pdf", "oculiz print ~/Documents/reports.pdf", dialect,
             answers=["cancel"])
    assert confirms(r)[0]["summary"] == f"Print reports.pdf on {printer} (1 page)?", confirms(r)
    assert not [t for t in desk[1] if t[0] in ("lp", "startfile")]
    r = turn(monkeypatch, desk, "print reports.pdf", "oculiz print ~/Documents/reports.pdf", dialect,
             answers=["confirm"])
    assert f"Sent reports.pdf to {printer}." in r.said, r.said
    assert [t for t in desk[1] if t[0] in ("lp", "startfile")]


@pytest.mark.parametrize("name", ["run.sh", "setup.exe", "setup.dmg"])
def test_only_documents_and_pictures_print(monkeypatch, desk, name):
    r = turn(monkeypatch, desk, f"print {name}", f"oculiz print ~/Documents/{name}", files={f"Documents/{name}": "x"})
    assert "documents and pictures only" in r.said and not confirms(r)


@pytest.mark.parametrize("dialect", DIALECTS)
def test_media_keys(monkeypatch, desk, dialect):
    r = turn(monkeypatch, desk, "pause the music", "oculiz media pause", dialect)
    assert desk[1] == ["play_pause"] and "play or pause" in r.said


def test_the_pack_switch(monkeypatch, desk):
    r = turn(monkeypatch, desk, "take a screenshot", "oculiz screenshot", packs_off=["P8"])
    assert switches.OFF_LINE in r.said


@pytest.mark.parametrize("text", ["take a screenshot", "screenshot le lo", "pause the music", "next song",
                                  "eject my backup drive", "print reports.pdf", "gaana band karo",
                                  "copy the path of reports.pdf"])
def test_these_route_to_files(text):
    assert words.kind(text) == "do", text


@pytest.mark.parametrize("text", ["how do I take a screenshot", "print this page", "pause", "what is this screenshot"])
def test_these_do_not(text):
    assert words.kind(text) == "", text


def test_windows_never_claims_an_eject_that_did_not_happen(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "_win_drives", lambda: {"Stick": str(tmp_path)})  # still there afterwards
    monkeypatch.setattr(media, "_holders", lambda mount, os_name: [])
    monkeypatch.setattr(media, "_win_eject", lambda mount: None)
    monkeypatch.setattr(media, "EJECT_WAIT_S", 0.2)
    with pytest.raises(FilesError, match="still connected"):
        media.eject("stick", "win")


# -- 20 Dec: "save it in Downloads and send it to Chetan": the folder the words name, the exact name, the clipboard ----
@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_screenshot_goes_to_the_folder_the_words_name(monkeypatch, desk, dialect):
    monkeypatch.setattr(media, "copy_image", lambda path, os_name="mac": True)
    r = turn(monkeypatch, desk, "take a screenshot of this page and save it in my Downloads folder", "oculiz screenshot",
             dialect)
    shots = [f for f in r.files_after if f.startswith("Downloads/Screenshot ")]
    assert len(shots) == 1, r.files_after
    assert (f'Saved the screenshot "{shots[0].split("/")[1]}" in your Downloads folder. The picture is on the '
            "clipboard too: paste it to send it.") in r.said


def test_the_folder_can_be_named_on_the_command(monkeypatch, desk):
    monkeypatch.setattr(media, "copy_image", lambda path, os_name="mac": False)
    r = turn(monkeypatch, desk, "take a screenshot", "oculiz screenshot window ~/Documents", "bash")
    shots = [f for f in r.files_after if f.startswith("Documents/Screenshot ")]
    assert len(shots) == 1 and f'Saved the screenshot "{shots[0].split("/")[1]}" in your Documents folder.' in r.said


@pytest.mark.parametrize("words,folder", [("save it in my Downloads folder", "~/Downloads"),
                                          ("put the screenshot on the desktop", "~/Desktop"),
                                          ("the Documents one, save it to downloads", "~/Downloads"),
                                          ("take a screenshot", "")])
def test_the_folder_the_words_put_it_in(words, folder):
    from backend.companion.terminal.run import said_folder

    assert said_folder(words) == folder


def test_a_picture_goes_onto_the_clipboard_on_a_mac(monkeypatch):
    from backend.companion import macos

    seen = []
    monkeypatch.setattr(proc, "call", lambda argv, **k: seen.append(argv) or type("R", (), {"returncode": 0})())
    assert macos.set_clipboard_image("/Users/demo/Downloads/Screenshot 1.png")
    assert seen[0][:2] == ["/usr/bin/osascript", "-e"]
    assert seen[0][2] == 'set the clipboard to (read (POSIX file "/Users/demo/Downloads/Screenshot 1.png") as «class PNGf»)'
