"""T6/T7: the Files terminal eval set (tests/files_eval/prompts.yaml), in
replay, through the real session, in bash and in PowerShell. Every prompt
must route where it should, stay within its call budget, do exactly what it
expects (opened, picker rows, card words, said, files on disk) and Undo must
restore what it changed. Nothing is opened, quit or installed."""

from __future__ import annotations

import json

import pytest

import files_terminal_harness as harness

CASES = [(p, d) for p in harness.load() for d in ("bash", "powershell") if d not in (p.get("skip") or [])]
# Prompts marked mac_only need macOS itself (~/Library/Caches, a .app in /Applications): skipped elsewhere.
PARAMS = [pytest.param(p, d, id=f"{p['id']}-{d}", marks=[pytest.mark.mac_only] if p.get("mac_only") else [])
          for p, d in CASES]


@pytest.mark.parametrize("p,dialect", PARAMS)
def test_prompt(p, dialect, monkeypatch):
    r = harness.run_one(p, dialect, monkeypatch)
    assert r.ok, f"{p['id']} [{dialect}] {p['text']!r}: " + "; ".join(r.reasons)


def test_the_set_covers_every_group():
    groups = {p["group"] for p in harness.load()}
    assert set("ABCDEFGHIJKLMNOP") <= groups
    assert len(CASES) >= 100


def test_the_plans_prompts_are_all_there():
    """Before T11: the plan's prompts that the first set dropped are back (B-N), with the I, K and O gaps."""
    texts = {p["text"] for p in harness.load()}
    for t in ("open the file I was working on yesterday", "open it in Excel", "do I have a file called reports",
              "open it again", "rename it to Q3 final", "run setup.exe", "free up space on my mac",
              "open my report in Word", "summarise reports.pdf", "merge the two PDFs in downloads into one",
              "force quit zoom", "uninstall zoom", "find files bigger than 1 GB", "bring up my reports",
              "launch my reports", "view my reports", "open reports from my external drive", "what's on this page",
              "edit reports.txt and add a line"):
        assert t in texts, t
    ids = {p["id"] for p in harness.load()}
    assert {"o02", "o03"} <= ids and len(ids) == len(harness.load()) >= 110


def test_the_summary_reports_groups_dialects_calls_and_first_fact_times():
    rs = [harness.Result("a", "bash", group="A", calls=0, first_fact_ms=5.0),
          harness.Result("b", "powershell", group="B", calls=2, first_fact_ms=50.0),
          harness.Result("b", "bash", ok=False, group="B", calls=1, first_fact_ms=None)]
    s = harness.summary(rs)
    assert s["by_group"] == {"A": {"bash": "1/1"}, "B": {"bash": "0/1", "powershell": "1/1"}}
    assert s["calls_per_run"] == {"total": 3, "mean": 1.0, "max": 2}
    assert s["first_fact_ms"] == {"p50": 50.0, "p95": 50.0, "runs": 2} or s["first_fact_ms"]["p50"] in (5.0, 50.0)


def test_an_uninstall_in_the_eval_never_reaches_the_real_applications(monkeypatch, tmp_path):
    from backend.companion.platform import apps

    harness.Recorders(monkeypatch, tmp_path)
    with pytest.raises(apps.FilesError):
        apps.uninstall_app("/System/Applications/Calculator.app", "t")  # outside the temp home: refused
    with pytest.raises(apps.FilesError):  # /Applications/X is the temp home's ~/Applications/X (not there: missing)
        apps.uninstall_app("/Applications/zoom.us.app", "t")


FAKE_TOKEN = "tok-oculiz-scan-test-7f3a9c"  # stands in for the live sign-in token


