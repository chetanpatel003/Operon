"""G4: file and settings tasks from the engine. The planner's `files "<task>"` line hands the task to the Files
terminal through the old Files lane's own hand-off (session._files_now: _files_prep, then the FILES profile's loop),
in every mode, dry run included (Files never touches the screen; it has its own gate, cards and undo). The user's own
words stay the request. Fakes only; made-up names."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import loop as agent_loop, profiles, session
from backend.companion.engine import entry
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import SYSTEM, ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver


class Files:
    def __init__(self, outcome="answered"):
        self.outcome, self.asked = outcome, []

    async def run(self, what, work=False, screen=False):
        self.asked.append(what)
        return {"outcome": self.outcome, "said": ["Moved 3 files."], "ended": "done"}


@pytest.mark.parametrize("driver", [mail_driver, NoWindow])
async def test_a_files_line_hands_the_task_to_files_in_a_dry_run_and_never_touches_the_screen(driver):
    d = driver()
    f = Files()
    e = Engine(goal="tidy the Quarkle folder", driver=d, planner=ScriptedPlanner(['files "tidy the Quarkle folder"\n']),
               host=RecHost(), actor=DirectActor(d), files=f)
    res = await e.run()
    assert res.mode == Mode.DRY_RUN and res.outcome == DONE and res.line == ""  # Files said its own lines
    assert f.asked == ["tidy the Quarkle folder"] and e.actor.calls == []
    phases = [r["phase"] for r in e.trace.records if r["event"] == "files"]
    assert phases == ["start", "end"]


async def test_a_files_error_is_explained():
    res = await Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner(['files "x"\n']), host=RecHost(),
                       actor=DirectActor(mail_driver()), files=Files("error")).run()
    assert res.outcome == FAILED and res.line


async def test_without_files_the_line_is_a_bad_line():
    plan = ScriptedPlanner(['files "x"\n', 'done "ok"\n'])
    e = Engine(goal="x", driver=mail_driver(), planner=plan, host=RecHost(), actor=DirectActor(mail_driver()))
    await e.run()
    assert e._bad == 1


def test_the_planner_knows_when_to_use_files():
    assert 'files "the task"' in SYSTEM and "dark mode on" in SYSTEM and "Quarkle" in SYSTEM  # made-up names


# -- the hand-off reuses the old Files lane ----------------------------------------------------------------------------

async def test_files_host_goes_through_the_old_files_lanes_own_hand_off(monkeypatch):
    from backend.companion import trace

    seen = {}

    async def run_loop(profile, turn, host):
        seen["profile"] = profile
        seen["words"] = turn.user_text
        seen["files_now"] = turn.files_now
        turn.said_lines.append("Moved 3 files.")
        turn.tinfo["outcome"] = "answered"
        turn.tr.rec["terminal"] = {"ended": "done"}

    async def files_prep(turn, text, rule=""):
        seen["prep"] = text

    monkeypatch.setattr(agent_loop, "run_loop", run_loop)
    monkeypatch.setattr(session, "_files_prep", files_prep)
    t = SimpleNamespace(user_text="tidy my desktop please", files_now=None, cancel=SimpleNamespace(is_set=lambda: False),
                        task=None, said_lines=[], tinfo={}, tr=trace.Trace("t-g4", "type", False), see=True, shot=None)
    out = await entry.FilesHost(t, None).run("tidy the desktop")
    assert seen["profile"] is profiles.FILES and seen["prep"] == "tidy my desktop please"
    assert seen["words"] == "tidy my desktop please"  # the user's own words stay the request
    assert out == {"outcome": "answered", "said": ["Moved 3 files."], "ended": "done"}
    assert t.files_now is None and t.tr.rec["path"] == "engine"


def test_files_host_reuses_files_now_not_a_copy():
    import inspect

    src = inspect.getsource(entry.FilesHost)
    code = src.split('"""', 2)[2]
    assert "session._files_now(t)" in code and "run_loop(" not in code and "from ..terminal" not in code
