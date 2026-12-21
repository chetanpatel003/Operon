"""Personal memory (what's picked up, what isn't, switching it off), the
writing-style profile, and automation schedules."""

import datetime as dt
import json

import pytest

from backend import automations, memory


@pytest.fixture(autouse=True)
def _memory_switched_on(monkeypatch):
    """Memory is off for launch (memory.ENABLED); these tests keep the stored code working."""
    monkeypatch.setattr(memory, "ENABLED", True)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(memory, "_style_cache", None)
    yield tmp_path


@pytest.mark.parametrize("text,expected", [
    ("Remember that I bill clients in GBP", "I bill clients in GBP"),
    ("my name is Sam Carter and I need help", "Name: Sam Carter"),
    ("I am an accountant at Northwind Traders", "Role: accountant at Northwind Traders"),
    ("i'm a product manager", "Role: product manager"),
    ("I work at Contoso Ltd on payroll", "Works at Contoso Ltd"),
    ("I'm based in Toronto, Canada", "Based in Toronto, Canada"),
    ("I prefer bullet points over long paragraphs.", "Prefers bullet points over long paragraphs"),
])
def test_learns_facts(text, expected):
    assert [i["text"] for i in memory.learn_from(text)] == [expected]


@pytest.mark.parametrize("text", ["Call me back later please", "I'm a bit tired today", "remind me to call John",
                                  "What's the capital of France?"])
def test_ignores_non_facts(text):
    assert memory.learn_from(text) == []


def test_keyed_facts_replace_and_dedupe():
    memory.learn_from("I'm an engineer")
    memory.learn_from("I'm a designer")
    memory.learn_from("Remember that invoices go out on the 1st")
    memory.learn_from("remember that invoices go out on the 1st")
    texts = [i["text"] for i in memory.state()["items"]]
    assert texts.count("Role: designer") == 1 and "Role: engineer" not in texts
    assert sum(1 for t in texts if "invoices go out" in t.lower()) == 1


def test_off_means_off():
    memory.set_flags(enabled=False)
    assert memory.learn_from("Remember that I like tea") == []
    memory.add("Something", "you")
    assert memory.prompt_block() == ""
    memory.set_flags(enabled=True)
    assert "Something" in memory.prompt_block()


def test_remove_and_clear():
    a = memory.add("Fact one")
    memory.add("Fact two")
    assert memory.remove(a["id"])
    assert [i["text"] for i in memory.state()["items"]] == ["Fact two"]
    memory.clear()
    assert memory.state()["items"] == []


def _write_chats(tmp_path, texts):
    folder = tmp_path / "conversations"
    folder.mkdir(exist_ok=True)
    msgs = [{"role": "user", "text": t} for t in texts]
    (folder / "c1.json").write_text(json.dumps({"id": "c1", "messages": msgs}), encoding="utf-8")


def test_writing_style(tmp_path):
    assert memory.writing_style()["ready"] is False
    texts = [f"Hi team, I've finished the colour review for batch {i}. We'll organise the next one soon. Cheers" for i in range(16)]
    _write_chats(tmp_path, texts)
    memory._style_cache = None
    prof = memory.writing_style()
    assert prof["ready"]
    joined = " ".join(prof["traits"])
    assert "British spelling" in joined and "contractions" in joined and "Cheers" in joined
    assert memory.style_block("draft an email to the team") != ""
    assert memory.style_block("what is 2+2") == ""
    memory.set_flags(write_like_me=False)
    assert memory.style_block("draft an email to the team") == ""


def test_schedules():
    base = dt.datetime(2026, 12, 1, 16, 0).timestamp()  # a Tuesday afternoon
    nxt = lambda s: dt.datetime.fromtimestamp(automations.next_run(automations._clean_schedule(s), base))  # noqa: E731
    assert nxt({"kind": "daily", "time": "09:00"}) == dt.datetime(2026, 12, 2, 9, 0)
    assert nxt({"kind": "daily", "time": "18:00"}) == dt.datetime(2026, 12, 1, 18, 0)
    assert nxt({"kind": "weekdays", "time": "09:00"}).weekday() < 5
    assert nxt({"kind": "weekly", "time": "08:00", "day": 0}) == dt.datetime(2026, 12, 7, 8, 0)
    assert nxt({"kind": "monthly", "time": "07:15", "date": 31}).day == 28  # clamped so it fires every month
    sat = dt.datetime(2026, 12, 5, 10, 0).timestamp()
    assert dt.datetime.fromtimestamp(automations.next_run({"kind": "weekdays", "time": "09:00"}, sat)).weekday() == 0


def test_automation_crud():
    with pytest.raises(ValueError):
        automations.create("x", "short", {})
    a = automations.create("Morning brief", "Summarise the news about solar power", {"kind": "weekdays", "time": "08:30"}, "research")
    assert a["when"] == "Weekdays at 08:30" and a["enabled"]
    assert automations.update(a["id"], enabled=False)["enabled"] is False
    assert automations.update(a["id"], schedule={"kind": "weekly", "time": "10:00", "day": 2})["when"] == "Every Wednesday at 10:00"
    assert automations.delete(a["id"]) and automations.list_all() == []