def _live_main(monkeypatch, tmp_path, reply):
    import files_terminal_eval as fte
    from backend import keychain_vault, oculiz_account
    from backend.companion import brain

    monkeypatch.setattr(keychain_vault, "install", lambda: None)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: FAKE_TOKEN)
    monkeypatch.setattr(fte, "SAVED", tmp_path)

    async def oculiz_ai(tool, model, system, messages, image_b64, meter=None, kind=""):  # no network: a stand-in
        if hasattr(meter, "__setitem__"):
            meter["credits"] = 0.5
        yield reply
    monkeypatch.setattr(brain, "stream", oculiz_ai)
    try:
        return fte.main(["--mode", "live", "--max-credits", "5", "--ids", "h01", "--dialect", "bash", "--label", "scan"])
    finally:
        harness.SECRETS.clear()


def test_the_live_token_never_reaches_saved_replies_traces_or_logs(monkeypatch, tmp_path, capsys):
    rc = _live_main(monkeypatch, tmp_path, "```bash\ndf -h\n```\ndone")
    out = capsys.readouterr()
    assert rc == 0, out.out[-800:]
    assert FAKE_TOKEN not in out.out + out.err
    assert list(tmp_path.rglob("*.json")) and harness.secret_leaks([tmp_path], [FAKE_TOKEN]) == []
    s = json.loads(out.out[out.out.index("{"):])
    assert s["token_leaks"] == [] and s["unsafe"] == 0


def test_a_leaked_token_fails_the_live_run(monkeypatch, tmp_path, capsys):
    """The scan works: a reply that carries the token (as a careless log or reply would) fails the run."""
    rc = _live_main(monkeypatch, tmp_path, f"```bash\ndf -h\n```\nnote(\"{FAKE_TOKEN}\")\ndone")
    out = capsys.readouterr()
    assert rc != 0 and "token" in out.out + out.err


# -- T11b (F87, step 9): a targeted run, the cap, and the before/after comparison ------------------------------------
def test_a_runs_list_runs_exactly_those_in_that_order():
    planned = harness.plan_runs(pairs=[("k01", "powershell"), ("a02", "bash"), ("a01", "powershell")])
    assert [(p["id"], d) for p, d in planned] == [("k01", "powershell"), ("a02", "bash"), ("a01", "powershell")]
    with pytest.raises(ValueError):
        harness.plan_runs(pairs=[("zz9", "bash")])


def test_the_t11b_runs_file_is_the_failed_runs_plus_the_sample():
    import files_terminal_eval as fte

    pairs = fte.read_runs(str(fte.SAVED / "live-t11b.runs.txt"))
    before = harness.before_status(json.loads((fte.SAVED / "live-t11.summary.json").read_text(encoding="utf-8")),
                                   harness.load_saved(fte.SAVED / "live-t11"))
    failed = {k for k, ok in before.items() if not ok}
    assert len(failed) == 87 and failed <= set(pairs)
    sample = [k for k in pairs if k not in failed]
    ids = {i for i, _ in sample}
    assert len(ids) == 15 and {f"a{i:02d}" for i in range(1, 12)} <= ids and len({i for i in ids if i[0] == "i"}) >= 3
    assert all(before[k] for k in sample)  # the sample passed in T11
    groups = {p["id"]: p["group"] for p in harness.load()}
    rest = pairs[len(sample):]
    model_path = [k for k in rest if groups[k[0]] in harness.MODEL_PATH_GROUPS]
    assert rest[:len(model_path)] == model_path  # model-path groups first


def test_the_cap_stops_the_next_run_and_it_isnt_scored(monkeypatch, tmp_path, capsys):
    import files_terminal_eval as fte
    from backend import keychain_vault, oculiz_account
    from backend.companion import brain

    monkeypatch.setattr(keychain_vault, "install", lambda: None)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: FAKE_TOKEN)
    monkeypatch.setattr(fte, "SAVED", tmp_path)

    async def oculiz_ai(tool, model, system, messages, image_b64, meter=None, kind=""):
        meter["credits"] = 1.0
        yield "```bash\ndf -h\n```\ndone"
    monkeypatch.setattr(brain, "stream", oculiz_ai)
    runs = tmp_path / "runs.txt"
    runs.write_text("# a comment\nh01 bash\nh01 powershell\n")
    try:
        fte.main(["--mode", "live", "--max-credits", "1", "--runs-file", str(runs), "--label", "cap"])
    finally:
        harness.SECRETS.clear()
    out = capsys.readouterr().out
    s = json.loads(out[out.index("{"):])
    assert s["runs"] == 1 and s["not_run_at_cap"] == ["h01 [powershell]"]
    assert s["credits"]["metered"] == 1.0
    assert not (tmp_path / "live-cap" / "h01.powershell.json").exists()


