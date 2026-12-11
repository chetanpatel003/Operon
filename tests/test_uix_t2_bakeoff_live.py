"""UIX-T T2: the bake-off's live plumbing (tests/ui_executor_eval/bakeoff.py --probe and --live), never run here.

The network is blocked (netguard) and the sender is a stub (bakeoff.SENDER_FACTORY): no real call. Each paid mode
refuses without every flag, and with them makes exactly the calls expected; the real sender pins Decide with the
eval-only header on the autopilot_decide kind."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_executor_eval import bakeoff, netguard, runner  # noqa: E402

FLAGS = ["--max-credits", "5", "--accept-estimate", "1", "--i-know-this-costs-credits"]


class Stub:
    def __init__(self):
        self.calls, self.made, self.reply, self.answered_by = [], [], 'done "x"', {}

    def __iter__(self):  # `calls, made = stub`
        return iter((self.calls, self.made))


@pytest.fixture
def stub(monkeypatch, tmp_path):
    blocked = netguard.install(monkeypatch)
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    st = Stub()

    def factory(cand):
        st.made.append(cand.key)

        async def send(system, prompt):
            st.calls.append(cand.key)
            return bakeoff.Reply(st.reply, st.answered_by.get(cand.key, cand.model_id), 1.0)
        return send

    monkeypatch.setattr(bakeoff, "SENDER_FACTORY", factory)
    monkeypatch.setattr(bakeoff, "RESULTS_DIR", tmp_path / "results")  # never the repo's eval/results
    monkeypatch.setattr(bakeoff, "_live_token", lambda: (_ for _ in ()).throw(AssertionError("token read in a test")))
    yield st
    assert blocked == []


@pytest.mark.parametrize("drop", ["--max-credits", "--accept-estimate", "--i-know-this-costs-credits"])
def test_the_probe_refuses_without_every_flag(stub, drop, capsys):
    calls, made = stub
    argv = ["--probe"] + [x for i, x in enumerate(FLAGS) if x != drop and not (i > 0 and FLAGS[i - 1] == drop)]
    assert bakeoff.main(argv) == 2 and calls == [] and made == []
    assert capsys.readouterr().out.startswith("refused")


def test_the_probe_with_every_flag_makes_one_call_and_checks_the_model(stub, capsys):
    calls, made = stub
    stub.reply = 'type @1 "Asha Rao"'
    assert bakeoff.main(["--probe", *FLAGS]) == 0 and calls == ["flash-lite"]
    stub.answered_by["flash-lite"] = "gemini-flash"  # another model answered: the pin didn't hold
    assert bakeoff.main(["--probe", *FLAGS]) == 1 and len(calls) == 2


def test_a_probe_reply_the_translator_refuses_fails(stub):
    stub.reply = "import os; os.system('x')"
    assert bakeoff.main(["--probe", *FLAGS]) == 1


@pytest.mark.parametrize("drop", ["--max-credits", "--accept-estimate", "--i-know-this-costs-credits"])
def test_live_refuses_without_every_flag(stub, drop):
    calls, made = stub
    est = bakeoff.estimate(runner.load_tasks())["models"]["flash-lite"]["credits"]
    flags = ["--max-credits", str(est + 10), "--accept-estimate", str(est), "--i-know-this-costs-credits"]
    argv = ["--live", "--model", "flash-lite"] + [x for i, x in enumerate(flags)
                                                 if x != drop and not (i > 0 and flags[i - 1] == drop)]
    assert bakeoff.main(argv) == 2 and calls == [] and made == []


def test_live_with_every_flag_calls_once_per_decision_through_the_real_parser(stub):
    calls, made = stub
    tasks = runner.load_tasks()
    est = bakeoff.estimate(tasks)["models"]["flash-lite"]["credits"]
    rc = bakeoff.main(["--live", "--executor", "bare", "--model", "flash-lite", "--max-credits", str(est),
                       "--accept-estimate", str(est), "--i-know-this-costs-credits"])  # UIX-R R7: real is the default
    assert rc == 0 and made == ["flash-lite"] and len(calls) == len(tasks)  # 'done' ends each task after one call


def test_live_stops_asking_once_the_credit_cap_is_spent(stub):
    calls, made = stub
    stub.reply = "scroll down"  # never ends by itself
    tasks = runner.load_tasks()[:3]
    rows = asyncio.run(bakeoff.run_live(tasks, [bakeoff.CANDIDATES[0]], bakeoff.Budget(4)))
    assert len(calls) == 4 and rows[0].credits == 4.0


async def test_the_real_sender_pins_decide_with_the_eval_header_on_the_autopilot_kind(monkeypatch):
    from backend.clients import oculiz_ai_client

    seen = {}

    async def fake_complete(self, model, messages, system=None, **kw):
        seen.update(kind=self.kind, headers=dict(self.eval_headers), model=model, system=bool(system))
        self.answered_by, self.credits_used = "gemini-flash-lite", 1.0
        yield 'done "x"'

    monkeypatch.setattr(oculiz_ai_client.OculizAIClient, "complete", fake_complete)
    send = bakeoff.oculiz_sender(bakeoff.CANDIDATES[0], token="t-test")
    reply = await send("sys", "prompt")
    assert seen == {"kind": "autopilot_decide", "headers": {"x-oculiz-autopilot-model": "gemini-flash-lite-latest"},
                    "model": "oculiz-ai", "system": True}
    assert (reply.text, reply.answered_by, reply.credits) == ('done "x"', "gemini-flash-lite", 1.0)


def test_the_client_sends_eval_headers_only_for_files_and_decide():
    import inspect

    from backend.clients import oculiz_ai_client

    src = inspect.getsource(oculiz_ai_client.OculizAIClient.complete)
    assert 'self.kind in ("files", "autopilot_decide") and self.eval_headers' in src


def test_the_app_never_sets_the_pin():
    root = Path(__file__).resolve().parents[1] / "backend"
    for f in root.rglob("*.py"):
        assert "x-oculiz-autopilot-model" not in f.read_text(encoding="utf-8"), f
