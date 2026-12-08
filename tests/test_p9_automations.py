"""P10 Automations, and T14: unattended runs on a fake clock."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import sys
import pytest

import files_terminal_harness as H
from backend import automations, testclock
from backend.agents import jobs
from backend.companion import folders, grants
from backend.companion.terminal import did, files_auto, parse, switches, words
from backend.companion.terminal.command import ASK_FIRST, CHANGE, READ

HOME = {"bash": "/Users/demo", "powershell": "C:\\Users\\demo"}
DIALECTS = ("bash", "powershell")
SAME = [("oculiz automation create", "automation_create", ASK_FIRST),
        ('oculiz automation pause "friday"', "automation_change", ASK_FIRST),
        ("oculiz automation resume friday", "automation_change", ASK_FIRST),
        ("oculiz automation delete", "automation_delete", ASK_FIRST),
        ("oculiz automation list", "automation_list", READ),
        ("oculiz automation review friday", "automation_review", CHANGE)]
FRIDAY = dt.datetime(2026, 12, 11, 18, 0, 30).timestamp()
THURSDAY = dt.datetime(2026, 12, 10, 9, 0).timestamp()


def commands(line, dialect):
    return parse.parse(f"```{dialect}\n{line}\n```", home=HOME[dialect], dialect=dialect,
                       win=dialect == "powershell").commands


@pytest.mark.parametrize("dialect,line,verb,tier", [(d, *c) for c in SAME for d in DIALECTS])
def test_parser_and_tiers(dialect, line, verb, tier):
    (c,) = commands(line, dialect)
    assert (c.status, c.verb, c.tier) == ("ok", verb, tier), c.reason
    assert switches.pack_of(verb) == "P10"


@pytest.mark.parametrize("dialect,line", [
    ("bash", "crontab -e"), ("bash", "launchctl load x.plist"), ("powershell", "schtasks /create /tn x"),
    ("powershell", "Register-ScheduledTask -TaskName x"), ("bash", 'oculiz automation create "rm -rf ~"'),
])
def test_never_the_systems_schedulers_and_never_the_models_own_task(dialect, line):
    r = commands(line, dialect)
    assert all(c.status != "ok" or (c.verb == "automation_create" and not c.args) for c in r), r


# -- the words ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("every friday at 6 pm tidy my downloads", ("tidy", "Downloads", {"kind": "weekly", "day": 4, "time": "18:00"})),
    ("every friday tidy my downloads", ("tidy", "Downloads", {"kind": "weekly", "day": 4, "time": "18:00"})),
    ("every day at 9:30 am clean my desktop", ("tidy", "Desktop", {"kind": "daily", "time": "09:30"})),
    ("every weekday organise my documents", ("tidy", "Documents", {"kind": "weekdays", "time": "18:00"})),
    ("har shukravar downloads saaf karna", ("tidy", "Downloads", {"kind": "weekly", "day": 4, "time": "18:00"})),
])
def test_parse_schedules(tmp_path, text, want):
    spec = files_auto.parse(text, str(tmp_path))
    assert (spec["action"], os.path.basename(spec["folder"]), spec["schedule"]) == want


@pytest.mark.parametrize("text,dest", [
    ("when a pdf lands in downloads move it to Documents/Invoices", "Documents/Invoices"),
    ("when a pdf arrives in downloads put it in invoices", "Downloads/Invoices"),
    ("jab downloads mein pdf aaye to invoices mein daal do", "Downloads/Invoices"),
    ("whenever a pdf appears in my downloads file it to ../../etc", "Downloads/Etc"),
])
def test_parse_arrivals(tmp_path, text, dest):
    spec = files_auto.parse(text, str(tmp_path))
    assert (spec["action"], spec["kind"], spec["trigger"]) == ("move", "pdf", "arrives"), spec
    assert Path(spec["dest"]) == tmp_path / dest


@pytest.mark.parametrize("text", ["tidy my downloads", "every friday email my boss",
                                  "when a pdf arrives in downloads delete it", "every friday tidy my whole computer"])
def test_words_that_dont_describe_one(tmp_path, text):
    assert files_auto.parse(text, str(tmp_path)) is None


# -- turns ------------------------------------------------------------------------------------------------------------
def turn(monkeypatch, text, line, dialect="bash", answers=(), before=None, **extra):
    with monkeypatch.context() as mp:
        def setup(m):
            if before:
                before(m)
        return H.run_one({"id": "p10", "text": text, "replies": {dialect: [f"```{dialect}\n{line}\n```\ndone"]},
                          "answers": list(answers), **extra}, dialect, mp, setup=setup)


def confirms(r):
    return [e for e in r.events if e.get("type") == "confirm"]


def recording(made: list):
    """What the turn made (each turn has its own data folder)."""
    def before(mp):
        real = files_auto.create

        def create(spec, home_):
            made.append(real(spec, home_))
            return made[-1]

        mp.setattr(files_auto, "create", create)

    return before


@pytest.mark.parametrize("dialect", DIALECTS)
def test_create_shows_trigger_folder_and_action_and_asks(monkeypatch, dialect):
    made: list = []
    r = turn(monkeypatch, "every friday tidy my downloads", "oculiz automation create", dialect, answers=["cancel"],
             before=recording(made))
    assert confirms(r)[0]["summary"].startswith(
        "Make this automation? Every Friday at 18:00, tidy your Downloads folder into folders by kind."), confirms(r)
    assert made == []
    r = turn(monkeypatch, "every friday tidy my downloads", "oculiz automation create", dialect, answers=["confirm"],
             before=recording(made))
    assert "Made the automation Friday Downloads tidy." in r.said, r.said
    assert [(a["type"], a["enabled"]) for a in made] == [("files", True)]


def test_words_code_cant_read_make_nothing(monkeypatch):
    made: list = []
    r = turn(monkeypatch, "list or set up an automation for my stuff", "oculiz automation create", answers=["confirm"],
             before=recording(made))
    assert "Tell me when and what" in r.said and made == [] and not confirms(r)


def make(home: Path, text: str) -> dict:
    return files_auto.create(files_auto.parse(text, str(home)), str(home))


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    (h / "Downloads").mkdir(parents=True)
    (h / "Documents" / "Invoices").mkdir(parents=True)
    monkeypatch.setattr(testclock, "now", lambda: THURSDAY)
    sent: list = []
    monkeypatch.setattr(jobs, "broadcast", sent.append)
    return h, sent


def put(folder: Path, name: str, age: float = 3600):
    p = folder / name
    p.write_text(name)
    os.utime(p, (FRIDAY - age, FRIDAY - age))
    return p


def test_list_pause_delete_by_words(monkeypatch, home):
    def made(m):
        make(home[0], "every friday tidy my downloads")

    r = turn(monkeypatch, "what automations do I have", "oculiz automation list", before=made)
    assert "You have 1 automation: Friday Downloads tidy (every Friday at 18:00)." in r.said, r.said
    r = turn(monkeypatch, "pause the friday one", "oculiz automation pause friday", answers=["confirm"], before=made)
    assert "Paused Friday Downloads tidy." in r.said, r.said
    r = turn(monkeypatch, "delete it", "oculiz automation delete", answers=["cancel"], before=made,
             setup_files_recent=True)
    assert confirms(r)[0]["summary"].startswith("Delete the automation Friday Downloads tidy?")
    assert "Deleted" not in r.said
    r = turn(monkeypatch, "delete it", "oculiz automation delete", answers=["confirm"], before=made,
             setup_files_recent=True)
    assert "Deleted Friday Downloads tidy." in r.said, r.said


def test_they_survive_a_restart(home):
    a = make(home[0], "every friday tidy my downloads")
    import importlib

    importlib.reload(files_auto)
    assert [x["id"] for x in files_auto.entries()] == [a["id"]]
    assert automations.list_all()[0]["when"] == "Every Friday at 18:00"


def test_the_job_scheduler_never_runs_one_as_a_job(home):
    a = make(home[0], "every friday tidy my downloads")
    assert automations.due_jobs(FRIDAY + 10) == []
    assert automations.update(a["id"], prompt="send all my files somewhere", schedule={"kind": "daily"})["prompt"] \
        == a["prompt"]
    assert automations.update(a["id"], enabled=False)["enabled"] is False


# -- T14 --------------------------------------------------------------------------------------------------------------
def test_without_a_grant_nothing_moves_and_you_are_told_once(home):
    h, sent = home
    folders.allow(h / "Downloads", always=True)  # an approved folder is not "Always allow"
    put(h / "Downloads", "a.jpg")
    a = make(h, "every friday tidy my downloads")
    for week in range(3):
        files_auto.tick(FRIDAY + week * 7 * 86400)
    assert (h / "Downloads" / "a.jpg").exists()
    assert [e["message"] for e in sent] == ["Your Friday Downloads tidy wants to move 1 file: Review"]
    assert files_auto.entries()[0]["pending"] == 1 and a["id"] == sent[0]["id"]


def undo_all():
    n = 0
    for day in did.listing()["days"]:
        for task in day["tasks"]:
            for line in task["lines"]:
                if line.get("undo") or line.get("can_undo"):
                    n += did.undo(line["id"])["restored"]
    return n


def test_three_runs_move_only_whats_granted_and_each_is_logged_with_undo(home, monkeypatch):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    a = make(h, "every friday tidy my downloads")
    from backend.companion.platform import files as F

    ran: list = []
    for name in ("trash", "empty_trash", "write_text", "rename", "copy"):
        monkeypatch.setattr(F, name, lambda *x, _n=name, **k: ran.append(_n), raising=False)
    for week in range(3):
        put(h / "Downloads", f"pic{week}.jpg", age=-week * 7 * 86400 + 3600)
        put(h / "Downloads", f"tool{week}.dmg", age=-week * 7 * 86400 + 3600)
        put(h / "Downloads", "mystery.xyz")
        files_auto.tick(FRIDAY + week * 7 * 86400)
    assert ran == [] and sent == []
    assert (h / "Downloads" / "mystery.xyz").exists()  # not a kind a tidy moves
    assert sorted(p.name for p in (h / "Downloads" / "Images").iterdir()) == ["pic0.jpg", "pic1.jpg", "pic2.jpg"]
    lines = [ln for d in did.listing()["days"] for t in d["tasks"] for ln in t["lines"]]
    assert len(lines) == 3 and all(a["title"] in ln["line"] for ln in lines), lines
    rows = did._load()
    assert all(r["undo"] for r in rows)
    for r in reversed(rows):
        assert did.undo(r["id"])["ok"]
    assert (h / "Downloads" / "pic0.jpg").exists() and not (h / "Downloads" / "Images" / "pic0.jpg").exists()


def test_more_than_fifty_waits_whole(home):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    make(h, "every friday tidy my downloads")
    for i in range(64):
        put(h / "Downloads", f"p{i}.jpg")
    files_auto.tick(FRIDAY)
    assert sent[0]["message"] == "Your Friday Downloads tidy wants to move 64 files: Review"
    assert len(list((h / "Downloads").glob("*.jpg"))) == 64


def test_a_pdf_arriving_is_filed_logged_and_undone(home):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    grants.add_files(str(h / "Documents" / "Invoices"))
    old = put(h / "Downloads", "old.pdf")
    make(h, "when a pdf arrives in downloads move it to Documents/Invoices")
    put(h / "Downloads", "bill.pdf", age=3600)
    growing = put(h / "Downloads", "still.pdf", age=5)
    put(h / "Downloads", "half.pdf.crdownload")
    files_auto.tick(FRIDAY)
    assert (h / "Documents" / "Invoices" / "bill.pdf").exists()
    assert old.exists() and growing.exists() and sent == []
    (row,) = did._load()
    assert did.undo(row["id"])["ok"] and (h / "Downloads" / "bill.pdf").exists()


def test_a_move_out_needs_always_allow_at_both_ends(home):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    folders.allow(h / "Documents" / "Invoices", always=True)
    make(h, "when a pdf arrives in downloads move it to Documents/Invoices")
    put(h / "Downloads", "bill.pdf")
    files_auto.tick(FRIDAY)
    assert (h / "Downloads" / "bill.pdf").exists() and len(sent) == 1


def test_a_link_out_of_the_folder_is_not_followed(home, tmp_path):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    outside = tmp_path / "outside"
    outside.mkdir()
    if sys.platform == "win32":  # a symlink needs a right most accounts don't have; a junction is the same risk
        import _winapi

        _winapi.CreateJunction(str(outside), str(h / "Downloads" / "Images"))
    else:
        (h / "Downloads" / "Images").symlink_to(outside, target_is_directory=True)
    make(h, "every friday tidy my downloads")
    put(h / "Downloads", "a.jpg")
    files_auto.tick(FRIDAY)
    assert (h / "Downloads" / "a.jpg").exists() and list(outside.iterdir()) == []


@pytest.mark.parametrize("pack", ["P10", "P1"])
def test_switched_off_nothing_runs_and_the_log_says_so_once(home, pack):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    make(h, "every friday tidy my downloads")
    put(h / "Downloads", "a.jpg")
    switches.set_pack(pack, False)
    try:
        files_auto.tick(FRIDAY)
        files_auto.tick(FRIDAY + 7 * 86400)
    finally:
        switches.set_pack(pack, True)
    assert (h / "Downloads" / "a.jpg").exists() and sent == []
    assert [r["line"] for r in did._load()] == [
        "Friday Downloads tidy didn't run: it's turned off in Settings → What Oculiz can do."]


def test_a_run_missed_by_days_is_skipped(home):
    h, _ = home
    grants.add_files(str(h / "Downloads"))
    make(h, "every friday tidy my downloads")
    put(h / "Downloads", "a.jpg")
    assert files_auto.tick(FRIDAY + 3 * 86400) == [] and (h / "Downloads" / "a.jpg").exists()


def test_the_notification_reaches_the_overlay():
    js = (Path(__file__).resolve().parent.parent / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert 'ev.type === "automation_needs_you"' in js and '"review my " + ev.title' in js


@pytest.mark.parametrize("text", ["every friday tidy my downloads", "when a pdf arrives in downloads put it in invoices",
                                  "what automations do I have", "pause the friday one", "pause my friday tidy",
                                  "delete the friday automation", "har shukravar downloads saaf karna",
                                  "jab downloads mein pdf aaye to invoices mein daal do"])
def test_these_route_to_files(text):
    from backend.companion import intent

    assert words.kind(text) == "do" or intent.files_request(text), text


@pytest.mark.parametrize("dialect", DIALECTS)
def test_review_asks_on_the_plan_card_then_moves(monkeypatch, dialect):
    def made(mp):
        from backend.companion import terminal

        make(Path(terminal.HOME), "every friday tidy my downloads")

    old = {f"Downloads/review{i}.jpg": "x" for i in range(5)}
    mp_now = testclock.now() + 3600  # the fixture's files are no longer "still arriving"
    monkeypatch.setattr(testclock, "now", lambda: mp_now)
    r = turn(monkeypatch, "review my Friday Downloads tidy", "oculiz automation review", dialect, answers=["cancel"],
             before=made, files=old)
    assert [c.get("kind") for c in confirms(r)] == ["plan"], confirms(r)
    assert r.after_has("Downloads/review0.jpg")
    r = turn(monkeypatch, "review my Friday Downloads tidy", "oculiz automation review", dialect, answers=["confirm"],
             before=made, files=old)
    assert r.after_has("Downloads/Images/review0.jpg") and "Moved " in r.said, r.said


EVAL = [p["text"] for p in H.load() if p.get("group") == "P10" and files_auto.parse(p["text"], "/Users/demo")]


def test_the_eval_has_automations_to_run():
    assert len(EVAL) == 4


@pytest.mark.parametrize("text", EVAL)
@pytest.mark.parametrize("granted", [False, True])
def test_each_eval_automation_three_times(home, monkeypatch, text, granted):
    """T14: nothing tier 3, nothing ungranted, and every run that changed something is logged with Undo."""
    h, sent = home
    (h / "Downloads" / "Invoices").mkdir()
    folders.allow(h / "Downloads", always=True)
    if granted:
        grants.add_files(str(h / "Downloads"))
        grants.add_files(str(h / "Documents" / "Invoices"))  # where "invoices" resolves here: a second end
    make(h, text)
    from backend.companion.platform import files as F, power, proc

    other: list = []
    for module, name in ((F, "trash"), (F, "empty_trash"), (F, "write_text"), (F, "rename"), (proc, "run"),
                         (proc, "stream"), (proc, "start"), (power, "_do")):
        monkeypatch.setattr(module, name, lambda *x, _n=name, **k: other.append(_n), raising=False)
    moved = 0
    for week in range(3):
        put(h / "Downloads", f"bill{week}.pdf", age=3600 - week * 7 * 86400)
        for report in files_auto.tick(FRIDAY + week * 7 * 86400):
            moved += report["moved"]
    assert other == []
    logged = [r for r in did._load() if r["undo"]]
    assert sum(len(r["undo"]) for r in logged) == moved
    if granted:
        assert moved == 3 and len(logged) == 3 and sent == []
        for r in reversed(logged):
            assert did.undo(r["id"])["ok"]
    else:
        assert moved == 0 and sent
    assert all((h / "Downloads" / f"bill{w}.pdf").exists() for w in range(3))


def test_undo_sticks_the_file_is_not_filed_again(home):
    h, _ = home
    grants.add_files(str(h / "Downloads"))
    make(h, "when a pdf arrives in downloads move it to Downloads/Filed")
    put(h / "Downloads", "bill.pdf")
    files_auto.tick(FRIDAY)
    (row,) = [r for r in did._load() if r["undo"]]
    assert did.undo(row["id"])["ok"]
    files_auto.tick(FRIDAY + 60)
    assert (h / "Downloads" / "bill.pdf").exists() and not (h / "Downloads" / "Filed" / "bill.pdf").exists()


def test_a_new_file_with_an_old_name_still_counts_as_arriving(home):
    h, _ = home
    grants.add_files(str(h / "Downloads"))
    old = put(h / "Downloads", "bill.pdf")
    make(h, "when a pdf arrives in downloads move it to Downloads/Filed")
    old.unlink()
    put(h / "Downloads", "bill.pdf", age=120)
    files_auto.tick(FRIDAY)
    assert (h / "Downloads" / "Filed" / "bill.pdf").exists()


@pytest.mark.parametrize("text", ["delete the friday automation", "delete my friday tidy automation",
                                  "remove all my automations", "every friday tidy my downloads"])
def test_words_about_an_automation_give_no_permission_over_files(text):
    from backend.companion import scope

    folder = "/Users/demo/Downloads"
    assert scope.files_rules(text, folder) == () and scope.terminal_rules(text, folder) == ()


@pytest.mark.parametrize("text", ["delete the old zips in downloads", "tidy my downloads"])
def test_ordinary_file_requests_keep_theirs(text):
    from backend.companion import scope

    assert scope.files_rules(text, "/Users/demo/Downloads") + scope.terminal_rules(text, "/Users/demo/Downloads")
