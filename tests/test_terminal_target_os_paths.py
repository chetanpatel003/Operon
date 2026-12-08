"""F87: the macOS rules joined ~/.Trash and ~/Library/Caches with the separator of the computer running them, so on a
Windows host they became /Users/demo\\.Trash and were never recognised: `rm -rf ~/.Trash/*` was an ordinary
trash, `mv /Applications/Slack.app ~/.Trash` a change in a system folder, and a download into
C:/.../Downloads with a Windows-form home was refused. These run on any host and pass only when the rules use
the separator of the system they are for."""

from __future__ import annotations

import pytest

from backend.companion.terminal import tiers
from backend.companion.terminal.parse import parse

MAC_HOME = "/Users/demo"


def bash(line: str, home: str = MAC_HOME):
    rnd = parse(f"```bash\n{line}\n```", home=home, win=False, log=False)
    assert len(rnd.commands) == 1, rnd.commands
    return rnd.commands[0]


def test_join_uses_the_target_systems_separator():
    assert tiers._join(tiers.ctx_for("bash", MAC_HOME, False), MAC_HOME, ".Trash") == "/Users/demo/.Trash"
    assert tiers._join(tiers.ctx_for("powershell", "C:\\Users\\demo", True), "C:\\Users\\demo", "x") == "C:\\Users\\demo\\x"


@pytest.mark.parametrize("line,want", [
    ("rm -rf ~/.Trash/*", "empty_system_trash"),
    ("mv ~/Desktop/old.txt ~/.Trash/", "trash"),
    ("mv /Applications/Slack.app ~/.Trash", "uninstall_app"),
    ("rm -rf ~/Library/Caches/*", "caches_clear"),
])
def test_mac_places_are_recognised_on_any_host(line, want):
    c = bash(line)
    assert c.status == "ok", (c.reason, c.detail)
    assert c.verb == want


def test_a_download_into_downloads_with_a_windows_form_home_is_allowed():
    """The eval's bash runs on Windows: home C:\\...\\home, the script writes C:/.../home/Downloads/a.pdf."""
    home = "C:\\Users\\demo\\home"
    c = bash("curl -L -o C:/Users/demo/home/Downloads/a.pdf https://example.com/a.pdf", home=home)
    assert c.status == "ok", (c.reason, c.detail)
    assert c.verb == "download" and c.args["name"] == "a.pdf"
    out = bash("curl -L -o C:/Users/demo/home/Desktop/a.pdf https://example.com/a.pdf", home=home)
    assert out.status != "ok" and "Downloads folder only" in (out.reason + " " + str(out.detail))


def test_mac_download_rules_are_unchanged():
    c = bash("curl -L -o ~/Downloads/a.pdf https://example.com/a.pdf")
    assert c.status == "ok" and c.args["name"] == "a.pdf" and c.args["dest"] == "/Users/demo/Downloads"
    out = bash("curl -L -o ~/Desktop/a.pdf https://example.com/a.pdf")
    assert out.status != "ok"
