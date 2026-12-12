"""Every routing rule, in the order the router tries them (router.py).

The word patterns themselves live in intent.py; this file says which rule
wins and what it decides. Each rule has a name, and that name is what the
turn trace records (`router.rule`, `router.capture_rule`).

Stage 1 (here): shortcuts, then capture, then the lead profile, then asking.
Stage 2 (not here): the Query model's own need_screen(), which makes the
overlay ask again with a look; the trace records it as router stage 2.
"""

from __future__ import annotations

import re
from typing import Callable

from . import intent, sites
from .terminal import instant
from .terminal import words as files_words
from .terminal import rules9

# A follow-up this soon after a turn that looked is still about the screen.
LOOK_FOLLOW_UP_S = 120

Test = Callable[["object"], object]  # a router.Request -> a truthy value when the rule applies

# -- 1. shortcuts: handled before any profile runs, exactly as today ----------------------
# (name, test). The first that applies wins; a model switch with more words
# after it ("switch to Claude and summarise this") is routed again on the rest.
SHORTCUTS: list[tuple[str, Test]] = [
    # "Route to the best model", "switch to Claude", "go back to Oculiz".
    ("model_switch", lambda r: (not r.continue_guide and not r.skill_start and r.text
                                and intent.model_command(r.text))),
    # "Okay thanks" / "stop" while talking: the conversation is over.
    ("bye", lambda r: r.voice and r.text and not r.continue_guide and not r.present and intent.is_done(r.text)),
    # "Watch me": start teaching a skill.
    ("teach", lambda r: (r.text and not r.continue_guide and not r.skill_start and not r.present
                         and intent.wants_teach(r.text))),
    # "Undo that" (phase 4): take back the last reversible action, when there is one;
    # otherwise the words route as usual.
    ("undo", lambda r: (r.text and not r.continue_guide and not r.present and r.can_undo
                        and intent.is_undo(r.text))),
    # "Run my invoice skill" (the session looks the skill up; not found, the request routes as usual).
    ("skill", lambda r: (r.text and not r.continue_guide and not r.skill_start and not r.present
                         and intent.skill_request(r.text))),
    # Phase 8 (F79): "open youtube" (F27) is no longer a shortcut: it routes to Files (words:open_site
    # below), whose rules fast path writes the command line "open https://…" with no model call.
]

# -- 1b. Files (phase 7): a request about files and folders, done without the screen ------------
def _free(r) -> bool:
    """No walkthrough, skill, Present or Look button in the way: the words decide."""
    return bool(r.text and not r.look and not r.present and not r.continue_guide and not r.guide_active
                and not r.skill_start and not r.skill)


def _instant(r) -> bool:
    ask = instant.match(r.text)
    if ask is not None and ask.kind == "open_result":
        return r.results  # "open it" is about the flights only while their card is recent
    # With the executor on, flights and shopping are its job.
    return ask is not None and not (r.autopilot and ask.kind in ("flight", "shop"))


FILES: list[tuple[str, Test]] = [
    # Instant commands (terminal/instant.py): play, volume, brightness, shopping, flights, a document. First,
    # so they never reach a screenshot or a chat answer. "pause it" after an automation stays that automation's.
    ("words:instant", lambda r: _free(r) and not r.files_automation and _instant(r)),
    ("words:files", lambda r: _free(r) and intent.files_request(r.text)),
    # Phase 8 (F79): open a known site or a URL (F27's shortcut, folded in: the rules fast path writes
    # "open https://…"), or a web search on a named site ("spider man trailer on youtube").
    ("words:open_site", lambda r: _free(r) and (bool(sites.open_command(r.text)) or files_words.kind(r.text) == "site")),
    # "open this file": Finder's or Explorer's selection when it is in front, else Look (the session checks).
    ("words:this_file", lambda r: _free(r) and files_words.kind(r.text) == "this_file"),
    # "open it again", "rename it to Q3 final": right after a Files task.
    ("words:automation_follow_up", lambda r: _free(r) and r.files_automation
     and bool(rules9.automation_follow_up(r.text))),
    ("words:files_follow_up", lambda r: _free(r) and files_words.kind(r.text, r.files_recent) == "follow_up"),
    # Any other request to do something on the computer: open, find, move, zip, install, free up space …
    ("words:files_do", lambda r: _free(r) and files_words.kind(r.text) == "do"),
    # Any order to DO something, whatever its subject ("play something else", "subscribe to ...", "forward the
    # music"): the lane that can act, never a screenshot (Look only points) or chat (only talks). Last, so every
    # specific rule above keeps its request; and it is decided from the sentence's shape (terminal/words.command),
    # not from a list of topics.
    ("words:command", lambda r: _free(r) and not r.files_automation and bool(files_words.command(r.text))
                                 and not intent.action_in_words(r.text)),  # "copy 'hello' to my clipboard": Query acts
]

