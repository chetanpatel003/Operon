"""P9 Backup and security."""

from __future__ import annotations

import plistlib
import subprocess
import sys
import threading

import pytest

import files_terminal_harness as H
from backend.companion.platform import health, proc, protect
from backend.companion.platform.files import FilesError
from backend.companion.terminal import parse, switches, words
from backend.companion.terminal.command import ASK_FIRST, READ

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

HOME = {"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}
DIALECTS = ("bash", "powershell")
SAME = [("oculiz backup now", "backup_now", ASK_FIRST), ("oculiz scan", "virus_scan", ASK_FIRST),
        ("oculiz suspicious", "suspicious", READ), ("oculiz suspicious ~/Downloads", "suspicious", READ)]


def commands(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home=HOME[dialect], dialect=dialect,
                       win=dialect == "powershell").commands


@pytest.mark.parametrize("dialect,line,verb,tier",
                         [(d, *c) for c in SAME for d in DIALECTS]
                         + [("powershell", "Start-MpScan -ScanType QuickScan", "virus_scan", ASK_FIRST)])
def test_parser_and_tiers(dialect, line, verb, tier):
    (c,) = commands(line, dialect)
    assert (c.status, c.verb, c.tier) == ("ok", verb, tier), c.reason
    assert switches.pack_of(verb) == "P9"


@pytest.mark.parametrize("dialect,line", [
    ("bash", "tmutil startbackup"), ("powershell", "Start-MpScan -ScanType FullScan"),
    ("powershell", "Set-MpPreference -DisableRealtimeMonitoring $true"), ("powershell", "Remove-MpThreat"),
    ("powershell", "Add-MpPreference -ExclusionPath C:\\"), ("bash", "oculiz backup delete"),
])
def test_other_forms_are_not_run(dialect, line):
    assert all(c.status != "ok" for c in commands(line, dialect))


def turn(monkeypatch, text, line, dialect="bash", answers=(), configured=True, scan_code=0, **extra):
    ran: list = []

    def setup(mp):
        mp.setattr(health, "_win_filehistory", lambda: configured)
        run, stream = proc.run, proc.stream

        def record(argv, timeout=10):
            ran.append([str(a) for a in argv])
            if not configured and argv[-1] == "destinationinfo":
                return subprocess.CompletedProcess(argv, 1, "tmutil: No destinations configured.\n", "")
            return run(argv, timeout)

        def scan(argv, **kw):
            ran.append([str(a) for a in argv])
            return subprocess.CompletedProcess(argv, scan_code, "", "")

        mp.setattr(proc, "run", record)
        mp.setattr(proc, "stream", scan)
        mp.setattr(protect, "_where_from", lambda path, os_name: "example.com" if path.endswith(".dmg") else "")

    with monkeypatch.context() as mp:
        r = H.run_one({"id": "p9", "text": text, "replies": {dialect: [f"```{dialect}\n{line}\n```\ndone"]},
                       "answers": list(answers), **extra}, dialect, mp, setup=setup)
    return r, ran


def confirms(r):
    return [e for e in r.events if e.get("type") == "confirm"]


def started(ran):
    return [a for a in ran if a[-1] in ("startbackup", "-backupnow") or "-Scan" in a]


@pytest.mark.parametrize("dialect,what", [("bash", "Time Machine"), ("powershell", "File History")])
def test_backup_now_asks_then_starts(monkeypatch, dialect, what):
    r, ran = turn(monkeypatch, "back up my mac now", "oculiz backup now", dialect, answers=["cancel"])
    assert confirms(r)[0]["summary"] == f"Start a {what} backup now?" and not started(ran)
    r, ran = turn(monkeypatch, "back up my mac now", "oculiz backup now", dialect, answers=["confirm"])
    assert len(started(ran)) == 1 and f"Started a {what} backup." in r.said, r.said


@pytest.mark.parametrize("dialect,what", [("bash", "Time Machine"), ("powershell", "File History")])
def test_backup_not_set_up_says_so_without_a_card(monkeypatch, dialect, what):
    r, ran = turn(monkeypatch, "back up my mac now", "oculiz backup now", dialect, configured=False)
    assert f"{what} isn't set up" in r.said and not confirms(r) and not started(ran)


def test_a_mac_explains_instead_of_scanning(monkeypatch):
    r, ran = turn(monkeypatch, "scan my computer for viruses", "oculiz scan", "bash")
    assert "no built-in" in r.said and not confirms(r) and not started(ran)


@pytest.mark.parametrize("code,line", [(0, "Quick scan finished: no threats found."),
                                       (2, "Quick scan finished and found something.")])
def test_windows_scans_after_a_card(monkeypatch, code, line):
    r, ran = turn(monkeypatch, "scan my computer for viruses", "oculiz scan", "powershell", answers=["confirm"],
                  scan_code=code)
    assert confirms(r)[0]["summary"] == "Run a Windows Defender quick scan now? It can take a few minutes."
    assert started(ran)[0][1:] == ["-Scan", "-ScanType", "1"] and line in r.said, r.said
    assert any(e.get("type") == "progress" and e["title"] == "Scanning your computer" for e in r.events)


def test_stop_during_a_scan(computer):
    def stopped(argv, cancel, on_line):
        raise proc.Stopped([])

    computer.on_stream = stopped
    with pytest.raises(FilesError) as e:
        protect.virus_scan("win", cancel=threading.Event())
    assert e.value.code == "stopped" and "hadn't finished" in e.value.message


@pytest.mark.parametrize("dialect", DIALECTS)
def test_suspicious_lists_and_never_opens(monkeypatch, dialect):
    r, ran = turn(monkeypatch, "anything suspicious in my downloads", "oculiz suspicious", dialect,
                  files={"Downloads/tool.dmg": "x", "Downloads/run.sh": "x"})
    assert "tool.dmg (disk image, from example.com)" in r.said, r.said
    assert "run.sh (script, source unknown)" in r.said and "I didn't open any of them." in r.said
    assert ran == [] and not confirms(r)


def test_nothing_suspicious(tmp_path):
    (tmp_path / "a.pdf").write_text("x")
    from backend.companion.terminal import facts9

    out = protect.suspicious(str(tmp_path), "t1", "mac")
    assert facts9.line("suspicious", out, "mac") == "I didn't find installers, scripts or disk images there."


@pytest.mark.skipif(sys.platform != "darwin", reason="a macOS extended attribute")
def test_the_source_comes_from_the_systems_note(tmp_path):
    f = tmp_path / "a.dmg"
    f.write_text("x")
    note = plistlib.dumps(["https://downloads.example.org/a.dmg?token=secret"], fmt=plistlib.FMT_BINARY)
    subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.metadata:kMDItemWhereFroms", note.hex(), str(f)], check=True)
    assert protect._where_from(str(f), "mac") == "downloads.example.org"  # the site only, never the address


def test_windows_zone_identifier(tmp_path, monkeypatch):
    import builtins
    import io

    real = builtins.open

    def fake(path, *a, **kw):
        if str(path).endswith(":Zone.Identifier"):
            return io.StringIO("[ZoneTransfer]\nZoneId=3\nHostUrl=https://files.example.net/x.exe?k=1\n")
        return real(path, *a, **kw)

    monkeypatch.setattr(builtins, "open", fake)
    assert protect._where_from("C:\\x.exe", "win") == "files.example.net"


def test_the_pack_switch(monkeypatch):
    r, ran = turn(monkeypatch, "back up my mac now", "oculiz backup now", packs_off=["P9"], answers=["confirm"])
    assert switches.OFF_LINE in r.said and not started(ran)


@pytest.mark.parametrize("text", ["back up my mac now", "start a backup", "backup le lo", "scan my computer for viruses",
                                  "virus scan karo", "anything suspicious in my downloads",
                                  "downloads mein kuch suspicious hai kya"])
def test_these_route_to_files(text):
    assert words.kind(text) == "do", text


@pytest.mark.parametrize("text", ["how do I back up my mac", "is this email suspicious", "what is a virus"])
def test_these_do_not(text):
    assert words.kind(text) == "", text
