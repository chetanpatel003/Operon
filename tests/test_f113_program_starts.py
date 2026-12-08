"""F113: every program start goes through the platform layer (platform/proc.py, with terminal/programs.py's names).

tests/terminal_guard.py `direct_starts` reads the backend's code and lists any subprocess / os.system / Popen /
os.startfile / asyncio subprocess call anywhere else, by file and line. 20a1175 had them in office_mac.py
(osascript, open -a), platform/script.py (the script runner) and a dozen other modules."""

from __future__ import annotations

import textwrap

import pytest

from terminal_guard import direct_starts

PLANTED = textwrap.dedent('''\
    import os
    import subprocess
    import subprocess as sp
    from subprocess import Popen as P, check_output
    import asyncio

    proc: subprocess.Popen | None = None   # a type, not a start


    def go():
        subprocess.run(["/usr/bin/osascript", "-e", "x"])
        sp.Popen(["/usr/bin/open", "-a", "Word"])
        P(["python3", "x.py"])
        check_output(["ls"])
        os.system("ls")
        os.startfile("x.txt")
        getattr(os, "startfile")("y")
        asyncio.create_subprocess_exec("ls")
''')


def test_the_backend_starts_programs_only_through_the_platform_layer():
    found = direct_starts()
    assert found == [], "Start programs through backend/companion/platform/proc.py (call, spawn, run, stream, " \
                        "start, startfile):\n" + "\n".join(found)


def test_the_guard_fails_on_a_planted_direct_call_naming_the_file_and_line(tmp_path):
    pkg = tmp_path / "backend" / "sneaky"
    pkg.mkdir(parents=True)
    (pkg / "planted.py").write_text(PLANTED, encoding="utf-8")
    (pkg / "fine.py").write_text("import subprocess\nx = subprocess.PIPE\n", encoding="utf-8")
    found = direct_starts(roots=("backend",), base=tmp_path)
    assert found == [
        "backend/sneaky/planted.py:11: subprocess.run",
        "backend/sneaky/planted.py:12: subprocess.Popen",
        "backend/sneaky/planted.py:13: subprocess.Popen",
        "backend/sneaky/planted.py:14: subprocess.check_output",
        "backend/sneaky/planted.py:15: os.system",
        "backend/sneaky/planted.py:16: os.startfile",
        "backend/sneaky/planted.py:17: getattr(os, 'startfile')",
        "backend/sneaky/planted.py:18: asyncio.create_subprocess_exec",
    ], found


def test_the_platform_layer_itself_is_allowed(tmp_path):
    proc = tmp_path / "backend" / "companion" / "platform" / "proc.py"
    proc.parent.mkdir(parents=True)
    proc.write_text("import subprocess\nsubprocess.run(['x'])\n", encoding="utf-8")
    assert direct_starts(roots=("backend",), base=tmp_path) == []


@pytest.fixture
def through_proc(monkeypatch):
    from backend.companion.platform import proc

    seen: list[tuple[str, list[str]]] = []

    class Done:
        returncode, stdout, stderr = 0, "ok\n", ""

    def call(argv, **kw):
        seen.append(("call", list(argv)))
        return Done()

    def spawn(argv, **kw):
        seen.append(("spawn", list(argv)))
        return Done()

    monkeypatch.setattr(proc, "call", call)
    monkeypatch.setattr(proc, "spawn", spawn)
    return seen


def test_office_on_the_mac_starts_osascript_and_open_through_proc(through_proc, monkeypatch):
    from backend.companion.platform import office_mac

    assert office_mac._run("return 1", "a") == "ok"
    assert through_proc[-1] == ("call", [office_mac.OSASCRIPT, "-e", "return 1", "a"])

    monkeypatch.setattr(office_mac.MacOffice, "installed", lambda self, kind: True)
    monkeypatch.setattr(office_mac.MacOffice, "documents", lambda self: ["/Users/me/Downloads/x.xlsx"])
    mac = office_mac.MacOffice.__new__(office_mac.MacOffice)
    monkeypatch.setattr(office_mac, "same", lambda a, b: True)
    mac.open("/Users/me/Downloads/x.xlsx")
    assert ("call", ["/usr/bin/open", "-a", "Microsoft Excel", "--", "/Users/me/Downloads/x.xlsx"]) in through_proc


def test_the_script_runner_starts_its_process_through_proc(through_proc):
    from backend.companion.platform import script

    script._start(["/x/oculiz-backend", "--run-script", "job.json"], {})
    assert through_proc == [("spawn", ["/x/oculiz-backend", "--run-script", "job.json"])]


@pytest.mark.parametrize("bad", ["ls -la", b"ls", [], None])
def test_proc_takes_an_argument_list_never_a_command_string(bad):
    from backend.companion.platform import proc

    with pytest.raises(ValueError):
        proc.call(bad)
    with pytest.raises(ValueError):
        proc.spawn(bad)


def test_proc_never_runs_a_shell():
    from backend.companion.platform import proc

    with pytest.raises(ValueError):
        proc.call(["ls"], shell=True)
    with pytest.raises(ValueError):
        proc.spawn(["ls"], shell=True)
