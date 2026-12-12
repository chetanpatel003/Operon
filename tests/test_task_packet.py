"""F105 step c: one context packet per task (backend/companion/packet.py), for every profile, Files included.
The goal (the user's words, never cut) and the state are pinned; lists, turns, other tasks' titles and remembered
facts have budgets and one fixed trim order; the Files packet stays under packet.FILES_CAP (300 tokens; the whole prompt's 2,000 is phase 9.1's); each
section's size is traced, for Files too."""

from __future__ import annotations

import pytest

import context_harness as C
from backend.companion import packet, tasks

LONG_GOAL = ("find every invoice from the plumbing company that came in over the summer and put them together in "
             "one folder called plumbing so I can send them to my accountant next week")


def _task(store, goal=LONG_GOAL, lists=3, rows=200, turns=12):
    t = store.start(goal, "files")
    for i in range(lists):
        t.add_list("search", [f"/h/Downloads/invoice-{i}-{j} from the plumbing company.pdf" for j in range(rows)],
                   total=rows)
    for i in range(turns):
        t.add_turn(f"request number {i} " * 20, f"answer number {i} " * 40, "files")
    t.add_file("/h/Downloads/invoice-0-1 from the plumbing company.pdf")
    t.ended_on = "confirm"
    return t


def test_the_files_packet_fits_its_cap_and_never_cuts_the_goal_or_state():
    store = tasks.Store()
    for i in range(3):
        store.start(f"an earlier task about topic number {i} " * 3, "query")
    t = _task(store)
    pk = packet.build(t, store, "files", home="/h", memory="- likes dark mode\n" * 80)
    s = pk.sizes()
    assert s["total"] <= packet.FILES_CAP, s
    assert pk.goal == LONG_GOAL and LONG_GOAL in pk.render_files()  # never cut to 80 characters
    assert pk.state.startswith("turn 13 of this task") and "ended on a card" in pk.state
    assert pk.lists and pk.lists[-1]["rows"][0].startswith("~/Downloads/invoice-2-0")  # the newest list, numbered
    assert s["lists"] <= packet.BUDGETS["files"].lists and s["turns"] <= packet.BUDGETS["files"].turns
    assert len(pk.others) == 3 and all(len(x) <= tasks.TITLE_MAX + 1 for x in pk.others)


def test_the_trim_order_is_fixed_and_spares_goal_and_state():
    store = tasks.Store()
    t = _task(store)
    pk = packet.build(t, store, "files", home="/h", memory="")
    pk.fit(packet.Budget(lists=0, turns=0, older=0, others=0, memory=0, total=1))
    assert pk.goal == LONG_GOAL and pk.state  # over a 1-token total, only the pinned sections are left
    # follow-ups PR 1: the latest turn is pinned too (never cut); every older one goes
    assert not pk.lists and len(pk.turns) == 1 and not pk.older and not pk.others
    first = list(dict.fromkeys(pk.trimmed))  # the order each section was first trimmed in
    assert first == [n for n in packet.TRIM_ORDER if n in first], pk.trimmed


def test_other_tasks_reach_the_packet_as_titles_only():
    store = tasks.Store()
    old = _task(store, goal="show my pdfs in downloads", lists=1, rows=5, turns=2)
    new = store.start("how do I change my wallpaper", "query")
    pk = packet.build(new, store, "query", memory="")
    text = "\n".join(pk.sections().values())
    assert "show my pdfs in downloads" in text  # its title
    assert "invoice-0" not in text and "request number" not in text  # never its lists or turns
    assert old.state == "paused"


def test_a_six_turn_files_task_keeps_its_goal_and_lists_at_turn_six(monkeypatch):
    goal = "list the files in my downloads"
    script = {"turns": [
        {"text": goal, "replies": ["```bash\nls ~/Downloads\n```\ndone"]},
        {"text": "and the pdfs in documents?", "replies": ["```bash\nfind ~/Documents -iname '*.pdf'\n```\ndone"]},
        {"text": "open the second one", "replies": ["```bash\nopen ~/Documents/contract.pdf\n```\ndone"]},
        {"text": "also list my desktop", "replies": ["```bash\nls ~/Desktop\n```\ndone"]},
        {"text": "open it again", "replies": ["```bash\nopen ~/Documents/contract.pdf\n```\ndone"]},
        {"text": "delete the third one", "replies": ["done"], "answers": ["cancel"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert len({t.task_id for t in turns}) == 1, [t.resolver for t in turns]
        sixth = turns[5]
        prompt = sixth.calls[0]["user"]
        assert f"TASK (the user's goal, in their words): {goal}" in prompt
        assert "LISTS SHOWN IN THIS TASK" in prompt and "~/Downloads/" in prompt and "~/Desktop/" in prompt
        assert "STATE: turn 6 of this task" in prompt
        ctx = sixth.trace["context"]
        assert ctx["task"] <= packet.FILES_CAP and ctx["task_goal"] > 0 and ctx["task_lists"] > 0, ctx
    finally:
        C.cleanup(home)


@pytest.mark.parametrize("profile", ["query", "look", "guide"])
def test_every_profile_has_a_budget(profile):
    assert packet.BUDGETS[profile].turns > 0 and packet.BUDGETS[profile].total is None