# -- 1c. Autopilot (UIX-A): a task to do on a website, routed only while the setting is on (router.route) ----------
_AP_VERB = re.compile(
    r"\b(?:find|search(?:\s+for)?|look\s+for|compare|check|book|reserve|order|buy|purchase|fill\s+(?:in|out)|complete|"
    r"apply\s+(?:for|to)|register|sign\s+up\s+for|subscribe|submit|track|get\s+me|get\s+a\s+quote|"
    r"add\b.{0,60}\bto\s+(?:my\s+|the\s+)?(?:cart|basket|wishlist)|"
    r"dhoond\w*|dhund\w*|khoj\w*|bhar(?:o|na)|book\s+kar\w*|order\s+kar\w*|kharid\w*)\b", re.I)
_AP_NOUN = re.compile(r"\b(?:flights?|hotels?|train|bus|tickets?|cab|taxi|ride|table\s+for|restaurants?|cart|basket|"
                      r"checkout|appointment|booking|reservation|quote|prices?|deals?)\b", re.I)
_AP_FORM = re.compile(r"\b(?:form|application|registration|survey|page|web\s*site|site)\b", re.I)
_AP_HOW = re.compile(r"^\W*(?:how|what|why|where|which|when|who|is|are|does|do|can\s+i|should\s+i)\b", re.I)


def autopilot_kind(text: str) -> str:
    """"do": a clear task on a website or in an app (a verb, and a named site or a web-task word); "ask": a task on "this
    form" or "the page" with no site named; "": anything else (how-to questions stay with Guide)."""
    from .autopilot import scope as ap_scope

    t = text or ""
    if not _AP_VERB.search(t) or _AP_HOW.match(t) or intent.wants_guide(t):
        return ""
    if ap_scope.request_domains(t) or _AP_NOUN.search(t):
        return "do"
    return "ask" if _AP_FORM.search(t) else ""


AUTOPILOT: list[tuple[str, Test]] = [
    ("words:autopilot", lambda r: r.autopilot and _free(r) and autopilot_kind(r.text) == "do"),
]
AUTOPILOT_ASK: list[tuple[str, Test, str]] = [
    ("ask:autopilot_where", lambda r: r.autopilot and _free(r) and autopilot_kind(r.text) == "ask",
     "Which website should I do that on?"),
]

# -- 2. capture: the first rule that applies decides whether the screen is captured ---------
NO_CAPTURE: list[tuple[str, Test]] = [
    # A replayed skill with no steps left: nothing to find.
    ("skill_finished", lambda r: r.skill_finished),
    # F16: "copy 'hello' to my clipboard", "open https://…": the words carry it; Query acts, no look.
    ("words:action_in_words", lambda r: (not r.look and not r.continue_guide and not r.guide_active
                                         and not r.present and bool(intent.action_in_words(r.text)))),
]
CAPTURE: list[tuple[str, Test]] = [
    ("present", lambda r: r.present),                    # Present mode looks every time
    ("look_button", lambda r: r.look),                   # "Look at my screen"
    ("yes_to_look", lambda r: r.pending_look and intent.is_yes_look(r.text)),
    ("yes_to_guide", lambda r: r.pending_guide and intent.is_yes_look(r.text)),  # F16: Look offered a walkthrough
    ("continue_guide", lambda r: r.continue_guide),      # the user clicked; look at the result
    ("skill", lambda r: r.skill_start or r.skill),
    ("guide_active", lambda r: r.guide_active),
    ("words:action_on_screen", lambda r: bool(intent.action_on_screen(r.text))),  # F16: "copy that address"
    ("words:wants_send", lambda r: intent.wants_send(r.text)),  # F16: "reply to Priya" acts on the screen
    ("words:needs_screen", lambda r: intent.needs_screen(r.text)),
    ("follow_up", lambda r: r.has_history and r.since_look_s < LOOK_FOLLOW_UP_S),
]

