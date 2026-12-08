"""F106 step e: the overlay's task chip. The session sends {"type": "task", "title", "new", "back"} once the turn has
its task; the answer card shows the title, "New task" when the resolver starts one and "Back to" when it goes back.
Saying "new task" forces one ("new task" alone sets the active task aside and says so)."""

from __future__ import annotations

from pathlib import Path

import context_harness as C
from backend.companion import session

FRONT = Path(__file__).resolve().parents[1] / "frontend"


def _chip(r):
    return [e for e in r.events if e.get("type") == "task"]


def test_the_chip_shows_new_task_then_the_same_title(monkeypatch):
    script = {"turns": [
        {"text": "list the files on my desktop", "replies": ["```bash\nls ~/Desktop\n```\ndone"]},
        {"text": "open the second one", "replies": ["done"]},
        {"text": "what is the capital of peru", "replies": ['say("Lima.")']},
        {"text": "back to my desktop files", "replies": ["done"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        a, b, c, d = (_chip(t)[-1] for t in turns)
        assert a == {"type": "task", "title": "list the files on my desktop", "new": True, "back": False}
        assert b == {"type": "task", "title": "list the files on my desktop", "new": False, "back": False}
        assert c["new"] and c["title"] == "what is the capital of peru"
        assert d == {"type": "task", "title": "list the files on my desktop", "new": False, "back": True}
    finally:
        C.cleanup(home)


def test_saying_new_task_forces_one(monkeypatch):
    script = {"turns": [
        {"text": "list the files on my desktop", "replies": ["```bash\nls ~/Desktop\n```\ndone"]},
        {"text": "new task", "replies": []},
        {"text": "open it", "replies": ["done"]},
        {"text": "new task: list the files on my desktop", "replies": ["```bash\nls ~/Desktop\n```\ndone"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["rule"] == "words:new_task" and session.NEW_TASK_LINE in turns[1].said
        assert _chip(turns[1])[-1] == {"type": "task", "title": "", "new": True}
        assert turns[2].resolver["rule"] == "no_active" and turns[2].task_id != turns[0].task_id
        assert turns[3].resolver["rule"] == "words:new_task" and _chip(turns[3])[-1]["new"]
        assert turns[3].task_id not in (turns[0].task_id, turns[2].task_id)
        assert all("new task" not in str(c["user"]).lower().split("request (the user's words):")[-1][:20]
                   for c in turns[3].calls)  # the words after "new task" are the request
    finally:
        C.cleanup(home)


def test_the_overlay_draws_the_chip_as_text():
    html = (FRONT / "companion.html").read_text(encoding="utf-8")
    js = (FRONT / "companion.js").read_text(encoding="utf-8")
    css = (FRONT / "companion.css").read_text(encoding="utf-8")
    assert 'class="taskchip hidden"' in html and "#bubble .taskchip" in css
    body = js[js.index("function setTaskChip"):js.index("async function setModelLabel")]
    assert 'case "task":' in js and "setTaskChip(ev)" in js
    assert "textContent" in body and "innerHTML" not in body
    assert '"New task"' in body and '"Back to"' in body
