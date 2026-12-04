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

from . import intent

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
    # "Run my invoice skill" (the session looks the skill up; not found, the request routes as usual).
    ("skill", lambda r: (r.text and not r.continue_guide and not r.skill_start and not r.present
                         and intent.skill_request(r.text))),
]

# -- 2. capture: the first rule that applies decides whether the screen is captured ---------
NO_CAPTURE: list[tuple[str, Test]] = [
    # A replayed skill with no steps left: nothing to find.
    ("skill_finished", lambda r: r.skill_finished),
]
CAPTURE: list[tuple[str, Test]] = [
    ("present", lambda r: r.present),                    # Present mode looks every time
    ("look_button", lambda r: r.look),                   # "Look at my screen"
    ("yes_to_look", lambda r: r.pending_look and intent.is_yes_look(r.text)),
    ("continue_guide", lambda r: r.continue_guide),      # the user clicked; look at the result
    ("skill", lambda r: r.skill_start or r.skill),
    ("guide_active", lambda r: r.guide_active),
    ("words:needs_screen", lambda r: intent.needs_screen(r.text)),
    ("follow_up", lambda r: r.has_history and r.since_look_s < LOOK_FOLLOW_UP_S),
]

# -- 3. lead profile ---------------------------------------------------------------------
# No capture and no skill: Query. Otherwise the first rule below picks Guide
# and the rest is Look.
GUIDE_RULES: list[tuple[str, Test]] = [
    ("skill", lambda r: r.skill_start or r.skill),
    ("continue_guide", lambda r: r.continue_guide),
    ("guide_active", lambda r: r.guide_active),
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
