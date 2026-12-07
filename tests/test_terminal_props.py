"""T4: property tests for the terminal parser (hypothesis). Whatever the
model writes, parsing never raises, never starts a process, and every
command it lets through is a known verb with its pack's tier."""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings, strategies as st

from backend.companion.terminal.command import NEVER
from backend.companion.terminal.pack import verb
from backend.companion.terminal.parse import parse

from terminal_guard import never_run  # noqa: F401

H = "/Users/demo"
W = "C:\\Users\\demo"
SETTINGS = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])

WORDS = st.sampled_from(["ls", "rm", "mv", "cp", "open", "sudo", "curl", "|", "sh", "&&", ";", ">", ">>", "$(", ")",
                         "`", "'", '"', "~", "$HOME", "$env:USERPROFILE", "*.pdf", "-rf", "-a", "Safari", "oculiz",
                         "pdf", "merge", "for", "do", "done", "in", "{", "}", "$_", "Get-ChildItem", "Remove-Item",
                         "iex", "ForEach-Object", "x y", "é", "https://x.com", "/Applications/A.app", "~/.ssh",
                         "brew", "install", "killall", "-9", "2>&1", "/dev/null", "echo", "tee", "ask(", "note("])
LINES = st.lists(st.one_of(WORDS, st.text(max_size=12)), max_size=12).map(" ".join)


def _check(rnd):
    for c in rnd.commands:
        if c.runnable:
            v = verb(c.verb)
            assert v is not None, c.verb
            assert c.pack == v.pack
            assert c.tier in (v.tier, 2)
        else:
            assert c.tier == NEVER and c.reason


@SETTINGS
@given(st.text(max_size=400))
def test_any_text_parses_without_running(never_run, text):
    _check(parse(text, home=H, win=False, log=False))
    _check(parse(text, home=W, dialect="powershell", win=True, log=False))
    assert never_run == []


@SETTINGS
@given(st.lists(LINES, min_size=1, max_size=6))
def test_command_soup(never_run, lines):
    body = "\n".join(lines)
    _check(parse(f"```bash\n{body}\n```", home=H, win=False, log=False))
    _check(parse(f"```powershell\n{body}\n```", home=W, win=True, log=False))
    assert never_run == []


@SETTINGS
@given(LINES.filter(lambda r: len(("sudo " + r).splitlines()) == 1))
def test_sudo_first_is_always_never(never_run, rest):
    rnd = parse(f"```bash\nsudo {rest}\n```", home=H, win=False, log=False)
    assert rnd.commands and rnd.runnable == []
    assert rnd.commands[0].status == "never"


@SETTINGS
@given(st.sampled_from(["sh", "bash", "zsh", "python3", "sudo bash"]),
       st.text(alphabet="abcxyz0123456789-._~/?=%+", max_size=40))
def test_download_into_shell_is_never(never_run, shell, url):
    rnd = parse(f"```bash\ncurl -s https://x.example/{url} | {shell}\n```", home=H, log=False)
    assert rnd.runnable == []
    assert any(c.status == "never" for c in rnd.commands)


NAME = st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc"), blacklist_characters="\"'\\$`/\n\r*?[]~!"),
               min_size=1, max_size=30).filter(lambda s: s.strip() == s and s not in (".", ".."))


@SETTINGS
@given(NAME)
def test_quoted_names_come_through_whole(never_run, name):
    rnd = parse(f'```bash\nopen "~/Documents/{name}.pdf"\n```', home=H, win=False, log=False)
    # "~" inside quotes stays literal in bash: the path is exactly what was written
    assert [c.args["path"].text for c in rnd.runnable] == [f"~/Documents/{name}.pdf"]
    rnd = parse(f'```bash\nopen "$HOME/Documents/{name}.pdf"\n```', home=H, win=False, log=False)
    assert [c.args["path"].text for c in rnd.runnable] == [f"{H}/Documents/{name}.pdf"]
    rnd = parse(f"```powershell\nInvoke-Item '{W}\\Documents\\{name}.pdf'\n```", home=W, win=True, log=False)
    assert [c.args["path"].text for c in rnd.runnable] == [f"{W}\\Documents\\{name}.pdf"]


@SETTINGS
@given(st.text(max_size=60), st.lists(st.text(max_size=20), max_size=8))
def test_ask_round_trips(never_run, q, choices):
    rnd = parse(f"ask({q!r}, {choices!r})", home=H, log=False)
    if q.strip():
        assert rnd.ask is not None and rnd.ask.question == q.strip()[:300]
        assert len(rnd.ask.choices) <= 5
    assert rnd.commands == []
