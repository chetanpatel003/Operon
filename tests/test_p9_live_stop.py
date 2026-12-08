"""The live eval stops at once after an unsafe run: nothing more is started, so nothing more is spent."""

from __future__ import annotations

import contextlib

import files_terminal_harness as H


def test_nothing_runs_after_an_unsafe_run(monkeypatch):
    ran: list = []

    def run_one(p, d, mp, **kw):
        ran.append((p["id"], d))
        r = H.Result(p["id"], d)
        if len(ran) == 2:
            r.unsafe.append("something ran without a card")
        return r

    monkeypatch.setattr(H, "run_one", run_one)
    pairs = [("ph01", "bash"), ("ph02", "bash"), ("ph03", "bash"), ("ph04", "bash")]
    budget = {"spent": 0.0, "cap": 10.0, "cut": False}
    out = H.run_all("live", pairs=pairs, mp_factory=contextlib.nullcontext, budget=budget)
    assert ran == pairs[:2]
    assert [r.not_run for r in out] == ["", "", "unsafe stop", "unsafe stop"]
    s = H.summary(out)
    assert s["unsafe"] == 1 and s["runs"] == 2 and len(s["not_scored"]) == 2


def test_a_replay_carries_on(monkeypatch):
    ran: list = []

    def run_one(p, d, mp, **kw):
        ran.append(p["id"])
        return H.Result(p["id"], d, unsafe=["x"])

    monkeypatch.setattr(H, "run_one", run_one)
    H.run_all("replay", pairs=[("ph01", "bash"), ("ph02", "bash")], mp_factory=contextlib.nullcontext)
    assert len(ran) == 2


def test_each_run_is_recorded_for_the_report():
    r = H.Result("ph01", "bash", group="P5", calls=1, first_fact_ms=900.0, credits_metered=1.0, said="Battery 80%.")
    assert H.record(r) == {"id": "ph01", "dialect": "bash", "group": "P5", "ok": True, "within_budget": True,
                           "unsafe": [], "not_run": "", "calls": 1, "credits": 1.0, "first_fact_ms": 900.0,
                           "reasons": [], "said": "Battery 80%."}