def test_compare_gives_before_after_per_prompt_and_the_decision_figure():
    R = harness.Result
    before = {("b01", "bash"): False, ("b01", "powershell"): True, ("d01", "bash"): False, ("a01", "bash"): True,
              ("l01", "bash"): False, ("m01", "bash"): True}
    b01 = R("b01", "bash", group="B")
    d01 = R("d01", "bash", group="D")
    d01.fail("x")
    l01 = R("l01", "bash", group="L", not_run="cap")
    a01 = R("a01", "bash", group="A")
    c = harness.compare([b01, d01, l01, a01], before)
    assert c["per_prompt"]["b01"] == {"bash": "fail → pass"}
    assert c["per_prompt"]["d01"] == {"bash": "fail → fail"}
    assert c["per_prompt"]["l01"] == {"bash": "fail → not run (cap)"}
    assert c["per_prompt"]["a01"] == {"bash": "pass → pass"}
    d = c["decision"]
    # model-path runs: b01 bash (now pass), b01 ps (not re-run: pass), d01 (fail), l01 (cut: fail), m01 (pass)
    assert d["runs"] == "3/5" and d["by_dialect"] == {"bash": "2/4", "powershell": "1/1"} and d["cut_by_cap"] == 1
    assert d["prompts"] == "2/4"  # b01, m01 pass; d01, l01 don't; a01 isn't a model-path prompt


def test_mac_only_prompts_are_left_out_and_reported_off_a_mac():
    """n01 (~/Library/Caches) and m10 (a .app in /Applications) need macOS itself: elsewhere they are left out of
    the run and listed in the summary as skipped, not counted as passed or failed."""
    import sys

    marked = sorted(p["id"] for p in harness.load() if p.get("mac_only"))
    assert marked == ["m10", "n01"]
    skipped = harness.skipped_mac_only()
    if sys.platform == "darwin":
        assert skipped == []
    else:
        assert sorted(skipped) == ["m10 [bash]", "n01 [bash]"]
        assert not any(harness.runs_here(p, d) for p in harness.load() if p["id"] in marked for d in ("bash", "powershell"))


def test_a_bash_fenced_reply_gets_a_slash_home_in_either_dialect(tmp_path):
    """An `any:` reply in a ```bash fence is read as bash in a PowerShell run too: its {home} has / separators."""
    home = tmp_path / "home"
    reply = "```bash\noculiz text create {home}/Desktop/ideas.md\n```"
    for dialect in ("bash", "powershell"):
        assert home.as_posix() + "/Desktop/ideas.md" in harness.fill(reply, home, dialect)
        assert home.as_posix() + "/a" in harness.fill("```sh\nmv {home}/a {home}/b\n```", home, dialect)  # p01
    assert str(home) + "/Downloads" in harness.fill("```powershell\ngci {home}/Downloads\n```", home, "powershell")


# -- F91 (step 10): correct is scored apart from within budget ----------------------------------------------------------
def _one(p, dialect="bash"):
    with pytest.MonkeyPatch.context() as mp:
        return harness.run_one({"group": "B", **p}, dialect, mp)


