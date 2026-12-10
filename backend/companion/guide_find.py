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


# F76: a plan's last step that closes or quits the app or window ("Close System Settings",
# "Quit TextEdit", "Press ⌘W", "Click the red button") when the request didn't ask for it:
# the goal was reached a step earlier. Dropped after parsing; the prompt says so too.
_CLOSING_STEP = re.compile(
    r"^\W*(?:(?:then|finally|now)\s+)?(?:(?:click|press|choose|select|use|hit|tap)\s+(?:on\s+)?(?:the\s+)?)?"
    r"(?:close|quit|exit)\b"
    r"|[⌘]\s*[wq]\b|\b(?:cmd|command|ctrl|control)\s*[-+]?\s*[wq]\b|\balt\s*[-+]?\s*f4\b"
    r"|\bred\s+(?:close\s+)?(?:button|dot|circle)\b", re.I)
_ASKS_TO_CLOSE = re.compile(r"\b(?:close|closing|closed|shut)\b|[⌘]\s*w\b", re.I)
_ASKS_TO_QUIT = re.compile(r"\b(?:quit|quitting|exit|exiting)\b|[⌘]\s*q\b", re.I)
_QUITS = re.compile(r"\b(?:quit|exit)\b|[⌘]\s*q\b|\b(?:cmd|command|ctrl|control)\s*[-+]?\s*q\b|\balt\s*[-+]?\s*f4\b", re.I)
_CLOSES_A_WINDOW = re.compile(
    r"\bclose\s+(?:the\s+|this\s+|that\s+|your\s+)?(?:\w+\s+)?(?:window|document|doc|file|tab|sheet|dialog|prompt|panel|pane)s?\b"
    r"|[⌘]\s*w\b|\b(?:cmd|command|ctrl|control)\s*[-+]?\s*w\b|\bred\s+(?:close\s+)?(?:button|dot|circle)\b", re.I)
_CLOSE_WHAT = re.compile(r"\b(?:close|quit|exit)\s+(?:the\s+)?(.+?)(?:\s+(?:app|application|window))?\W*$", re.I)


def is_closing_step(text: str) -> bool:
    return bool(_CLOSING_STEP.search(str(text or "")))


def _asked_for(step: str, request: str) -> bool:
    """Did the request ask for what this closing step does? Quitting or closing an app
    ("Quit TextEdit", "Close System Settings"): only if they said quit/exit, or named the app
    or "app". Closing a window or document (⌘W, "Close the window"): if they said close."""
    req = request or ""
    if _ASKS_TO_QUIT.search(req):
        return True
    if not _ASKS_TO_CLOSE.search(req):
        return False
    if _CLOSES_A_WINDOW.search(step) and not _QUITS.search(step):
        return True
    m = _CLOSE_WHAT.search(step)
    name = _norm(m.group(1)) if m else ""
    low = _norm(req)
    return bool(re.search(r"\b(?:app|application|program)\b", low)) or (
        len(name) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", low) is not None)


def drop_closing_step(plan: list[str], request: str) -> list[str]:
    """The plan without a final close/quit step the request didn't ask for (F76).
    A one-step plan is kept as it is."""
    plan = list(plan or [])
    if len(plan) > 1 and is_closing_step(plan[-1]) and not _asked_for(str(plan[-1]), request):
        return plan[:-1]
    return plan


def step_script(n: int, total: int, say: str, c: dict) -> str:
    return (f"step({n}, {total})\n"
            f"say({_q(say)})\n"
            f"target(#{c['id']}, {_q(_label(c))})\n")


def _planned_line(g, n: int) -> str:
    """The line to say for step n: the plan's own short line when it gave one (F120), else the step's sentence."""
    from . import guide_advance

    return str((guide_advance.meta_for(g, n) or {}).get("say") or "").strip() or _step_text(g, n)


def _step_text(g, n: int) -> str:
    text = g.plan[n - 1] if 0 < n <= len(g.plan or []) else ""
    text = " ".join(str(text).split())
    return text if not text or text[-1] in ".!?" else text + "."


MENU_OPENERS = frozenset({"combobox", "popupbutton", "menubutton", "menu", "menuitem", "button"})
MENU_ITEMS = frozenset({"menuitem", "option"})


def menu_item_names(controls) -> frozenset[str]:
    """The menu items showing (menu bar items included), by name: kept when a target is drawn."""
    return frozenset(_norm(str(c.get("name") or "")) for c in controls or ()
                     if str(c.get("kind") or "") in MENU_ITEMS)


def _opened_item(g, controls: list[dict]) -> dict | None:
    """A menu item the current step names that appeared once its step's control (a pop-up,
    a menu) was clicked; None when there's none."""
    if not g.current or g.current > len(g.plan or []):
        return None
    fp = g.target_fp or {}
    role = str(fp.get("role") or fp.get("kind") or "")
    if role not in MENU_OPENERS:
        return None
    # Names already ringed at this step (a menu that stays open must not send us back).
    step, seen = getattr(g, "opened_seen", (0, set()))
    if step != g.current:
        seen = set()
    # Only items that weren't showing when the step's control was ringed: the menu its click
    # opened (the menu bar's "View" is always there).
    seen = seen | {_norm(str(fp.get("name") or ""))} | set(getattr(g, "items_at_target", ()) or ())
    g.opened_seen = (g.current, seen)
    items = [c for c in controls if str(c.get("kind") or "") in MENU_ITEMS
             and _norm(str(c.get("name") or "")) not in seen]
    return plan_step_control(g.plan[g.current - 1], items) if items else None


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
    if not PLAN_STEP_MATCH or not g.plan:
        return None
    opened = _opened_item(g, controls)
    if opened is not None:
        # The click opened a menu and the current step names one of its items ("Choose Desktop
        # from the Where menu"): that item is the rest of this step, not the next step.
        n = max(1, g.current)
        return step_script(n, total, _step_text(g, n), opened), "name", opened, 1.0
    if g.current >= len(g.plan):
        return None  # after the last planned step the model says whether it's done
    n = g.current + 1
    c = plan_step_control(g.plan[n - 1], controls)
    if c is None:
        return None
    if any(plan_step_control(later, [c]) is not None for later in g.plan[n:]):
        # F69: a later step names this control too ("Choose Desktop as the save location",
        # then "Click Save"): going to it now could skip the step in between. Ask the model.
        return None
    return step_script(n, total, _planned_line(g, n), c), "name", c, 1.0
