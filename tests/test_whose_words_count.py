"""Bugs 115 to 117: whose words count as the user's, answered in one place (session._not_own). Words that aren't the
user's own (a tapped suggestion, a line not heard clearly) allow only their own request, wherever in the task they come;
the kind of file they name limits the task as typed words do. Through the real session, on a temp home."""

from __future__ import annotations

import context_harness as C
import pytest

from backend.companion import act, commits, session, tasks
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine.modes import Mode
from backend.companion.engine.safety import ALLOW, DENY, Safety
from backend.companion.tasks import ScopeRule, TaskRecord

TYPED, CLEAR, TAPPED, UNCLEAR = {}, {"voice": "clear"}, {"suggested": True}, {"voice": "unclear"}
NOT_OWN = pytest.mark.parametrize("how", [TAPPED, UNCLEAR], ids=["tapped", "unclear"])


def _sh(cmd: str) -> str:
    return f"```bash\n{cmd}\n```\ndone"


LIST = ("list the files on my desktop", TYPED, _sh("ls ~/Desktop"))
RM_TODO, RM_PDF = _sh("rm ~/Desktop/todo.txt"), _sh("rm ~/Desktop/*.pdf")


@pytest.fixture(params=[True, False], ids=["real_app", "every_card_on"])
def only(request, monkeypatch) -> bool:
    monkeypatch.setattr(commits, "ONLY", request.param)
    return request.param


@pytest.fixture
def run(monkeypatch):
    """(text, how it came, the model's reply, the answer to a card) for each turn."""
    homes = []

    def go(*turns):
        while homes:  # one home at a time
            C.cleanup(homes.pop())
        out, home, _ = C.run_script({"turns": [
            {"text": t, "replies": [r], "answers": [a[0] if a else "cancel"] * 3, **how} for t, how, r, *a in turns]},
            monkeypatch)
        homes.append(home)
        return out, home

    yield go
    for h in homes:
        C.cleanup(h)


def _rows(turn) -> list[str]:
    return [(s.get("gate") or {}).get("row") for s in turn.trace.get("steps", []) if s.get("gate")]


def _rules(turn) -> tuple:
    return session.STATE.tasks.find(turn.task_id).scope.rules


# -- 115: in the middle of a task ----------------------------------------------------------------------------------
@NOT_OWN
@pytest.mark.parametrize("words", ["Trash the pdfs", "Trash the pdfs on my desktop"])
def test_the_kind_named_mid_task_limits_its_own_request(run, only, how, words):
    turns, home = run(LIST, (words, how, RM_TODO))
    assert turns[1].task_id == turns[0].task_id and C.exists(home, "Desktop/todo.txt")
    if only:  # refused with no card, and told so in the words typing it gets
        assert _rows(turns[1]) == ["beyond_words"] and not C.confirms(turns[1])
        assert act.BEYOND_WORDS in turns[1].said
    else:
        assert len(C.confirms(turns[1])) == 1


@NOT_OWN
def test_its_own_kind_still_goes_as_before(run, only, how):
    turns, home = run(LIST, ("Trash the pdfs on my desktop", how, RM_PDF))
    assert C.exists(home, "Desktop/Report.pdf") is not only  # every card on: it asks, as it did (Cancel)
    assert _rows(turns[1]) == (["no_card:out_of_scope"] if only else ["out_of_scope"])
    assert not any(r.allows for r in _rules(turns[1]) if r.action == "trash")


@NOT_OWN
def test_words_that_name_no_kind_leave_no_rule(run, how):
    turns, _home = run(LIST, ("Trash todo.txt", how, "done"))
    assert not any(r.action == "trash" for r in _rules(turns[1]))


LATER = {"now trash todo.txt": RM_TODO, "delete the second one": RM_TODO, "undo that": "done",
         "now move them to Documents": RM_TODO, "tidy my desktop": RM_TODO,
         "trash the text files on my desktop": RM_TODO}


