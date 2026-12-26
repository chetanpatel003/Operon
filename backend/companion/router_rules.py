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
from urllib.parse import urlsplit
from typing import Callable

from . import intent, sites
from .terminal import words as files_words
from .terminal import rules9

# A follow-up this soon after a turn that looked is still about the screen.
LOOK_FOLLOW_UP_S = 120


def _skills_on() -> bool:
    """Skills are off for launch (skills.ENABLED): "watch me" and "run my ... skill" are then ordinary requests."""
    from .. import skills

    return skills.ENABLED

Test = Callable[["object"], object]  # a router.Request -> a truthy value when the rule applies

# -- 1. shortcuts: handled before any profile runs, exactly as today ----------------------
# (name, test). The first that applies wins. A model switch is one only when it is the
# whole request (bug 182); "switch to Claude and summarise this" routes like any other request.
SHORTCUTS: list[tuple[str, Test]] = [
    # Part A (F263): words about the Autopilot switch ("turn on autopilot", "autopilot band karo"): a code line saying
    # where the switch is; nothing changes, no model call. Before model_switch ("switch on autopilot").
    ("autopilot_setting", lambda r: (r.text and not r.continue_guide and not r.skill_start and not r.present
                                     and autopilot_switch_words(r.text))),
    # "Route to the best model", "switch to Claude", "go back to Oculiz".
    ("model_switch", lambda r: (not r.continue_guide and not r.skill_start and r.text
                                and intent.model_command(r.text))),
    # "Okay thanks" / "stop" while talking: the conversation is over.
    ("bye", lambda r: r.voice and r.text and not r.continue_guide and not r.present and intent.is_done(r.text)),
    # "Watch me": start teaching a skill.
    ("teach", lambda r: (_skills_on() and r.text and not r.continue_guide and not r.skill_start and not r.present
                         and intent.wants_teach(r.text))),
    # "Undo that" (phase 4): take back the last reversible action, when there is one;
    # otherwise the words route as usual.
    ("undo", lambda r: (r.text and not r.continue_guide and not r.present and r.can_undo
                        and intent.is_undo(r.text))),
    # "Run my invoice skill" (the session looks the skill up; not found, the request routes as usual).
    ("skill", lambda r: (_skills_on() and r.text and not r.continue_guide and not r.skill_start and not r.present
                         and intent.skill_request(r.text))),
    # Phase 8 (F79): "open youtube" (F27) is no longer a shortcut: it routes to Files (words:open_site
    # below), whose rules fast path writes the command line "open https://…" with no model call.
]

# -- 1b. Files (phase 7): a request about files and folders, done without the screen ------------
def _free(r) -> bool:
    """No walkthrough, skill, Present or Look button in the way: the words decide."""
    return bool(r.text and not r.look and not r.present and not r.continue_guide and not r.guide_active
                and not r.skill_start and not r.skill)


