"""Phase 6 (b): a Guide step found without a model call.

Two cases, both on a fresh look at the screen, never by a saved position:

* **The same step again** (the user clicked off the target, or scrolled): the
  step's control is found again by its fingerprint (C2) and shown again.
* **The next plan step**, when its text names exactly one control on screen
  by its exact name ("Click Dark", "Choose New Folder"): that control is
  the target, and the plan's own text is spoken. Kept only if the live eval
  shows success doesn't drop (PLAN_STEP_MATCH).

Everything else (a typing step, a name on two controls, nothing named, a
control a later plan step also names (F69: it could skip a step), the "is
it done?" turn after the last planned step) still asks the model. The
trace records which way the turn found its target: `find_path` is
fingerprint, name or model.
"""

from __future__ import annotations

import json
import re

from .platform import fingerprint

# The plan-step name match speaks the plan's text instead of a model-written
# line (user's decision, 6 Dec 2026): on only while the live eval supports it.
PLAN_STEP_MATCH = True

# Controls a plan step may name for a click. Text fields need the model (what
# to type, where to find it).
CLICKABLE = frozenset({"button", "menuitem", "radio", "checkbox", "tab", "combobox", "link"})
DONE_STATES = frozenset({"selected", "checked"})
OFF_TARGET_LINE = "That wasn't it."


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _q(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _label(c: dict) -> str:
    return " ".join(str(c.get("name") or "here").split())[:40]


def same_step(fp: dict | None, controls: list[dict]) -> tuple[dict, float] | None:
    """The current step's control on a fresh look, by fingerprint."""
    return fingerprint.find(fp, controls)


def plan_step_control(text: str, controls: list[dict]) -> dict | None:
    """The one control a plan step's text names by its exact name, or None:
    no name, two names, a name on two controls, a text field, or a control
    that is disabled, hidden or already selected (then the model decides
    whether the step is needed)."""
    t = _norm(text)
    if not t:
        return None
    named: dict[str, list[dict]] = {}
    for c in controls:
        n = _norm(str(c.get("name") or ""))
        if len(n) < 2 or not re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", t):
            continue
        named.setdefault(n, []).append(c)
    # "Chart" inside "Chart Style": the longer name is the one meant.
    names = [n for n in named if not any(n != m and re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", m)
                                         for m in named)]
    if len(names) != 1 or len(named[names[0]]) != 1:
        return None
    c = named[names[0]][0]
    state = set(c.get("state") or [])
    if (str(c.get("kind") or "") not in CLICKABLE or not c.get("enabled", True)
            or "hidden" in state or state & DONE_STATES):
        return None
    return c


def step_script(n: int, total: int, say: str, c: dict) -> str:
    return (f"step({n}, {total})\n"
            f"say({_q(say)})\n"
            f"target(#{c['id']}, {_q(_label(c))})\n")


def _step_text(g, n: int) -> str:
    text = g.plan[n - 1] if 0 < n <= len(g.plan or []) else ""
    text = " ".join(str(text).split())
    return text if not text or text[-1] in ".!?" else text + "."


def local_step(g, clicked: dict | None, controls: list[dict]) -> tuple[str, str, dict, float] | None:
    """(script, find_path, control, score) for a Guide continuation that
    needs no model, or None."""
    if g is None or g.skill or g.handed_step is not None or not controls:
        return None
    total = len(g.plan or []) or max(1, g.current)
    off = bool(clicked) and not clicked.get("on_target")
    if off or (clicked and clicked.get("scrolled")):
        hit = same_step(g.target_fp, controls)
        if hit is None:
            return None
        c, score = hit
        n = max(1, g.current)
        say = _step_text(g, n) or f"Click {_label(c)}."
        if off and not clicked.get("scrolled"):
            say = f"{OFF_TARGET_LINE} {say}"
        return step_script(n, total, say, c), "fingerprint", c, score
    if not PLAN_STEP_MATCH or not g.plan or g.current >= len(g.plan):
        return None  # after the last planned step the model says whether it's done
    n = g.current + 1
    c = plan_step_control(g.plan[n - 1], controls)
    if c is None:
        return None
    if any(plan_step_control(later, [c]) is not None for later in g.plan[n:]):
        # F69: a later step names this control too ("Choose Desktop as the save location",
        # then "Click Save"): going to it now could skip the step in between. Ask the model.
        return None
    return step_script(n, total, _step_text(g, n), c), "name", c, 1.0