# -- 3. lead profile ---------------------------------------------------------------------
# No capture and no skill: Query. Otherwise the first rule below picks Guide
# and the rest is Look.
GUIDE_RULES: list[tuple[str, Test]] = [
    # F16: the text is already the question Look offered to walk through.
    ("yes_to_guide", lambda r: bool(r.pending_guide) and r.text == r.pending_guide),
    ("skill", lambda r: r.skill_start or r.skill),
    ("continue_guide", lambda r: r.continue_guide),
    ("guide_active", lambda r: r.guide_active),
    # F16: one action on something on screen: Guide looks and acts, once (profiles.GUIDE_ONE_ACTION).
    ("words:action_on_screen", lambda r: not r.present and bool(intent.action_on_screen(r.text))),
    # F16: "reply to Priya": a task that acts (Look is read-only): Guide walks it, through the gate.
    ("words:wants_send", lambda r: not r.present and intent.wants_send(r.text)),
    ("words:wants_guide", lambda r: intent.wants_guide(r.text)),
]
GUIDE_NEVER: list[tuple[str, Test]] = [
    ("present", lambda r: r.present),  # Present mode answers; it never guides
]

# -- 4. ask: still unclear after the rules above (Query, nothing to go on) -----------------
# "Do it", "do that for me": with no conversation and no walkthrough there is
# nothing for "it" to mean, so ask once. A "yes" then looks (yes_to_look).
_VAGUE = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|so|now|please|oculiz)\W+)*(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
    r"(?:do|finish|undo|redo|change|send|use|try|continue|complete)\s+(?:it|this|that|this one|that one)"
    r"(?:\s+(?:for me|now|again))?(?:\s+please)?\W*$", re.I)
ASK: list[tuple[str, Test, str]] = [
    ("ask:vague", lambda r: not r.has_history and not r.guide_active and bool(_VAGUE.match(r.text or "")),
     "Do you mean something on your screen? Say yes and I'll take a look, or tell me a bit more."),
]

# -- 5. during a walkthrough: an aside, or a new task? (F26) -------------------------------
# An aside is about the current step or what's on screen ("what does this toggle
# do?", "where is that button?", "I can't see it"): the walkthrough answers it and
# shows the same step again. A new task ("run youtube", "open my email", "what's
# the weather") would hijack the walkthrough, so it asks first. Anything the
# words can't place also asks.
_ASIDE = re.compile(
    r"\b(?:this|that|these|those|here|there|it|its|it's|them|"
    r"button|toggle|switch|field|box|menu|option|options|setting|settings|step|steps|link|tab|icon|"
    r"checkbox|dropdown|list|page|window|screen|popup|dialog|bar|panel|"
    r"click|tap|press|type|enter|select|pick|choose|scroll|"
    r"where|which|why|"
    r"next|back|done|wait|stuck|help|error|"
    r"don't|do not|can't|cannot|didn't|did not|doesn't|isn't|won't|nothing)\b", re.I)
_NEW_TASK = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|so|now|hey|please|oculiz|actually|instead)\W+)*(?:(?:can|could|would|will) you\s+)?"
    r"(?:please\s+)?"
    r"(?:run|open|launch|start|play|search|google|look up|go to|navigate to|send|email|call|text|message|"
    r"book|order|buy|remind me|set (?:a|an) (?:timer|alarm|reminder)|write|draft|create|make|translate|"
    r"summari[sz]e|tell me)\b"
    r"|\b(?:weather|forecast|news|joke|stock price|score|what time is it)\b", re.I)


_ACK = re.compile(r"^\W*(?:ok(?:ay)?|thanks?|thank you|got it|cool|great|nice|right|sure|yes|yeah|yep|hmm+|"
                  r"uh+|um+|alright|all right)\W*$", re.I)


def walkthrough_request(text: str) -> tuple[str, str]:
    """("aside" | "new_task" | "unsure", the rule's name) for a request made
    while a walkthrough is under way."""
    t = text or ""
    if _ASIDE.search(t) or _ACK.match(t):
        return "aside", "words:aside"  # about the step or the screen ("open this menu" too)
    if _NEW_TASK.search(t):
        return "new_task", "words:new_task"  # checked before needs_screen, which counts "open ..." as a look
    if intent.needs_screen(t):
        return "aside", "words:needs_screen"
    return "unsure", "unsure"


