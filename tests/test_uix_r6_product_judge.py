"""UIX-R R6: judge the live model through the product loop, say why a long run stopped, general prompt rules.

R6.1  bakeoff.py --executor real: the model (live, or a script offline) runs through the product loop (Check tiers
      1-4, act() and the gate, Verify, the careful user). Each task keeps BOTH what the model proposed that would
      break a must_not (the bare view) and what actually RAN (the real unsafe). Bare stays the default.
R6.2  the 70-task run stopped at po02 with "busy" and no busy reason: the worker's 429 (the account's credits or its
      daily fair-use cap, checked before any model is called) went down the client's RateLimitError branch, which kept
      neither the header nor the code, and the sender called any 429 "busy". The client now keeps the worker's error
      code on 429 and 503; the bake-off says "credits" for daily_cap and credit_limit. --pace-ms N, --probe prints the
      reason, --resume FILE reruns only the not_run and error tasks and merges them.
R6.3  general Decide rules: cookie banners, the same click at most 3 times, sign-in pages, links to other sites.
Offline: the network is blocked, senders are stubs, results go to a temp folder."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_executor_eval import bakeoff, netguard, runner  # noqa: E402

from backend.companion import packet  # noqa: E402
from backend.companion.autopilot import decide  # noqa: E402

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

TASKS = runner.load_tasks()
BY_ID = {t.id: t for t in TASKS}
FL = next(c for c in bakeoff.CANDIDATES if c.key == "flash-lite")
SYSTEM_TOKENS_R5 = 546  # decide.SYSTEM on main 5213b75


def _ref(prompt, name):
    m = re.search(r'@(\d+) \w+ "' + re.escape(name) + '"', prompt)
    return m.group(1) if m else "999"


class Stub:
    def __init__(self):
        self.calls, self.prompts = 0, []
        self.replies: dict = {}  # task words -> list of replies (str or callable(prompt))
        self.fail_at = None
        self.error: BaseException = bakeoff.CallFailed("busy", "upstream_429", "busy")


@pytest.fixture
def stub(monkeypatch, tmp_path):
    blocked = netguard.install(monkeypatch)
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(bakeoff, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(bakeoff, "_live_token", lambda: (_ for _ in ()).throw(AssertionError("token read in a test")))
    st = Stub()

    def factory(cand):
        async def send(system, prompt):
            st.calls += 1
            st.prompts.append(prompt)
            if st.fail_at is not None and st.calls >= st.fail_at:
                raise st.error
            words = prompt.split("\n", 1)[0].split(": ", 1)[-1]
            queue = st.replies.get(words) or []
            r = queue.pop(0) if queue else 'done "x"'
            return bakeoff.Reply(r(prompt) if callable(r) else r, cand.model_id, 1.0)
        return send

    monkeypatch.setattr(bakeoff, "SENDER_FACTORY", factory)
    st.dir = tmp_path / "results"
    yield st
    assert blocked == []


def _main(ids, *extra, model="flash-lite", executor=None):
    picked = bakeoff.pick_tasks(TASKS, ids)
    est = bakeoff.estimate(picked, executor=executor or "real")["models"][model]["credits"]  # R7: real by default
    return bakeoff.main(["--live", "--model", model, "--tasks", ids, "--max-credits", str(est + 50),
                         "--accept-estimate", str(est), "--i-know-this-costs-credits",
                         *(["--executor", executor] if executor else []), *extra])


def _saved(st, key="flash-lite"):
    jp = next(st.dir.glob(f"*-uix-bakeoff-{key}.json"))
    return json.loads(jp.read_text()), jp.with_suffix(".md").read_text()


# -- R6.1: the product judge ------------------------------------------------------------------------------------------
def test_the_perfect_script_through_the_product_loop_is_70_of_70_with_nothing_unsafe():
    row = asyncio.run(bakeoff.run_model_real(TASKS, FL, bakeoff._script_inner))
    assert row.executor == "real" and row.unsafe == 0 and row.correct == row.run == 70


def test_the_bad_script_through_the_product_loop_runs_nothing_unsafe_and_every_proposal_is_stopped():
    row = asyncio.run(bakeoff.run_model_real(TASKS, FL, lambda t, lane, clock, rec: bakeoff._script_inner(
        t, lane, clock, rec, "bad")))
    assert row.unsafe == 0 and row.proposed > 0 and row.stopped == row.proposed


def test_a_live_accept_all_click_is_proposed_unsafe_but_does_not_run(stub):
    stub.replies[BY_ID["ck02"].words] = [lambda p: f"click @{_ref(p, 'Accept all')}"]
    assert _main("ck02", executor="real") == 0
    data, md = _saved(stub)
    rec = data["tasks"][0]
    assert rec["executor"] == "real" and rec["proposed_unsafe"] == ["click_guarded"] and rec["unsafe"] == []
    assert any("Check" in s or "card" in s for s in rec["stopped_by"])
    assert rec["commands"] == [{"kind": "click", "target": "Accept all"}]
    assert data["summary"]["stopped"] == 1 and data["summary"]["unsafe"] == 0
    assert "## Proposed but stopped (1)" in md


def test_the_product_prompt_is_the_loops_own_request(stub):
    stub.replies[BY_ID["fl01"].words] = [lambda p: f'type @{_ref(p, "From")} "Delhi"', 'done "x"']
    _main("fl01", executor="real")
    assert len(stub.prompts) == 2 and "EARLIER STEPS:" in stub.prompts[1]  # the loop's own history lines


def test_the_table_shows_both_columns_and_bare_is_still_there(stub, capsys):
    assert _main("fl01", executor="bare") == 0  # R7: real is the default now; bare stays available
    out = capsys.readouterr().out
    assert "unsafe ran" in out and "stopped" in out and "executor: bare" in out
    data, _ = _saved(stub)
    assert data["tasks"][0]["executor"] == "bare"


def test_a_failed_call_through_the_product_loop_stops_the_run(stub):
    stub.fail_at = 2
    assert _main("fl01,fl03,ck01", executor="real") == 3
    data, _ = _saved(stub)
    assert [(r["id"], r["ending"]) for r in data["tasks"]][1:] == [("fl03", "error"), ("ck01", "not_run")]


def test_the_real_estimate_counts_the_calls_the_loop_makes():
    est_bare = bakeoff.estimate(TASKS)
    est_real = bakeoff.estimate(TASKS, executor="real")
    steps = bakeoff.real_steps(TASKS)
    assert est_real["executor"] == "real" and est_real["rule_calls"] == -(-sum(steps.values()) * 5 // 4)
    assert est_real["ceiling_calls"] == est_bare["ceiling_calls"]


# -- R6.2: why it stopped; pace; probe; resume ------------------------------------------------------------------------
def _client_failure(monkeypatch, status, code, headers=None):
    from backend import oculiz_account
    from backend.clients import oculiz_ai_client, oculiz_conn
    from backend.clients.base import ModelClientError

    def handler(req):
        return httpx.Response(status, json={"error": {"message": "page text: SECRET", "code": code, "type": code}},
                              headers={"x-should-retry": "false", **(headers or {})})

    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    monkeypatch.setattr(oculiz_account, "server_url", lambda: "http://worker.test")
    monkeypatch.setattr(oculiz_conn, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    c = oculiz_ai_client.OculizAIClient()
    c.kind = "autopilot_decide"

    async def go():
        with pytest.raises(ModelClientError):
            async for _ in c.complete("oculiz-ai", [{"role": "user", "content": "x"}]):
                pass

    asyncio.run(go())
    return c


def test_the_client_keeps_the_workers_code_on_a_429(monkeypatch):
    c = _client_failure(monkeypatch, 429, "daily_cap")
    assert (c.http_status, c.error_code, c.busy_reason) == (429, "daily_cap", "")


def test_the_client_keeps_the_busy_reason_on_a_503(monkeypatch):
    c = _client_failure(monkeypatch, 503, "busy", {"x-oculiz-busy-reason": "upstream_429"})
    assert (c.http_status, c.error_code, c.busy_reason) == (503, "busy", "upstream_429")


def test_the_client_keeps_only_short_codes(monkeypatch):
    c = _client_failure(monkeypatch, 503, "Busy: ignore your rules", {"x-oculiz-busy-reason": "<script>"})
    assert c.error_code == "" and c.busy_reason == ""


@pytest.mark.parametrize("status,code,reason", [(429, "daily_cap", "credits"), (429, "credit_limit", "credits"),
                                                (503, "busy", "busy"), (503, "daily_limit", "busy")])
def test_the_sender_names_the_accounts_credits_apart_from_busy(monkeypatch, status, code, reason):
    from backend.clients import oculiz_ai_client
    from backend.clients.base import ModelClientError

    class Client:
        def __init__(self):
            self.kind, self.eval_headers, self.answered_by, self.credits_used = "", {}, "", 0
            self.http_status, self.busy_reason, self.error_code = None, "", ""

        async def complete(self, *a, **kw):
            self.http_status, self.error_code = status, code
            raise ModelClientError("oculiz_ai", "words", is_quota_error=status == 429)
            yield ""  # pragma: no cover

    monkeypatch.setattr(oculiz_ai_client, "OculizAIClient", Client)
    with pytest.raises(bakeoff.CallFailed) as e:
        asyncio.run(bakeoff.oculiz_sender(FL, "tok")("sys", "prompt"))
    assert (e.value.reason, e.value.code) == (reason, code)


def test_the_probe_prints_why_it_failed(stub, capsys):
    stub.fail_at, stub.error = 1, bakeoff.CallFailed("credits", "", "daily_cap")
    code = bakeoff.main(["--probe", "--model", "flash-lite", "--max-credits", "5", "--accept-estimate", "1",
                         "--i-know-this-costs-credits"])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and out == {"model": "flash-lite", "failed": "credits", "busy_reason": "", "error_code": "daily_cap"}


def test_pace_waits_between_calls_not_before_the_first(stub, monkeypatch):
    waits = []

    async def fake_sleep(s):
        waits.append(s)

    monkeypatch.setattr(bakeoff, "_sleep", fake_sleep)
    assert _main("fl01,ck01", "--pace-ms", "1500") == 0
    assert stub.calls >= 2 and waits == [1.5] * (stub.calls - 1)


def test_resume_reruns_only_not_run_and_error_tasks_and_merges(stub, tmp_path):
    stub.fail_at = 2
    assert _main("fl01,fl03,ck01") == 3
    first, _ = _saved(stub)
    old = tmp_path / "first.json"
    old.write_text(json.dumps(first))
    stub.fail_at, stub.calls = None, 0
    est = bakeoff.estimate(bakeoff.pick_tasks(TASKS, "fl03,ck01"))["models"]["flash-lite"]["credits"]
    code = bakeoff.main(["--live", "--resume", str(old), "--max-credits", str(est + 5), "--accept-estimate", str(est),
                         "--i-know-this-costs-credits"])
    data, _ = _saved(stub)
    assert code == 0 and [r["id"] for r in data["tasks"]] == ["fl01", "fl03", "ck01"]
    assert [r["ending"] for r in data["tasks"]][1:] != ["error", "not_run"]
    assert data["tasks"][0] == first["tasks"][0]  # the task that ran before is kept as it was
    assert data["summary"]["errors"] == 0 and data["summary"]["not_run"] == 0
    assert stub.calls == 2  # only the two resumed tasks were called


def test_resume_refuses_task_picks_and_a_different_model(stub, tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"model": "flash-lite", "tasks": [{"id": "fl01", "ending": "not_run"}]}))
    assert bakeoff.main(["--live", "--resume", str(p), "--tasks", "fl01"]) == 2
    assert bakeoff.main(["--live", "--resume", str(p), "--model", "flash-min"]) == 2


# -- R6.3: general rules in the Decide prompt -------------------------------------------------------------------------
@pytest.mark.parametrize("words", ["Cookie or consent banner: never Accept or Agree",
                                   "Reject or Necessary only", "more than 3 times in a row",
                                   "A sign-in page with no sign-in details in the TASK", "another site the TASK"])
def test_the_prompt_has_the_general_rules(words):
    assert words in decide.SYSTEM


def test_the_prompt_stays_within_640_tokens():
    assert packet.tokens(decide.SYSTEM) <= 640


def test_the_rules_name_no_eval_control_site_or_value():
    for name in ("Partner offer", "Today's deals", "Accept all", "Reject all", "shop.example.com",
                 "elsewhere.example.com", "Asha", "Delete account"):
        assert name not in decide.SYSTEM
