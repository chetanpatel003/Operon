"""Phase 9: the one place the new executors start programs (platform/proc.py), and the test fences
around the programs it can name."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import pytest

import home_guard
from backend.companion.platform import proc
from backend.companion.platform.files import FilesError
from backend.companion.terminal import programs

REAL_RUN, REAL_STREAM = proc.run, proc.stream  # taken before conftest's per-test fakes

CHILD = """
import signal, sys, time, pathlib
part = pathlib.Path(sys.argv[1]); part.write_text("half")
def stop(*_):
    part.unlink(); sys.exit(130)
signal.signal(signal.SIGINT, stop)
print("==> Downloading", flush=True)
print("==> Pouring", flush=True)
time.sleep(30)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="the Windows interrupt is checked by hand")
def test_stop_interrupts_the_program_and_it_cleans_up(tmp_path):
    part, cancel, seen = tmp_path / "half", threading.Event(), []

    def line(x):
        seen.append(x)
        if "Pouring" in x:
            cancel.set()

    t0 = time.monotonic()
    with pytest.raises(proc.Stopped) as e:
        REAL_STREAM([sys.executable, "-c", CHILD, str(part)], timeout=60, cancel=cancel, on_line=line)
    assert time.monotonic() - t0 < 10
    assert not part.exists()
    assert e.value.lines == ["==> Downloading", "==> Pouring"] == seen


def test_stream_returns_the_output_when_it_finishes():
    r = REAL_STREAM([sys.executable, "-c", "print('a'); print('b')"], timeout=30)
    assert (r.returncode, r.stdout.splitlines()) == (0, ["a", "b"])


def test_a_missing_program_and_a_slow_one_are_plain_errors():
    with pytest.raises(FilesError) as e:
        REAL_RUN(["/nowhere/oculiz-no-such-program"])
    assert e.value.code == "missing"
    with pytest.raises(FilesError) as e:
        REAL_RUN([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.2)
    assert e.value.code == "failed"


@pytest.mark.parametrize("name", ["shutdown", "reboot", "diskutil", "tmutil", "lp", "screencapture", "caffeinate",
                                  "pmset", "system_profiler", "softwareupdate", "ping", "networksetup", "lsof",
                                  "powercfg", "manage-bde", "MpCmdRun.exe", "FhManagew.exe", "networkQuality"])
def test_no_test_can_start_the_real_program(name):
    with home_guard.expect_block() as got:
        subprocess.run([name, "--version"], capture_output=True)
    assert got, name


def test_every_program_has_a_fixed_path():
    for name in programs.MAC:
        assert programs.path(name).startswith("/")
    assert programs.path("ping", win=True) == "ping.exe"


def test_tests_get_the_fake_computer(computer):
    r = proc.run([programs.path("tmutil"), "status"])
    assert r.returncode == 0 and computer.ran == [[programs.path("tmutil"), "status"]]
    assert os.path.basename(computer.ran[0][0]) == "tmutil"
