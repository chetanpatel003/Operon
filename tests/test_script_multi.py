"""Phase 6 item 2 (F48): several commands on one line ("then", ";" or
spacing between calls) all run, and the target is drawn. The cases are the
real lines Gemini Flash-Lite and Llama 4 Scout wrote in the live eval runs
(tests/eval/replies/live-*). Offline."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.companion import script

REPLIES = Path(__file__).resolve().parent / "eval" / "replies"
CONTROLS = [{"id": 12, "kind": "edit", "name": "Email", "rect": [40, 387, 436, 35]},
            {"id": 13, "kind": "button", "name": "Submit", "rect": [40, 604, 91, 35]}]


def _real_lines() -> list[str]:
    out = []
    for f in sorted(REPLIES.glob("live-*/*.json")):
        for call in json.loads(f.read_text(encoding="utf-8"))["calls"]:
            for line in call["text"].splitlines():
                if len(re.findall(r"\b[a-z_]+\(", line)) > 1 and line not in out:
                    out.append(line)
    return out


REAL = _real_lines()


def _parse(line: str) -> list:
    p = script.ScriptParser(1280, 832, CONTROLS)
    return p.feed(line + "\n") + p.close()


def test_the_eval_runs_wrote_such_lines():
    assert len(REAL) >= 10


@pytest.mark.parametrize("line", REAL)
def test_each_real_line_draws_its_target_and_waits(line):
    cmds = _parse(re.sub(r"#@\d+", "#12", line))
    assert [c.cmd for c in cmds] == ["target", "wait_for_user"], line
    if re.search(r"#@?\d+", line):  # a control by number: drawn on that control
        assert cmds[0].args.get("control") == 12
    else:  # by coordinates (live p73): drawn at those points
        assert {"x", "y", "w", "h"} <= set(cmds[0].args), line


@pytest.mark.parametrize("line,want", [
    ('target(#12, "Email"); wait_for_user("Type it")', ["target", "wait_for_user"]),
    ('step(2, 3) say("Now the email.") target(#12, "Email")', ["step", "say", "target"]),
    ('say("Click Submit.") then target(#13, "Submit") then done()', ["say", "target", "done"]),
    ('say("a; b) then c(") ; target(#13, "Submit")', ["say", "target"]),   # joiners inside a string stay text
])
def test_then_semicolons_and_spaces_all_join(line, want):
    assert [c.cmd for c in _parse(line)] == want


@pytest.mark.parametrize("line", [
    'target(#12, "Email") because that is where it goes',   # prose after a call
    'print(x) + foo(y)',                                     # an expression
    'target(#12, "Email") then rm_rf("/")',                  # an unknown command
    'target(#12, "Email") then wait_for_user("unclosed',     # unbalanced
])
def test_anything_else_between_calls_is_still_dropped_never_spoken(line):
    p = script.ScriptParser(1280, 832, CONTROLS)
    assert p.feed(line + "\n") + p.close() == []  # the whole line is dropped, as before
    assert p.dropped
