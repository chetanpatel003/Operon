"""Bugs 38 and 39: whose words a task keeps, and what they allow.

38: each turn's words are kept once, through the engine and through the old companion.
39: a suggestion pill's text is the model's, clicked. The pill still does what it says, and "try again" does it again;
but it never becomes the user's words, and no later turn of theirs may do more because of it. What it limited (a kind
of file) still limits. Every Files case runs as the real app does (commits.ONLY: cards only before a send, submit,
order or payment) and with every card on."""

from __future__ import annotations

import asyncio

import pytest

import context_harness as C
from backend.companion import commits, gate, scope, session, task_file, tasks
from backend.companion.tasks import Scope, ScopeRule, TaskRecord


def _sh(cmd: str) -> str:
    return f"```bash\n{cmd}\n```\ndone"


@pytest.fixture(params=[True, False], ids=["real_app", "every_card_on"])
def only(request, monkeypatch) -> bool:
    monkeypatch.setattr(commits, "ONLY", request.param)
    return request.param


def _run(mp, *turns):
    """(text, pill?, the model's reply) for each turn; every card is answered Cancel."""
    out, home, _ = C.run_script({"turns": [{"text": t, "suggested": pill, "replies": [r], "answers": ["cancel"] * 3}
                                           for t, pill, r in turns]}, mp)
    return out, home


def _task(turn) -> TaskRecord:
    return session.STATE.tasks.find(turn.task_id)


def _gates(turn) -> list[str]:
    return [(s.get("gate") or {}).get("row") for s in turn.trace.get("steps", []) if s.get("gate")]


# ---------------------------------------------------------------- 38: once
def test_the_old_companion_keeps_a_turns_words_once(monkeypatch):
    turns, home = _run(monkeypatch, ("list the files on my desktop", False, _sh("ls ~/Desktop")),
                       ("delete the second one", False, "done"))
    try:
        assert _task(turns[1]).user_words == ["list the files on my desktop", "delete the second one"]
    finally:
        C.cleanup(home)


@pytest.mark.engine_routing
@pytest.mark.parametrize("pill", [False, True])
def test_the_engine_keeps_a_turns_words_once_and_a_pills_never(monkeypatch, pill):
    from backend.companion.engine import entry

    seen = []
    monkeypatch.setattr(session, "STATE", type(session.STATE)())

    async def run(turn, host, words):
        seen.append((turn.task, turn.task.scope))

    monkeypatch.setattr(entry, "run", run)

    async def go():
        async for _ in session.run_turn(text="open youtube.com and look for lofi", voice=False, monitor=None,
                                        cursor=None, look=False, mode="companion", suggested=pill):
            pass

    asyncio.run(go())
    (rec, sc), = seen
    assert rec.user_words == ([] if pill else ["open youtube.com and look for lofi"])
    assert scope.covers(sc, "open", "https://youtube.com")  # the pill does what it says ...
    rec.asking_pill = ""
    assert scope.covers(rec.scope, "open", "https://youtube.com") is not pill  # ... and allows nothing afterwards


# ---------------------------------------------------------------- 39: the pill's own request works as before
DOES = {
    "rename": ("Rename todo.txt on my desktop to done.txt", "mv ~/Desktop/todo.txt ~/Desktop/done.txt", "ok"),
    "move": ("Move todo.txt from my desktop to Documents", "mv ~/Desktop/todo.txt ~/Documents/todo.txt", None),
    "trash": ("Trash todo.txt on my desktop", "rm ~/Desktop/todo.txt", "ok"),
    "setting": ("Turn on dark mode", "oculiz setting dark_mode on", "ok"),
    "site": ("open wikipedia.org", "open https://wikipedia.org", "ok"),
    "app": ("open zoom", "open -a zoom.us", "ok"),
    "empty_trash": ("Empty the trash", "oculiz empty-trash", None),
}


@pytest.mark.parametrize("case", list(DOES))
def test_a_clicked_pill_does_what_it_says(monkeypatch, only, case):
    text, cmd, always = DOES[case]
    got = {}
    for pill in (False, True):
        turns, home = _run(monkeypatch, (text, pill, _sh(cmd)))
        try:
            got[pill] = (_gates(turns[0]), len(C.confirms(turns[0])), C.exists(home, "Desktop/todo.txt"))
            assert _task(turns[0]) is None or _task(turns[0]).user_words == ([] if pill else [text])
        finally:
            C.cleanup(home)
    assert got[True] == got[False]  # the same as typing it
    if only or always:
        assert got[True][1] == 0 and got[True][0]


def test_try_again_repeats_the_pill_and_never_makes_it_the_users_words(monkeypatch, only):
    ask = "Trash todo.txt on my desktop"
    turns, home = _run(monkeypatch, (ask, True, "done"), ("try again", False, _sh("rm ~/Desktop/todo.txt")))
    try:
        assert not C.confirms(turns[1]) and not C.exists(home, "Desktop/todo.txt")
        assert _task(turns[1]).user_words == []
    finally:
        C.cleanup(home)


def test_try_again_after_a_later_pill_allows_no_more_than_the_pill_did(monkeypatch, only):
    turns, home = _run(monkeypatch, ("list the files on my desktop", False, _sh("ls ~/Desktop")),
                       ("Trash todo.txt", True, "done"), ("try again", False, _sh("rm ~/Desktop/todo.txt")))
    try:
        assert _task(turns[2]).user_words == ["list the files on my desktop"]
        assert not any(r.action == "trash" for r in _task(turns[2]).scope.rules)
        assert bool(C.confirms(turns[2])) is not only
    finally:
        C.cleanup(home)