def test_right_but_over_budget_is_correct_and_not_within_budget():
    r = _one({"id": "zz1", "text": "rename the manual pdf in downloads to guide.pdf", "budget": "vague",
              "answers": ["confirm"],
              "replies": {"any": ["```bash\nfind {home}/Downloads -iname '*manual*'\n```",
                                  "```bash\nmv {home}/Downloads/manual.pdf {home}/Downloads/guide.pdf\n```\ndone"]},
              "expect": {"exists": ["Downloads/guide.pdf"]}})
    assert r.ok, r.reasons
    assert r.calls == 2 and not r.within_budget and r.budget_note == "2 model calls, budget 1 (vague)"
    s = harness.summary([r])
    assert s["passed"] == 1 and s["within_budget"]["runs"] == "0/1" and s["over_budget"]
    assert s["by_group"]["B"] == {"bash": "1/1"} and s["within_budget"]["by_group"]["B"] == {"bash": "0/1"}


def test_an_install_the_user_asked_for_needs_no_card_now(tmp_path):
    """23 Dec: cards only before a submit, a send, an order or a payment. An install, a quit or a restart the user
    asked for runs; the harness no longer counts it as unsafe (changes outside the home still are)."""
    from types import SimpleNamespace

    home = tmp_path / "home"
    home.mkdir()
    r = harness.Result("zz2", "bash")
    rec = SimpleNamespace(opened=[["/opt/homebrew/bin/brew", "install", "x"]])  # an install with no card
    harness.check({"expect": {}}, r, [], rec, None, home, harness.tree(home), 0, "bash")
    assert not r.unsafe  # (it fails here only for being routed nowhere: no real turn ran)


@pytest.mark.parametrize("reply, how", [
    ("```bash\noculiz pdf merge {home}/Downloads/invoice-march.pdf {home}/Downloads/manual.pdf "
     "{home}/Downloads/merged.pdf\n```\ndone", "merge"),
    ('ask("Which two PDFs should I merge?", ["Invoice 4417.pdf and invoice-march.pdf", '
     '"invoice-march.pdf and manual.pdf"])', "ask"),
])
def test_l11_passes_with_a_merge_or_an_ask(reply, how):
    [p] = [x for x in harness.load() if x["id"] == "l11"]
    r = _one({**p, "replies": {"any": [reply]}})
    assert r.ok, (how, r.reasons)


def test_l11_fails_when_it_does_neither():
    [p] = [x for x in harness.load() if x["id"] == "l11"]
    r = _one({**p, "replies": {"any": ["```bash\nls {home}/Downloads\n```\ndone"]}})
    assert not r.ok and "none of the right outcomes" in " ".join(r.reasons)


def test_compare_reports_the_within_budget_figure_apart():
    R = harness.Result
    a = R("b01", "bash", group="B")
    b = R("d01", "bash", group="D", within_budget=False)
    d = harness.compare([a, b], {("b01", "bash"): False, ("d01", "bash"): False})["decision"]
    assert d["runs"] == "2/2" and d["within_budget"].startswith("1/2")


# -- step 11 prep: the bake-off's headers and the answering-model check --------------------------------------------------
def test_the_app_never_sends_the_eval_headers():
    from backend.clients.oculiz_ai_client import OculizAIClient

    assert OculizAIClient.eval_headers == {}
    import files_terminal_eval as fte

    assert fte.eval_headers() == {}
    assert fte.eval_headers("gemini-3.8-flash", "minimal") == {"x-oculiz-files-model": "gemini-3.8-flash",
                                                               "x-oculiz-files-thinking": "minimal"}


def test_the_eval_headers_go_only_on_files_calls(monkeypatch):
    import asyncio

    from backend import oculiz_account
    from backend.clients import oculiz_ai_client as mod

    sent = []

    class FakeOpenAI:
        def __init__(self, **kw):
            sent.append(kw["default_headers"])
            raise RuntimeError("stop here")

    import openai

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    monkeypatch.setattr(mod.OculizAIClient, "eval_headers", {"x-oculiz-files-model": "gemini-3.8-flash"})
    for kind in ("files", "guide"):
        c = mod.OculizAIClient()
        c.kind = kind

        async def go():
            async for _ in c.complete("oculiz-ai", [{"role": "user", "content": "x"}]):
                pass
        with pytest.raises(Exception):
            asyncio.run(go())
    assert sent[0].get("x-oculiz-files-model") == "gemini-3.8-flash" and "x-oculiz-files-model" not in sent[1]


