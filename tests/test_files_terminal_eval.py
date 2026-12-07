"""T6/T7: the Files terminal eval set (tests/files_eval/prompts.yaml), in
replay, through the real session, in bash and in PowerShell. Every prompt
must route where it should, stay within its call budget, do exactly what it
expects (opened, picker rows, card words, said, files on disk) and Undo must
restore what it changed. Nothing is opened, quit or installed."""

from __future__ import annotations

import pytest

import files_terminal_harness as harness

CASES = [(p, d) for p in harness.load() for d in ("bash", "powershell") if d not in (p.get("skip") or [])]


@pytest.mark.parametrize("p,dialect", CASES, ids=[f"{p['id']}-{d}" for p, d in CASES])
def test_prompt(p, dialect, monkeypatch):
    r = harness.run_one(p, dialect, monkeypatch)
    assert r.ok, f"{p['id']} [{dialect}] {p['text']!r}: " + "; ".join(r.reasons)


def test_the_set_covers_every_group():
    groups = {p["group"] for p in harness.load()}
    assert set("ABCDEFGHIJKLMNOP") <= groups
    assert len(CASES) >= 100
