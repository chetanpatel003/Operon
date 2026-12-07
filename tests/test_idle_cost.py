"""F30: scripts/idle_cost.py. A short real run of the two gated states (its
own backend on a free port, a temp data folder, the fake brain, a file for
the microphone), the summary and the limits. The 10-minute runs are by hand
and in .github/workflows/idle-cost.yml (3 minutes)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import psutil
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import idle_cost  # noqa: E402


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    # The backend this starts never downloads a speech model during the suite.
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")


def test_stats():
    assert idle_cost.stats([]) == {"avg": None, "p95": None, "peak": None}
    s = idle_cost.stats([float(i) for i in range(1, 21)])
    assert s == {"avg": 10.5, "p95": 20.0, "peak": 20.0}


def test_the_generated_audio_is_the_same_every_run_and_quiet_or_noisy():
    a, b = idle_cost.make_silence(5), idle_cost.make_silence(5)
    assert np.array_equal(a, b) and float(np.sqrt(np.mean(a ** 2))) < 0.001
    n = idle_cost.make_noise(40)
    assert np.array_equal(n, idle_cost.make_noise(40))
    blocks = n[: n.size // 480 * 480].reshape(-1, 480)
    rms = np.sqrt(np.mean(blocks ** 2, axis=1))
    assert rms.max() > 0.02 and np.median(rms) < 0.01  # mostly hum, with loud moments


def test_own_memory_of_this_process():
    mb, _wakeups = idle_cost.footprint(psutil.Process().pid)
    assert mb > 10e6


def test_a_short_run_of_both_gated_states(tmp_path):
    out = tmp_path / "r.json"
    before = {p.pid for p in psutil.Process().children(recursive=True)}
    code = idle_cost.main(["--state", "off", "--minutes", "0.05", "--interval", "1", "--warmup", "0",
                           "--out", str(out)])
    assert code == 0
    r = json.loads(out.read_text())["states"][0]
    assert r["state"] == "off" and r["wake"]["running"] is False
    assert len(r["samples"]) >= 2 and r["mb"]["peak"] > 20 and r["own_mb"]["peak"] > 0
    code = idle_cost.main(["--state", "silence", "--minutes", "0.05", "--interval", "1", "--warmup", "0",
                           "--out", str(out)])
    r = json.loads(out.read_text())["states"][0]
    assert code == 0 and r["wake"]["running"] is True and r["wake"]["device"] == "test audio file"
    # Everything it started is gone.
    assert {p.pid for p in psutil.Process().children(recursive=True)} <= before


def test_over_a_limit_fails(tmp_path):
    out = tmp_path / "r.json"
    code = idle_cost.main(["--state", "off", "--minutes", "0.03", "--interval", "1", "--warmup", "0",
                           "--max-cpu", "-1", "--max-mb", "1", "--out", str(out)])
    assert code == 1
    failed = json.loads(out.read_text())["failed"]
    assert any("CPU average" in f for f in failed) and any("memory peak" in f for f in failed)
