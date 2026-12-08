"""F105/F106 step f: the context eval in the suite (offline, scripted model, fake brain). Every script gives each
turn the right task, and the model label is used on at most 10% of turns."""

from __future__ import annotations

import context_eval as E


def test_there_are_about_30_scripts_covering_every_case():
    scripts = E.load()
    assert 28 <= len(scripts) <= 40
    groups = {s["group"] for s in scripts}
    assert {"follow-up", "switch", "back", "it-after-switch", "hand-off", "undo", "card", "real"} <= groups
    assert len(scripts) >= 34


def test_every_script_uses_the_right_task(monkeypatch):
    results = []
    for s in E.load():
        with monkeypatch.context() as mp:
            mp.setenv("OCULIZ_FAKE_BRAIN", "1")
            results.append(E.run_one(s, mp))
    summary = E.summary(results)
    assert summary["failed"] == {}, summary["failed"]
    assert summary["turns_right"] == summary["turns"]
    assert summary["label_rate"] <= E.LABEL_MAX, summary
