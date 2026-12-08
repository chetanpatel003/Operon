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


def test_a_failed_probe_shows_what_each_model_answered(capsys):
    import json

    import files_terminal_eval as E

    class Response:
        status_code = 503
        headers = {}

        def json(self):
            return {"error": {"message": "busy", "code": "busy", "tried": ["gemini-flash-lite=429"]}}

    class Busy:
        kind, eval_headers, answered_by = "", {}, ""

        async def complete(self, *a, **k):
            cause = RuntimeError("503")
            cause.response = Response()
            raise ValueError("Oculiz AI is busy") from cause
            yield ""

    assert E._probe(Busy, {}, "gemini-flash-lite") == 5
    out = json.loads(capsys.readouterr().out)
    assert (out["status"], out["tried"], out["files_pin"]) == (503, ["gemini-flash-lite=429"], "")


def test_the_probe_does_not_retry_by_itself():
    import openai

    import files_terminal_eval as E

    seen: dict = {}

    class Client:
        kind, eval_headers, answered_by = "", {}, "gemini-flash-lite"
        answered_version, files_pin, credits_used = "v", "applied: gemini-flash-lite-latest", 1.0

        async def complete(self, *a, **k):
            seen["retries"] = openai.AsyncOpenAI(api_key="x", base_url="http://127.0.0.1:1").max_retries
            yield "done"

    before = openai.AsyncOpenAI
    assert E._probe(Client, {}, "gemini-flash-lite") == 0
    assert seen == {"retries": 0} and openai.AsyncOpenAI is before