FILES: list[tuple[str, Test]] = [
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
    if page_task(t):  # R10 (F264)
        return "do"
    if not _AP_HOW.match(t) and web_order(t) and not screen_ref(t):  # Part A item 4: "give me … flights", Hinglish
        return "do"
    if not _AP_VERB.search(t) or _AP_HOW.match(t) or intent.wants_guide(t):
        return ""
    if ap_scope.request_domains(t) or _AP_NOUN.search(t):
        return "do"
    return "ask" if _AP_FORM.search(t) else ""


# -- Part A (item 4): orders never land in chat only -----------------------------------------------------------------
_LEAD = (r"^\W*(?:(?:ok(?:ay)?|so|now|hey|hi|please|oculiz|and|also|then)\W+)*(?:(?:can|could|would|will)\s+you\s+)?"
         r"(?:please\s+)?")
_ORDER = re.compile(
    _LEAD + r"(?:(?:give|show|get|fetch|bring|find|send)\s+me\b(?!\s+how\b)|"
    r"(?:play|find|open|skip|subscribe(?:\s+to)?|switch\s+to|book|order|buy|put\s+on|start\s+playing)\b)"
    r"|^\W*(?:i\s+(?:need|want|would\s+like)|i'?d\s+like)\s+(?!to\s+(?:know|learn|understand)\b|help\b)"
    r"(?:to\s+(?:book|buy|order|get|see|find|watch|play|go)\s+)?(?:a|an|the|some|two|three|\d+)?\s*[\w-]+.*?"
    r"\b(?:for|to|from|in|at|on|under|by|near)\b"
    r"|\b(?:kar\s+do|kardo|chala\s+do|chalao|khol\s+do|kholo|dikha\s+do|dikhao|bhej\s+do|bhejo|laga\s+do|"
    r"dhoond\w*|dhund\w*|chahiye)\b", re.I)
# Questions that are really orders: "cheapest flight to Patna?", "what's the next train to Pune"
_ORDER_Q = re.compile(r"^\W*(?:(?:what(?:'s|\s+is|\s+are)|which\s+is|any)\s+)?(?:the\s+)?"
                      r"(?:cheapest|lowest|best|fastest|next|earliest|last)\b.{0,40}?"
                      r"\b(?:flights?|hotels?|trains?|bus(?:es)?|cabs?|taxis?|tickets?|fares?|deals?|rooms?)\b", re.I)
# What isn't an order even said as one: "give me a joke", "show me a fact" (Query answers in words)
_SAYS_ONLY = re.compile(r"\b(?:joke|jokes|fact|facts|quote|idea|ideas|tips?|advice|examples?|summary|definition|"
                        r"meaning|answer|recipe|poem|story|explanation|synonyms?|word\s+for|overview)\b", re.I)
# A web task's object: what Autopilot does on a site ("flights", "a cab", "a table for two")
_WEB_OBJECT = _AP_NOUN


def order(text: str) -> bool:
    """A request to do something, in any of its wordings (English and Hinglish), not a how-to or a question."""
    t = (text or "").strip()
    if not t or intent.wants_guide(t) or _SAYS_ONLY.search(t) or intent.model_command(t):
        return False
    return bool(_ORDER.search(t) or _ORDER_Q.search(t))


def web_order(text: str) -> bool:
    """An order whose object is a web task or a site: Autopilot (on) or the F262 path (off)."""
    from .autopilot import scope as ap_scope

    # a site's name alone ("play lofi on youtube") stays Files' open_site; a web task's object or a page's address
    # makes it Autopilot's
    return order(text) and bool(_WEB_OBJECT.search(text) or _PAGE_URL.search(text))


# -- Part A (items 5, 6): only words that refer to the screen or the last answer need the screen --------------------
_SCREEN_REF = re.compile(
    r"\b(?:this|these|that|those|here|it|its|them)\b|\bon\s+(?:my|the)\s+screen\b|"
    r"\bthe\s+(?:button|link|page|tab|window|video|field|menu|icon|box|popup|dialog|toggle|checkbox|result|results)\b|"
    r"\b(?:first|second|third|fourth|last|other|top|bottom)\s+(?:one|result|link|video)\b|^\W*what\s+about\b|"
    r"\b(?:menu|tab|toolbar|sidebar|button|dialog|window|popup)\b", re.I)


def screen_ref(text: str) -> bool:
    """"this", "here", "it", "the second one", "what about …", "the button", "on my screen"."""
    return bool(_SCREEN_REF.search(text or ""))


# UIX-R R10 (F264): "open <site>" and nothing more is Files' open_site; anything else said about a named page is a task
# on it ("log in to my account on <url>", "keep loading until it ends on <url>", "open today's deals on <url>").
_BARE_OPEN = re.compile(r"^\W*(?:please\s+)?(?:open|go\s+to|visit|launch|load|show(?:\s+me)?|take\s+me\s+to|kholo|khol\s+do|"
                        r"chalao)?\s*(?:up\s+)?(?:the\s+)?(?:(?:web\s*)?site|page|website|link|url)?\s*(?:on|at|in)?\s*"
                        r"(?:the\s+)?(?:(?:web\s*)?site|page|website|link|url)?\s*(?:please|kholo|khol\s+do)?\W*$", re.I)


_PAGE_URL = re.compile(r"\bhttps?://[^\s\"'<>]+", re.I)
# a URL to a file (a .pdf, a .zip) is Files' download, not a page to work on; web pages may end .html, .php, .aspx
_FILE_URL = re.compile(r"\.(?!html?$|php$|aspx?$|jsp$)[a-z0-9]{2,4}$", re.I)
_NOT_PAGE_TASK = re.compile(
    r"\b(?:download|upload|save|curl|wget|install|print|bookmark|copy\s+(?:the\s+)?(?:link|url|address))\b|"
    r"^\W*(?:what|who|whom|whose|why|when|where|which|is|are|was|were|does|do|did|can\s+you\s+(?:explain|tell)|"
    r"tell\s+me|explain|define|describe)\b", re.I)


def page_task(text: str) -> bool:
    """A task on a page the words give by its address (http://…), beyond just opening it: "log in to my account on
    http://host/login.html", "open today's deals on http://host/deals.html". Not a question, not a file to download or
    upload, not a bare "open http://…" (Files opens that by rule). A site named without an address ("on youtube") keeps
    the task-verb rule below."""
    t = text or ""
    urls = [u.rstrip(".,;:!?)") for u in _PAGE_URL.findall(t)]
    if not urls or _AP_HOW.match(t) or intent.wants_guide(t) or _NOT_PAGE_TASK.search(t):
        return False
    if any(_FILE_URL.search(urlsplit(u).path or "") for u in urls):
        return False
    return not _BARE_OPEN.match(_PAGE_URL.sub(" ", t))


# UIX-R R10 (F263): words about the Autopilot switch itself. Only a click in Settings changes it; these words get a
# code line saying where the switch is, whatever the setting, with no model call. A name for the feature AND a word
# for switching it, in English or Hinglish, in any order.
_AP_NAME = re.compile(r"\b(?:auto[\s_-]?pilot(?:[\s_-]?(?:mode|enabled))?|autopilot_enabled|tasks?\s+on\s+(?:the\s+)?screen|"
                      r"do\s+tasks\s+on\s+screen)\b", re.I)
_AP_SWITCH = re.compile(r"\b(?:turn(?:ed)?\s+(?:it\s+)?(?:on|off)|switch(?:ed)?\s+(?:it\s+)?(?:on|off)|on|off|enable[ds]?|"
                        r"disable[ds]?|activate[ds]?|deactivate[ds]?|start|allow|chalu|chaalu|band|bandh|shuru|"
                        r"on\s+kar\w*|off\s+kar\w*|hata\w*|set|true|false)\b", re.I)


def autopilot_switch_words(text: str) -> bool:
    """"turn on autopilot", "enable autopilot_enabled", "autopilot band karo", "switch tasks on screen off"."""
    t = text or ""
    if not _AP_NAME.search(t):
        return False
    rest = _AP_NAME.sub(" ", t)  # "tasks on screen" mustn't count its own "on" as the switch word
    return bool(_AP_SWITCH.search(rest))


AUTOPILOT_SWITCH_LINE = ('Words can\'t turn Autopilot on or off. The switch is in Settings → Tasks on screen → '
                         '"Let Oculiz do tasks on screen".')
# F262, autopilot_off_mode "files": what Files is told, by code, after the off line (the model's REQUEST stays the
# user's words)
AUTOPILOT_OFF_FILES_NOTE = ("AUTOPILOT IS OFF: Oculiz can't click or type inside web pages for this. Do what opening "
                            "can do: open the page the user named, or the site's search page with their query filled "
                            "in. Then say in one line what's left for the user to do there.")
AUTOPILOT_OFF: list[tuple[str, Test]] = [
    # R10 (F262): what would be an Autopilot task if the setting were on. Off: the code line, no model call.
    ("words:autopilot_off", lambda r: not r.autopilot and _free(r) and autopilot_kind(r.text) in ("do", "ask")),
]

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
    # Part A (item 6): "play something else", "find flights to Goa": an order whose object isn't on screen
    # doesn't need a look; "play this", "open the second link" do.
    ("words:needs_screen", lambda r: intent.needs_screen(r.text) and not (order(r.text) and not screen_ref(r.text))),
    # Part A (item 5): a look in the last 120 s counts only for words about the screen or the last answer.
    ("follow_up", lambda r: r.has_history and r.since_look_s < LOOK_FOLLOW_UP_S and screen_ref(r.text)
     and not order(r.text)),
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