# -- 6. the model fallback (F31): only for requests no rule above can place ----------------
# Small talk and plain questions are clear: Query, no fallback call ("hi",
# "who wrote Hamlet?"). A request about doing something on the computer that
# names nothing on screen ("why won't it save", "is my wifi on") is not:
# whether it needs a look or a walkthrough is the fallback's call.
_SMALL_TALK = re.compile(
    r"^\W*(?:hi|hello|hey|hiya|yo|howdy|good (?:morning|afternoon|evening|night)|thanks?|thank you|cheers|"
    r"bye|goodbye|see you|how are you|how's it going|who are you|what can you do|what's up|sup)\b[\w\s,'!?.]{0,24}$",
    re.I)
_UNPLACED = re.compile(
    r"\b(?:it|its|it's|they|them|save|saving|saved|export|exporting|print|printing|install|installing|uninstall|"
    r"update|updating|download|upload|sync|fix|broken|error|errors|crash|crashing|crashed|freez\w*|stuck|slow|"
    r"won't|doesn't|can't|isn't|not working|setting|settings|turn (?:on|off)|enable|disable|set up|setup|"
    r"change|find|delete|remove|move|copy|paste|undo|file|files|folder|app|apps|window|tab|password|"
    r"wi-?fi|bluetooth|printer|display|monitor|format|formatting|font|account|login|log in|sign in|"
    r"notification|notifications|sound|volume|keyboard|mouse|trackpad|battery|storage|disk)\b", re.I)


def unplaced(text: str) -> bool:
    """True when the word rules can't tell what this request needs (F31)."""
    t = (text or "").strip()
    if not t or _ACK.match(t) or _SMALL_TALK.match(t):
        return False
    return bool(_UNPLACED.search(t))


_GOAL_LEAD = re.compile(r"^\W*(?:(?:please|can you|could you|help me|show me how to|walk me through|"
                        r"guide me through|how do i|how can i|how to|i want to|i need to)\W+)+", re.I)


def new_task_question(goal: str, request: str) -> str:
    """"You're in the middle of <walkthrough goal>. Stop that and <new request> instead?" """
    g = _GOAL_LEAD.sub("", (goal or "").strip()).rstrip(" ?.!") or "a walkthrough"
    r = (request or "").strip().rstrip(" ?.!")
    r = r[:1].lower() + r[1:]
    return f"You're in the middle of {g}. Stop that and {r} instead?"


_NO = re.compile(r"^\W*(?:no|nope|nah|not now|don't|do not|keep going|carry on|continue|go on|stay)\b", re.I)
CARRY_ON = "Let's carry on. Show me the current step again."

# F107: after Guide showed a plan, "guide me through it", "walk me through it", "start" start it at step 1 (by
# rule; never the fallback label). START_PLAN is the request the model gets for it, written by code.
_START = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|yes|yeah|sure|alright|right|great|good|cool|please|now|so|then)\W+)*"
    r"(?:(?:please|can\s+you|could\s+you)\s+)?"
    r"(?:(?:guide|walk|take|talk)\s+me\s+through\s+(?:it|this|that|them|these|the\s+(?:steps|plan|walkthrough))"
    r"|(?:let'?s\s+)?(?:start|begin|go|get\s+started)(?:\s+(?:it|now|then|the\s+(?:walkthrough|plan|steps)|"
    r"(?:with\s+|at\s+)?(?:step\s+(?:1|one)|the\s+first\s+step)))?"
    r"|start\s+guiding(?:\s+me)?|show\s+me\s+(?:step\s+(?:1|one)|the\s+first\s+step))"
    r"(?:\W+(?:please|now|then))?\W*$", re.I)
START_PLAN = ("Start the walkthrough now, at step 1 of the plan: {first}. Show step 1 (step(1, {total})), point at "
              "what to do on this screen, or wait for the user when it's done somewhere else.")


def start_plan(text: str) -> bool:
    """F107: the words ask to start the plan just shown."""
    return bool(_START.match(text or ""))


def new_task_answer(text: str) -> str:
    """The answer to new_task_question: "yes", "no", or "" (neither: route the words as they are)."""
    t = (text or "").strip()
    if _NO.match(t) and len(t) <= 60:
        return "no"
    if intent.is_yes_look(t) or re.match(r"^\W*(?:stop (?:it|that)|switch|do that instead)\b", t, re.I):
        return "yes"
    return ""
