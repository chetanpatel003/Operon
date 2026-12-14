"""The router: one lead profile per request, and whether the screen is
captured (docs/companion-architecture.md, section 3).

Pure functions over a Request: no OS calls, no disk, no model. The rules,
in order, are in router_rules.py. Stage 2 (the Query model's need_screen)
happens in the loop's check step.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from . import intent
from . import router_rules as rules


@dataclass(frozen=True)
class Request:
    text: str = ""
    voice: bool = False
    present: bool = False
    look: bool = False             # the user pressed "Look at my screen"
    continue_guide: bool = False   # the overlay's turn after the user's click
    skill_start: bool = False      # a taught skill starts now
    skill: bool = False            # a taught skill is being replayed
    skill_finished: bool = False   # ... and has no steps left
    guide_active: bool = False     # a walkthrough is under way
    pending_look: str = ""         # the question asked before "Do you mean your screen?"
    guide_goal: str = ""           # what the walkthrough under way is for
    pending_new_task: str = ""     # the request asked about with "Stop that and ... instead?" (F26)
    pending_guide: str = ""        # the question Look offered to walk through (F16)
    has_history: bool = False
    since_look_s: float = math.inf
    recent_tasks: tuple = ()       # one-line summaries of the last 3 finished tasks (phase 3; carried, no rule yet)
    can_undo: bool = False         # an action can be taken back ("undo that", phase 4)
    files_automation: bool = False  # F97: ... and it was about an automation ("pause it", "delete that")
    files_recent: bool = False     # the last task was a Files task, a moment ago ("open it again", phase 8)
    plan_waiting: tuple = ()       # F107: a plan shown and not started (its steps), so "start" starts it
    autopilot: bool = False        # UIX-A: the setting autopilot_enabled is on (UIX-Z sets it from settings); off: no autopilot rule
    autopilot_off: str = "files"  # Part A (F262): settings.autopilot_off_mode(), "files" or "line"


@dataclass(frozen=True)
class Shortcut:
    name: str      # model_switch, bye, teach, skill
    value: object  # what the rule's test returned (e.g. model_command's (choice, rest))


@dataclass(frozen=True)
class Route:
    profile: str           # query, look, guide, or "none" when asking
    capture: bool
    rule: str              # why this profile
    capture_rule: str      # why it captures (or "none")
    text: str              # the request to answer (a "yes" becomes the question it answered)
    ask: str = ""          # the one short question to ask instead, when unclear
    ends_guide: bool = False  # the walkthrough under way ends first (a "yes" to a new task, F26)
    line: str = ""            # UIX-R R10: a line written by code, said instead of any model call (setting_off)
    routed: str = ""          # ask:new_task answered yes: the rule that routed the new request


def shortcut(req: Request, after: str = "") -> Shortcut | None:
    """The first shortcut that applies. `after`: only those after that one
    (a model switch's remaining words are checked against the rest)."""
    names = [n for n, _ in rules.SHORTCUTS]
    start = names.index(after) + 1 if after in names else 0
    for name, test in rules.SHORTCUTS[start:]:
        v = test(req)
        if v:
            return Shortcut(name, v)
    return None


FALLBACK = "model:fallback"


def wants_fallback(req: Request, rt: Route) -> str:
    """Whether to ask the light model (F31): "default" when no rule placed the
    request (it fell to Query by default) and its words leave it open;
    "walkthrough" when, during a walkthrough, the words couldn't tell an
    aside from a new task. "" for every clear case."""
    if rt.rule == "no_screen_rule" and not req.present and rules.unplaced(req.text):
        return "default"
    if rt.rule == "ask:new_task" and rt.capture_rule == "unsure":
        return "walkthrough"
    return ""


def with_label(req: Request, rt: Route, label: str | None, kind: str) -> Route:
    """The route after the fallback's label. No label (timeout, junk): today's default."""
    if not label:
        return rt
    if kind == "default":
        if label == "look":
            return Route(profile="look", capture=True, rule=FALLBACK, capture_rule=FALLBACK, text=rt.text)
        if label == "guide":
            return Route(profile="guide", capture=True, rule=FALLBACK, capture_rule=FALLBACK, text=rt.text)
        if label == "files":  # phase 8 (F79): something to do on the computer, without the screen
            return Route(profile="files", capture=False, rule=FALLBACK, capture_rule="none:files", text=rt.text)
        return replace(rt, rule=FALLBACK)  # query (new_task / aside mean nothing without a walkthrough)
    if kind == "walkthrough" and label == "aside":  # it stays in the walkthrough, which answers it
        return Route(profile="guide", capture=True, rule=FALLBACK, capture_rule="guide_active", text=rt.text)
    return replace(rt, rule=FALLBACK)  # a new task (or anything else): ask first, as today


def route(req: Request) -> Route:
    # F26: the answer to "Stop that and <new request> instead?"
    if req.pending_new_task:
        answer = rules.new_task_answer(req.text)
        if answer == "yes":  # end the walkthrough; the new request is routed fresh
            fresh = route(replace(req, text=req.pending_new_task, pending_new_task="", guide_active=False,
                                  guide_goal=""))
            if fresh.ask:
                return replace(fresh, ends_guide=True)
            return replace(fresh, rule="ask:new_task", routed=fresh.rule, ends_guide=True)
        if answer == "no":  # carry on with the walkthrough: the same step again
            return Route(profile="guide", capture=True, rule="ask:new_task:no", capture_rule="guide_active",
                         text=rules.CARRY_ON)
        req = replace(req, pending_new_task="")  # neither: these words are the request
    # F107: a plan shown and not started: "guide me through it", "start" start it at step 1, by rule.
    if (req.guide_active and req.plan_waiting and not req.continue_guide and not req.present
            and not req.skill_start and rules.start_plan(req.text)):
        return Route(profile="guide", capture=True, rule="words:start_plan", capture_rule="guide_active",
                     text=rules.START_PLAN.format(first=req.plan_waiting[0], total=len(req.plan_waiting)))
    # F26: during a walkthrough, an aside stays in it; a new task (or unclear words) asks first.
    if req.guide_active and req.text and not req.continue_guide and not req.present and not req.skill_start:
        kind, why = rules.walkthrough_request(req.text)
        if kind != "aside":
            return Route(profile="none", capture=False, rule="ask:new_task", capture_rule=why, text=req.text,
                         ask=rules.new_task_question(req.guide_goal, req.text))
    text = req.text
    if rules._free(req) and rules.files_words.play_request(text):
        # PR D1: "play X on youtube / spotify" (or "play X": YouTube): code finds the thing and plays it (play.py)
        return Route(profile="play", capture=False, rule="words:play_media", capture_rule="none:play", text=text)
    if rules._free(req):
        hit = rules.files_words.connected_open(text)
        if hit is not None:
            from . import connected

            if connected.ready_cached(hit[0]):
                # PR D2: the user's connected Gmail or Drive first (connected.open_run); not connected: as before
                return Route(profile="connected", capture=False, rule="words:open_connected",
                             capture_rule="none:connected", text=text)
    files = next((n for n, t in rules.FILES if t(req)), None)
    # R10: Files' open_site rule caught "find flights ... on http://host/page" (a task with a URL) before Autopilot,
    # on and off (F264); a task on a page given by its address (rules.page_task) now goes past it. "open youtube", "open
    # http://…" and "open X on youtube" still open by rule.
    ap_files = (None, "words:files_do") if files != "words:open_site" or not rules.page_task(text) else (files,)
    if not req.autopilot and files in ap_files:
        # R10 (F262): what the rule below would route to Autopilot if the setting were on: it is off, said by code
        off = next((n for n, t in rules.AUTOPILOT_OFF if t(req)), None)
        if off:
            from .autopilot import errors as ap_errors

            if req.autopilot_off == "line":
                return Route(profile="none", capture=False, rule=off, capture_rule="none", text=text,
                             line=ap_errors.line(ap_errors.SETTING_OFF))
            # "files" (default): the line, then Files does what opening can do (no clicks inside pages)
            return Route(profile="files", capture=False, rule=off, capture_rule="none:files", text=text,
                         line=ap_errors.line(ap_errors.SETTING_OFF))
    if req.autopilot and files in ap_files:
        # UIX-A: a task on a website that Files can't do (only while the setting is on); an unclear one asks.
        ap = next((n for n, t in rules.AUTOPILOT if t(req)), None)
        if ap:
            return Route(profile="autopilot", capture=False, rule=ap, capture_rule="none:autopilot", text=text)
        for name, test, question in rules.AUTOPILOT_ASK:
            if test(req):
                return Route(profile="none", capture=False, rule=name, capture_rule="none", text=text, ask=question)
    if files:
        return Route(profile="files", capture=False, rule=files, capture_rule="none:files", text=text)
    # Part A (item 4): an order ("give me …", "play something else", "… chala do") is never chat only: one about
    # something not on screen goes to Files; one about the screen ("play this") looks, below.
    order = rules._free(req) and rules.order(text)
    if order and not rules.screen_ref(text) and not intent.action_on_screen(text) and not intent.wants_send(text):
        return Route(profile="files", capture=False, rule="words:order", capture_rule="none:files", text=text)
    capture_rule = "none"
    if not any(test(req) for _, test in rules.NO_CAPTURE):
        for name, test in rules.CAPTURE:
            if test(req):
                capture_rule = name
                break
    else:
        capture_rule = "none:" + next(n for n, t in rules.NO_CAPTURE if t(req))
    if order and capture_rule == "none":
        capture_rule = "words:order_on_screen"  # "give me that one": about the screen, so look (never Query)
    capture = not capture_rule.startswith("none")
    if capture_rule == "yes_to_look":
        text = req.pending_look  # "yes, take a look" answers the earlier question
    elif capture_rule == "yes_to_guide":
        text = req.pending_guide  # "yes, walk me through it": Guide on the question Look answered
    skill = req.skill or req.skill_start
    if not capture and not skill:
        for name, test, question in rules.ASK:
            if test(req):
                return Route(profile="none", capture=False, rule=name, capture_rule=capture_rule, text=text,
                             ask=question)
        return Route(profile="query", capture=False, rule="no_screen_rule", capture_rule=capture_rule, text=text)
    never = next((n for n, t in rules.GUIDE_NEVER if t(req)), None)
    guide = None if never else next((n for n, t in rules.GUIDE_RULES if t(replace(req, text=text))), None)
    if guide:
        return Route(profile="guide", capture=capture, rule=guide, capture_rule=capture_rule, text=text)
    return Route(profile="look", capture=capture, rule=never or "screen_question", capture_rule=capture_rule,
                 text=text)
