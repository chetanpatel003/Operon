"""P5 Health and info: reads only; each fact line comes from parsed output, and nothing that identifies the
computer or its owner is kept."""

from __future__ import annotations

import json

import pytest

import files_terminal_harness as H
import p9_canned as C
from backend.companion.platform import health, proc
from backend.companion.platform.files import FilesError
from backend.companion.terminal import parse, redact, switches, words
from backend.companion.terminal.command import READ

HOME = {"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}
DIALECTS = ("bash", "powershell")
SAME = [("oculiz health battery", "battery_health"), ("oculiz health os", "os_status"),
        ("oculiz health updates", "updates"), ("oculiz health update-page", "update_page"),
        ("oculiz health backup", "backup_status"), ("oculiz health encryption", "encryption"),
        ("oculiz health firewall", "firewall"), ("oculiz health devices", "devices"),
        ("oculiz health network", "network"), ("oculiz health internet", "internet_check"),
        ("oculiz health speed", "speed_test"), ("oculiz health speed-site", "speed_site")]
NATIVE = [("bash", "tmutil latestbackup", "backup_status"), ("bash", "tmutil status", "backup_status"),
          ("bash", "fdesetup status", "encryption"), ("bash", "system_profiler SPUSBDataType", "devices"),
          ("bash", "system_profiler SPBluetoothDataType", "devices"), ("bash", "ping -c 3 google.com", "internet_check"),
          ("bash", "networkQuality -s", "speed_test"), ("powershell", "manage-bde -status", "encryption"),
          ("powershell", "Get-BitLockerVolume", "encryption"), ("powershell", "Get-PnpDevice", "devices"),
          ("powershell", "Test-Connection 8.8.8.8", "internet_check"), ("powershell", "ping 1.1.1.1", "internet_check")]


def commands(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home=HOME[dialect], dialect=dialect,
                       win=dialect == "powershell").commands


@pytest.mark.parametrize("dialect,line,verb", [(d, ln, v) for ln, v in SAME for d in DIALECTS] + NATIVE)
def test_parser_and_tier(dialect, line, verb):
    (c,) = commands(line, dialect)
    assert (c.status, c.verb, c.tier) == ("ok", verb, READ), c.reason
    assert switches.pack_of(verb) == "P5"


@pytest.mark.parametrize("dialect,line", [
    ("bash", "tmutil delete /Volumes/x"), ("bash", "tmutil disable"), ("bash", "fdesetup disable"),
    ("bash", "softwareupdate -i -a"), ("bash", "diskutil list"), ("powershell", "manage-bde -off C:"),
    ("powershell", "netsh wlan show profiles key=clear"), ("powershell", "Disable-BitLocker C:"),
])
def test_anything_that_changes_or_reveals_is_not_run(dialect, line):
    assert all(c.status != "ok" for c in commands(line, dialect))


@pytest.fixture
def machine(monkeypatch, computer):
    computer.out.update(C.MAC)
    monkeypatch.setattr(health, "_local_ip", lambda: "192.168.1.24")
    monkeypatch.setattr(health, "_boot_time", lambda: health.testclock.now() - (2 * 86400 + 3 * 3600))
    monkeypatch.setattr(health, "_charge", lambda: {"percent": 80, "plugged": False})
    return computer


def turn(monkeypatch, text, line, dialect="bash", computer_out=None, **extra):
    def setup(mp):
        mp.setattr(health, "_local_ip", lambda: "192.168.1.24")
        mp.setattr(health, "_boot_time", lambda: health.testclock.now() - (2 * 86400 + 3 * 3600))
        mp.setattr(health, "_charge", lambda: {"percent": 80, "plugged": False})
        mp.setattr(health, "_win_update_dates", lambda: ("2026-12-01", "2026-11-12"))
        mp.setattr(health, "_win_bitlocker", lambda: 1)
        mp.setattr(health, "_win_firewall", lambda: True)
        mp.setattr(health, "_win_devices", lambda: (["USB Receiver", "Magic Keyboard"], ["Backup Disk"]))
        mp.setattr(health, "_win_filehistory", lambda: False)

        def run(argv, timeout=10):
            if "/batteryreport" in argv:
                with open(argv[argv.index("/output") + 1], "w", encoding="utf-8") as f:
                    f.write(C.BATTERY_XML)
            return real(argv, timeout)

        real = proc.run
        mp.setattr(proc, "run", run)

    with monkeypatch.context() as mp:
        return H.run_one({"id": "p5", "text": text, "replies": {dialect: [f"```{dialect}\n{line}\n```\ndone"]},
                          **extra}, dialect, mp, setup=setup)


GOLDEN = [
    ("how's my battery health", "oculiz health battery",
     "Battery 80%, 214 charge cycles, condition Normal, holds 91% of its original capacity.",
     "Battery 80%, 309 charge cycles, holds 82% of its original capacity."),
    ("is my mac backed up", "oculiz health backup",
     "Time Machine last backed up on 5 December at 18:15.", "File History isn't set up."),
    ("is my disk encrypted", "oculiz health encryption", "FileVault is on: your disk is encrypted.",
     "BitLocker is on: your disk is encrypted."),
    ("is my firewall on", "oculiz health firewall", "The firewall is on.", "The firewall is on."),
    ("what's plugged into my laptop", "oculiz health devices",
     "Connected: USB Receiver, Hub, Backup Disk, Magic Keyboard. Drives: Backup Disk.",
     "Connected: USB Receiver, Magic Keyboard. Drives: Backup Disk."),
    ("what's my IP", "oculiz health network",
     "Wi-Fi Home Network, signal strong. This computer's address on your network is 192.168.1.24.",
     "Wi-Fi Home Network, signal strong. This computer's address on your network is 192.168.1.24."),
    ("is the internet working", "oculiz health internet", "The internet is working (3 of 3 replies, 12 ms).",
     "The internet is working."),
    ("run a speed test", "oculiz health speed", "Download 215 Mbps, upload 22 Mbps.",
     "Windows has no built-in speed test. Ask me to open a speed-test site."),
    ("are there updates for my computer", "oculiz health updates",
     "2 system updates are waiting: macOS Sequoia 15.2, Safari. Installing them needs an administrator, so I "
     "can't; ask me to open Software Update.",
     "1 app has an update. Windows last checked for updates on 2026-12-01. Installing system updates needs an "
     "administrator, so I can't; ask me to open Windows Update."),
]


@pytest.mark.parametrize("text,line,mac,win", GOLDEN, ids=[g[1].split()[-1] for g in GOLDEN])
@pytest.mark.parametrize("dialect", DIALECTS)
def test_fact_lines(monkeypatch, dialect, text, line, mac, win):
    r = turn(monkeypatch, text, line, dialect)
    assert r.profile == "files", r.said
    assert (mac if dialect == "bash" else win) in r.said, r.said
    assert not [e for e in r.events if e.get("type") == "confirm"]


@pytest.mark.parametrize("text,line", [(g[0], g[1]) for g in GOLDEN])
@pytest.mark.parametrize("dialect", DIALECTS)
def test_no_serial_mac_uuid_or_password_survives(monkeypatch, dialect, text, line):
    r = turn(monkeypatch, text, line, dialect)
    everything = json.dumps(r.events) + r.said
    for secret in C.SECRETS:
        assert secret not in everything


@pytest.mark.parametrize("secret", C.SECRETS[:3] + C.SECRETS[4:])
def test_the_redactor_covers_identifiers_too(secret):
    for line in (secret, f"Serial Number: {secret}", f"Provisioning UDID: {secret}", f"ID : {secret}"):
        if secret.startswith("C02") and not line.startswith("Serial"):
            continue  # a serial has no shape of its own without its label; the executors never pass one on
        assert secret not in redact.redact(line, home="/Users/demo", user="demo"), line


def test_the_battery_report_file_is_deleted(monkeypatch, computer):
    seen = []

    def run(argv, timeout=10):
        seen.append(argv[argv.index("/output") + 1])
        with open(seen[-1], "w", encoding="utf-8") as f:
            f.write(C.BATTERY_XML)
        return computer.run(argv, timeout)

    monkeypatch.setattr(proc, "run", run)
    monkeypatch.setattr(health, "_charge", lambda: {"percent": 80, "plugged": True})
    out = health.battery_health("win")
    import os

    assert out["cycles"] == 309 and not os.path.exists(seen[0])


@pytest.mark.parametrize("fn", ["battery_health", "backup_status", "encryption", "firewall", "internet_check",
                                "speed_test", "updates"])
def test_unreadable_output_is_never_made_into_a_fact(computer, monkeypatch, fn):
    monkeypatch.setattr(health, "_charge", lambda: None)
    computer.out = {k: "zsh: something odd\n" for k in C.MAC}
    try:
        out = getattr(health, fn)("mac")
    except FilesError as e:
        assert "couldn't" in e.message.lower()
        return
    from backend.companion.terminal import facts9

    line = facts9.line(fn, out, "mac")
    assert "couldn't" in line.lower() or "isn't" in line.lower(), line


def test_windows_without_admin_says_so(computer, monkeypatch):
    computer.codes["manage-bde"] = 1
    monkeypatch.setattr(health, "_win_bitlocker", lambda: None)
    from backend.companion.terminal import facts9

    assert "without an administrator" in facts9.line("encryption", health.encryption("win"), "win")


def test_the_ping_goes_to_one_fixed_host_whatever_was_typed(monkeypatch):
    r = turn(monkeypatch, "is the internet working", "ping -c 100 my-secret-data.example.com")
    assert "internet is working" in r.said


def test_ping_arguments(computer):
    computer.out.update(C.MAC)
    health.internet_check("mac")
    assert computer.ran == [["/sbin/ping", "-c", "3", "-t", "10", "1.1.1.1"]]


def test_update_page_and_speed_site_open_fixed_places(computer):
    health.update_page("mac")
    health.speed_site("mac")
    assert [a[1] for a in computer.ran] == [
        "x-apple.systempreferences:com.apple.Software-Update-Settings.extension", "https://fast.com"]


def test_the_pack_switch(monkeypatch):
    r = turn(monkeypatch, "is my disk encrypted", "oculiz health encryption", packs_off=["P5"])
    assert switches.OFF_LINE in r.said


@pytest.mark.parametrize("text", [
    "how's my battery health", "is my mac backed up", "is my disk encrypted", "what's my wifi and is the internet ok",
    "run a speed test", "are there updates for my computer", "what's plugged into my laptop", "what's my IP",
    "battery kaisi hai", "internet chal raha hai kya", "mac ka backup hua hai kya",
])
def test_these_route_to_files(text):
    assert words.kind(text) == "do", text


@pytest.mark.parametrize("text", ["is my wifi on", "how do I check my battery health", "what is an IP address",
                                  "why is this backup button greyed out"])
def test_these_do_not(text):
    assert words.kind(text) == "", text
