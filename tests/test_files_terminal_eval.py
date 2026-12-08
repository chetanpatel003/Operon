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