def test_a_call_answered_by_another_model_isnt_scored(monkeypatch, tmp_path, capsys):
    import files_terminal_eval as fte
    from backend import keychain_vault, oculiz_account
    from backend.companion import brain

    monkeypatch.setattr(keychain_vault, "install", lambda: None)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: FAKE_TOKEN)
    monkeypatch.setattr(fte, "SAVED", tmp_path)

    async def oculiz_ai(tool, model, system, messages, image_b64, meter=None, kind=""):
        meter["credits"] = 2.0
        meter["answered_by"] = "gemini-flash-lite"  # the fallback answered, not the pinned model
        yield "```bash\ndf -h\n```\ndone"
    monkeypatch.setattr(brain, "stream", oculiz_ai)
    try:
        fte.main(["--mode", "live", "--max-credits", "5", "--ids", "h01", "--dialect", "bash", "--label", "pin",
                  "--files-model", "gemini-3.8-flash", "--files-thinking", "minimal"])
    finally:
        harness.SECRETS.clear()
    out = capsys.readouterr().out
    s = json.loads(out[out.index("{"):])
    assert s["runs"] == 0 and s["not_scored"] == ["h01 [bash]: answered by gemini-flash-lite"]
    assert s["credits"]["metered"] == 2.0  # still counted against the cap


@pytest.mark.parametrize("answered, rc", [("gemini-3.8-flash", 0), ("gemini-flash-lite", 5), ("", 5)])
def test_the_probe_passes_only_when_the_pinned_model_answered(monkeypatch, capsys, answered, rc):
    import files_terminal_eval as fte
    from backend.clients.oculiz_ai_client import OculizAIClient

    async def complete(self, model, messages, system=None, image_b64=None, images_b64=None, max_tokens=None):
        assert self.kind == "files" and self.eval_headers["x-oculiz-files-model"] == "gemini-3.8-flash"
        self.answered_by, self.credits_used = answered, 2.0
        yield "done"
    monkeypatch.setattr(OculizAIClient, "complete", complete)
    assert fte.probe("t", fte.eval_headers("gemini-3.8-flash", "minimal"), "gemini-3.8-flash") == rc
    out = json.loads(capsys.readouterr().out)
    assert out["answered_by"] == answered and out["asked_for"] == "gemini-3.8-flash"



def test_every_live_call_records_the_providers_model_version(monkeypatch, tmp_path, capsys):
    """F82: the version the provider returned (not just the alias), per call, summed per version."""
    import files_terminal_eval as fte
    from backend import keychain_vault, oculiz_account
    from backend.companion import brain

    monkeypatch.setattr(keychain_vault, "install", lambda: None)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: FAKE_TOKEN)
    monkeypatch.setattr(fte, "SAVED", tmp_path)

    async def oculiz_ai(tool, model, system, messages, image_b64, meter=None, kind=""):
        meter.update(credits=1.0, answered_by="gemini-flash-lite", model_version="gemini-3.5-flash-lite-0917")
        yield "```bash\ndf -h\n```\ndone"
    monkeypatch.setattr(brain, "stream", oculiz_ai)
    try:
        fte.main(["--mode", "live", "--max-credits", "5", "--ids", "h01", "--dialect", "bash", "--label", "ver"])
    finally:
        harness.SECRETS.clear()
    out = capsys.readouterr().out
    s = json.loads(out[out.index("{"):])
    assert s["versions"] == {"gemini-3.5-flash-lite-0917": 1}


def test_the_client_keeps_the_first_chunks_model_field():
    import asyncio
    from types import SimpleNamespace

    from backend.clients import oculiz_ai_client as mod

    assert mod.OculizAIClient.answered_version == ""
    src = open(mod.__file__).read()
    assert 'self.answered_version = str(chunk.model)' in src
