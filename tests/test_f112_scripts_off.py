"""F112: model-written Python (P11, 595fc06) is off and unreachable until a sandbox design is approved.

The pack is off by default and its switch can't turn it on; the router, the Files prompt and the parser never offer
or accept a script; a request to run a script or Python gets code's line, "Oculiz can't run scripts yet.", and no
process starts. The P11 code stays (tests/test_files_do_everything.py keeps it working behind the switch)."""

from __future__ import annotations

import subprocess

import pytest

from backend.companion.terminal import switches, words
from backend.companion.terminal.packs import p11_scripts
from files_harness import reset
from test_files_do_everything import ASK, FILES, SUMMARY, Run

LINE = "Oculiz can't run scripts yet."


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def run(tmp_path, monkeypatch):
    return Run(tmp_path, monkeypatch)


@pytest.fixture
def started(monkeypatch):
    """Every process anything tries to start during the test (none really starts)."""
    from backend.companion.platform import script

    seen: list = []

    def record(argv, *a, **k):
        seen.append(list(argv) if isinstance(argv, (list, tuple)) else [argv])
        raise AssertionError(f"a process was started: {argv!r}")

    monkeypatch.setattr(script, "_start", lambda argv, env: record(argv))
    monkeypatch.setattr(subprocess, "Popen", record)
    return seen


@pytest.fixture
def switch_forced_on(monkeypatch):
    """The test config forces every pack's switch on, P11 included."""
    monkeypatch.setattr(switches, "off", lambda: set())


def test_the_line_is_code_worded():
    assert p11_scripts.LINE == LINE and not p11_scripts.APPROVED


@pytest.mark.parametrize("dialect", ["powershell", "bash"])
@pytest.mark.parametrize("text", ["run this python: print(1)", "run my backup.sh script",
                                  "use python to total the pnl in the trades csv in my downloads"])
def test_a_run_this_python_request_gives_the_line_and_starts_no_process(run, started, dialect, text):
    r = run(dialect, text, [SUMMARY], answers=["confirm"], files=FILES)
    assert r.said.strip() == LINE, r.said
    assert r.calls == 0, r.calls  # code answers: no model call
    assert not [e for e in r.events if e.get("type") == "confirm"]
    assert started == []
    assert not (run.home / "Downloads" / "PnL by symbol.xlsx").exists()


@pytest.mark.parametrize("dialect", ["powershell", "bash"])
def test_with_the_switch_forced_on_a_python_reply_is_still_refused(run, started, switch_forced_on, dialect):
    """The words don't name Python, so the model answers; its ```python block is refused by code."""
    r = run(dialect, ASK, [SUMMARY], answers=["confirm"], files=FILES)
    assert r.profile == "files", r.profile
    assert r.said.strip() == LINE, r.said
    assert not [e for e in r.events if e.get("type") == "confirm"]
    assert started == []


@pytest.mark.parametrize("text", ["run this python: print(1)", "run this script", "python: print hello"])
def test_with_the_switch_forced_on_the_router_still_never_sends_a_script_request_there(run, started,
                                                                                         switch_forced_on, text):
    r = run("powershell", text, ["```python\nprint('hi')\n```\ndone"], answers=["confirm"])
    assert r.said.strip() == LINE, r.said
    assert r.calls == 0
    assert started == []


@pytest.mark.parametrize("win", [True, False])
@pytest.mark.parametrize("forced", [False, True])
def test_the_translator_never_accepts_a_python_block(win, forced, monkeypatch):
    from backend.companion.terminal.parse import parse

    if forced:
        monkeypatch.setattr(switches, "off", lambda: set())
    rnd = parse("```python\nprint('hi')\n```\ndone", home="/Users/me", win=win)
    assert rnd.runnable == [] and [c.reason for c in rnd.refused] == [LINE]


@pytest.mark.parametrize("dialect", ["bash", "powershell"])
@pytest.mark.parametrize("forced", [False, True])
def test_the_files_prompt_doesnt_mention_p11(dialect, forced, monkeypatch):
    from backend.companion.terminal.prompt import system

    if forced:
        monkeypatch.setattr(switches, "off", lambda: set())
    text = system(dialect, "/Users/me").lower()
    assert "python" not in text and "script (below)" not in text and "p11" not in text
    assert "{scripts}" not in text and "{script_hint}" not in text


def test_the_pack_is_off_by_default_and_its_switch_cant_turn_it_on():
    assert "P11" in switches.off()
    assert switches.set_pack("P11", True) is False
    assert "P11" in switches.off()
    row = next(p for p in switches.listing() if p["id"] == "P11")
    assert row["on"] is False and row["locked"] is True
    assert switches.set_pack("P3", False) and switches.set_pack("P3", True)  # other switches still work


def test_the_runner_itself_starts_nothing(tmp_path, started):
    from backend.companion.platform import script
    from backend.companion.platform.files import FilesError

    with pytest.raises(FilesError) as e:
        script.run("print('hi')", "t1", str(tmp_path))
    assert LINE in str(e.value)
    assert started == []


@pytest.mark.parametrize("text", ["how do I sort a list in python", "what is python", "open the script on my desktop",
                                  "find my python notes", "open the scripts folder"])
def test_questions_and_names_are_left_alone(text):
    assert not words.script_request(text)
    assert words.refusal_line(text) != LINE