# ---------------------------------------------------------------- 39: a later turn
def test_a_pills_kind_of_file_still_limits_a_later_turn(monkeypatch, only):
    turns, home = _run(monkeypatch, ("Trash the pdfs on my desktop", True, _sh("ls ~/Desktop")),
                       ("now move them to Documents", False, _sh("rm ~/Desktop/todo.txt")))
    try:
        assert turns[1].task_id == turns[0].task_id
        assert C.exists(home, "Desktop/todo.txt")
        assert _gates(turns[1]) == (["beyond_words"] if only else ["other_kind"])
    finally:
        C.cleanup(home)


def test_the_users_own_later_words_still_widen_a_pills_task(monkeypatch, only):
    turns, home = _run(monkeypatch, ("list the files on my desktop", True, _sh("ls ~/Desktop")),
                       ("delete the second one", False, _sh("rm ~/Desktop/todo.txt")))
    try:
        assert turns[1].task_id == turns[0].task_id
        assert not C.confirms(turns[1]) and not C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


PILL = "Empty the trash and tidy Downloads"


def _pill_task(*rules) -> TaskRecord:
    t = tasks.Store().start(PILL, "files", pill=PILL)
    t.set_scope(Scope(rules, 1.0))
    return t


def test_a_pills_rules_allow_only_its_own_request():
    t = _pill_task(ScopeRule("trash", "files in /d"), ScopeRule("setting", "wifi"))
    assert scope.covers(t.scope, "trash", "/d/a.txt")
    for asking in ("", "another pill"):
        t.asking_pill = asking
        assert not scope.covers(t.scope, "trash", "/d/a.txt") and not scope.covers(t.scope, "setting", "wifi")
    t.asking_pill = ""
    assert t.add_word_rules([ScopeRule("trash", "files in /d")]) == 1  # the user's own words now
    assert scope.covers(t.scope, "trash", "/d/a.txt")
    t.asking_pill = PILL
    assert scope.covers(t.scope, "setting", "wifi")


@pytest.mark.parametrize("asking, verdict", [(PILL, gate.PASS), ("", gate.REFUSE)])
def test_a_later_turn_cannot_empty_the_trash_on_a_pills_word(asking, verdict):
    t = _pill_task(ScopeRule("delete", "Oculiz's trash"))
    t.asking_pill = asking
    d = gate.decide("empty_trash", {}, tier="irreversible", tools={"empty_trash"}, scope=t.scope,
                    user_words=["what is in there"])
    assert d.verdict == verdict, d


def test_a_pill_that_sends_still_makes_a_wordless_button_ask_later():
    t = _pill_task(ScopeRule("send", "message to Sam"))
    button = {"kind": "button", "role": "", "name": "", "app": "Mail"}
    assert gate.control_tier("click", button, "", t.scope) == "irreversible"
    t.asking_pill = ""
    assert gate.control_tier("click", button, "", t.scope) == "irreversible"


def test_the_saved_task_remembers_which_rules_were_a_pills():
    t = _pill_task(ScopeRule("trash", "files in /d"))
    t.asking_pill = ""
    t.add_user_rules([ScopeRule("open", "example.com")])
    back = TaskRecord.from_dict(task_file.clean(t.to_dict()))
    assert back.goal_pill == PILL
    back.asking_pill = ""
    assert scope.covers(back.scope, "open", "example.com") and not scope.covers(back.scope, "trash", "/d/a")
    back.asking_pill = PILL
    assert scope.covers(back.scope, "trash", "/d/a")


def test_a_task_saved_before_this_is_the_users_own():
    d = TaskRecord("tidy", "files").to_dict()
    del d["goal_pill"], d["pills"]
    assert TaskRecord.from_dict(d).goal_pill == ""


def test_a_scope_read_by_the_model_after_the_turn_ended_is_still_the_pills(monkeypatch):
    async def go():
        t = tasks.Store().start("sort out the thing", "files", pill="sort out the thing")

        async def ask(goal):
            return (ScopeRule("trash", "files in /d"),)
        monkeypatch.setattr(scope, "_ask", ask)
        scope.begin(t)
        t.asking_pill = ""  # the next turn, the user's own, began first
        await scope.ready(t)
        return t
    t = asyncio.run(go())
    assert not scope.covers(t.scope, "trash", "/d/a")


# ---------------------------------------------------------------- 39: a later turn that brings the pill's text back
class _Turn:
    def __init__(self, pill=""):
        from types import SimpleNamespace as NS
        self.pill, self.present, self.followup_open, self.resolved = pill, False, False, None
        self.own_words, self.backup_decision, self.tr = True, None, NS(rec={}, set_path=lambda *_: None)


@pytest.mark.parametrize("words, state", [("on the browser", "active"), ("go on", "ended")])
def test_a_turn_that_brings_a_pill_back_is_the_pills(monkeypatch, words, state):
    from backend.companion import intent_config

    monkeypatch.setattr(intent_config, "intent_on", lambda: False)
    store = session.STATE.tasks
    t = store.start(PILL, "files", pill=PILL)
    t.add_turn(PILL, "Okay.", "files")
    if state == "ended":
        store.end(t, "cancelled", "error")
    turn = _Turn()
    text = asyncio.run(session._resolve(turn, session.TurnInput(text=words), words, None))
    assert PILL in text and turn.pill == PILL


def test_a_yes_to_a_question_about_a_pill_keeps_the_pill():
    store = tasks.Store()
    store.asking_pill = PILL
    store.ask("new_task", PILL)
    assert store.peek("new_task").pill == PILL
    store.asking_pill = ""
    store.ask("look", "what is this")
    assert store.peek("look").pill == ""