@pytest.mark.parametrize("first", [False, True], ids=["mid_task", "starts_it"])
@pytest.mark.parametrize("words", list(LATER))
def test_the_users_next_words_do_what_they_do_after_typing_it(run, only, words, first):
    got = []
    for how in (TYPED, CLEAR, TAPPED, UNCLEAR):
        turns, home = run(*([] if first else [LIST]), ("Trash the pdfs on my desktop", how, RM_PDF, "confirm"),
                          (words, TYPED, LATER[words]))
        got.append((turns[-1].task_id == turns[-2].task_id, _rows(turns[-1]), len(C.confirms(turns[-1])),
                    turns[-1].said, C.exists(home, "Desktop/todo.txt"), C.exists(home, "Desktop/Report.pdf")))
    assert got[1:] == got[:1] * 3


def test_a_limit_is_still_only_a_limit_after_a_restart():
    t = tasks.Store().start("list the files", "files")
    t.limit_by("trash the pdfs", [ScopeRule("trash", "files in /d | kind: PDF")])
    back = TaskRecord.from_dict(t.to_dict())
    back.asking_pill = "trash the pdfs"  # "try again"
    for rec in (t, back):
        assert [(r.action, r.allows) for r in rec.scope.rules] == [("trash", False)]


# -- 117: a line not heard clearly that starts a task ----------------------------------------------------------------
def test_an_unclear_line_that_starts_a_task_allows_its_own_request(run, only):
    turns, home = run(("Trash todo.txt on my desktop", UNCLEAR, RM_TODO))
    assert _rows(turns[0]) == ["in_scope"] and not C.confirms(turns[0]) and not C.exists(home, "Desktop/todo.txt")


@pytest.mark.parametrize("how, allowed", [(TYPED, True), (CLEAR, True), (UNCLEAR, False), (TAPPED, False)],
                         ids=["typed", "clear", "unclear", "tapped"])
def test_only_own_words_allow_for_the_rest_of_the_task(run, only, how, allowed):
    turns, _home = run(("Trash the files on my desktop", how, _sh("ls ~/Desktop")),
                       ("now rename the second one to x.txt", TYPED, RM_TODO))
    assert turns[1].task_id == turns[0].task_id
    assert _rows(turns[1]) == ["in_scope" if allowed else "no_card:out_of_scope" if only else "out_of_scope"]


def test_a_clear_yes_to_an_unclear_lines_card_does_it(run, monkeypatch):
    monkeypatch.setattr(commits, "ONLY", False)
    turns, home = run(LIST, ("delete the second one", UNCLEAR, RM_TODO, "confirm"))
    assert len(C.confirms(turns[1])) == 1 and not C.exists(home, "Desktop/todo.txt")


# -- 116: the engine takes a suggestion's text as the request, for that request only ---------------------------------
@pytest.mark.parametrize("goal, action", [("fill in the form with sam@example.com", ALLOW), ("fill in the form", DENY)])
async def test_the_engine_types_a_detail_only_when_the_request_has_it(goal, action):
    box = Control(1, "textbox", "Email")
    obs = Observation(lane=Lane.DESKTOP, controls=(box,), title="Form", where="Form")
    v = await Safety(None).assess(Command(CommandKind.TYPE, ref=1, text="sam@example.com"), box, obs, Mode.DRIVE, goal)
    assert v.action == action


@pytest.mark.engine_routing
@pytest.mark.parametrize("how, carried", [(TYPED, True), (TAPPED, False)], ids=["typed", "tapped"])
async def test_a_later_turn_never_gets_a_suggestions_words_from_the_engine(how, carried):
    from types import SimpleNamespace

    from backend.companion.engine import entry

    words = "fill in the form with sam@example.com"
    t = tasks.Store().start(words, "files", pill=words if how else "")
    if not how:
        t.add_user_words(words)
    turn = SimpleNamespace(task=t, task_new=False, heard="now press next", resolved=SimpleNamespace(action="continue"))
    assert entry.earlier_request(turn, "now press next") == (words if carried else "")
