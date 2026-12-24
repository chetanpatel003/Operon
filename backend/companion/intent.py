"""Does this question need the user's screen?

Oculiz looks at the screen only when the question is about it: guidance
("walk me through", "where is", "point at"), or an explicit reference to
what's in front of the user ("this page", "my screen", "explain this").
Everything else is answered without a screenshot; if the AI then finds it
does need to see, it asks first (need_screen), and the user says yes or
taps "Look at my screen".

Decided locally with plain patterns: instant, private, no AI call.
"""

from __future__ import annotations

import re

_I = re.IGNORECASE

_THINGS = (r"page|window|tab|screen|sheet|spreadsheet|cell|cells|column|row|table|chart|graph|error|message|popup|"
           r"pop-up|dialog|email|mail|document|doc|file|pdf|slide|code|function|line|button|menu|icon|app|site|"
           r"website|web ?page|form|field|box|image|picture|photo|video|text|paragraph|article|post|tweet|thread|"
           r"list|report|dashboard|settings?|option|link|setting|warning|notification|data|numbers?|formula|graph")

_SCREEN = [
    # explicit
    r"\b(my|the|this|your|on|at)\s+(screen|display|monitor|desktop)\b",
    r"\bscreen\s*(shot|share|sharing)\b",
    r"\b(look|see|check|read|scan|view)\s+(at\s+)?(my|the|this|what)\b",
    r"\bcan you see\b", r"\bdo you see\b", r"\bwhat do you see\b",
    r"\bin front of me\b", r"\bi'?m (looking at|seeing|on|in)\s+(this|the|a)\b",
    # pointing and guidance
    r"\bpoint\s+(at|to|out)\b", r"\bpoint it\b", r"\bshow me (where|how)\b",
    r"\bwhere('?s| is| are| do i| can i| should i)\b",
    r"\b(guide|walk|take) me\b", r"\bstep[- ]by[- ]step\b", r"\bwhat (do|should) i (click|press|tap|select|choose)\b",
    r"\bwhich (button|option|menu|tab|icon|one)\b", r"\bhighlight\b", r"\bcircle\b",
    r"\b(on|in) (this|here)\b",
    # a request to do something on screen, said as a command: "search for a
    # romantic song", "play the next video", "open my downloads"
    r"^\W*(?:(?:hey|hi|ok(?:ay)?|so|now|please|oculiz)\W+)*(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
    r"(search|look up|play|pause|watch|open|close|go to|go back|click|tap|press|type|enter|fill|scroll|find|"
    r"select|choose|pick|download|upload|subscribe|like|share|save|send|reply|sign in|log in|log out|"
    r"sign out|skip|mute|unmute|zoom|copy|paste|delete|rename|move|search for)\b",
    # how-tos and "help me ..." on their own computer: showing beats telling
    # ("help me create a folder" got generic, wrong-OS steps without a look)
    r"\bhow (do|can|should|would) (i|we|you)\b", r"\bhow to\b",
    r"\bhelp me\b", r"\bcan you help\b", r"\bi (need|want) (help|to)\b",
    r"\b(create|make|set ?up|sign up|open|install|find|change|delete|rename|move|add|remove|connect|turn (on|off)|enable|disable)\s+(a|an|the|my|new|this|that|it)\b",
    # deictic references to something on screen
    rf"\b(this|these|that|those)\s+({_THINGS})\b",
    rf"\b(the|my)\s+({_THINGS})\s+(here|above|below|open|on screen)\b",
    r"\b(explain|summari[sz]e|translate|read|proofread|fix|check|describe|rewrite|reply to|answer|solve)\s+(this|these|that|it|here)\b",
    r"\bwhat('?s| is| are| does)\s+(this|these|that)\b(?!\s+(mean|called)\s+in\s+\w+)",
    r"\bwhat am i looking at\b", r"\bhere\b\s*\??$",
]
_SCREEN_RE = [re.compile(p, _I) for p in _SCREEN]

_YES_WORDS = (r"yes|yeah|yep|yup|ya|sure|ok|okay|alright|fine|please|go ahead|go on|do it|of course|absolutely|"
              r"look|see|check|take a look|have a look|look at it|look at my screen|look at the screen|see it|"
              r"see my screen|you can look|you can see|go look|now|then|it|that")
_YES = re.compile(rf"^\s*(?:(?:{_YES_WORDS})[\s,.!]*)+$", _I)
_YES_CORE = re.compile(r"\b(yes|yeah|yep|yup|ya|sure|ok|okay|alright|go ahead|do it|of course|absolutely|look|see|check)\b", _I)


# Not "redo": it is the key that puts back what "undo" took away (live, 19 Dec: "redo" ran "undo" once more).
_RETRY = re.compile(r"^\s*(?:please\s+)?(?:try(?:\s+it)?\s+again|again|retry|one more time|do (?:it|that) again|"
                    r"repeat(?: that)?|say (?:it|that) again|come again)\s*(?:please)?[.!?]*\s*$", re.I)


# A task to do on their own computer: walk them through it one step at a time
# (step 1, point at it, wait for them, then the next) rather than list it all.
_GUIDE = re.compile(r"\b(guide me|walk me through|show me how|how (?:do|can|should) i|how to|help me|can you help|"
                    r"i (?:need|want) to|step by step|what do i click|where do i|take me through)\b", re.I)


_TEACH = re.compile(r"\b(watch (?:me|how i|what i do)|learn (?:this|how i|from me)|let me (?:show|teach) you|"
                    r"i(?:'ll| will) show you(?: how)?|teach (?:you|oculiz)|record (?:a |this |my )?(?:skill|task|steps)|"
                    r"show you once|new skill)\b", re.I)
_RUN_SKILL = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+)?(?:run|do|start|play|use|repeat)\s+"
                        r"(?:my\s+|the\s+|that\s+)?(.{2,60}?)\s+skill\b(.*)$", re.I)
_FOR_ME = re.compile(r"\b(for me|yourself|on your own|automatically|by yourself)\b", re.I)


# The whole utterance is a sign-off ("okay thanks", "stop", "that's all, bye"):
# the conversation is over. Anything more ("thanks, now open Excel") is a question.
_DONE = re.compile(
    r"^\s*(?:(?:ok(?:ay)?|alright|all right|cool|great|perfect|nice|awesome|got it|understood|fine|good|right|"
    r"thanks?(?: you)?(?: so much| a lot| very much)?|thank you|cheers|ta|"
    r"that'?s (?:it|all|enough|great|perfect|helpful|fine|alright|all right|ok(?:ay)?)|that will do|that'?ll do|"
    r"that was (?:it|helpful)|"
    r"it'?s (?:alright|all right|fine|ok(?:ay)?)|no worries|no problem|"  # Part F (fix/goodbye-words)
    r"(?:i'?m |we'?re )?(?:done|good|all set|sorted)|"
    r"no(?:pe)?(?:,? that'?s (?:it|all))?|nothing(?: else)?|never ?mind|forget it|"
    r"stop(?: (?:listening|talking))?|shut up|be quiet|quiet|enough|cancel|"
    r"bye|goodbye|see you|later|good ?night)"
    r"(?:\s*[,.!]*\s*(?:oculiz|buddy|mate|then|now|for now|for that|for the help|very much|so much))*"
    r"[\s,.!?]*)+$", re.I)


def is_done(text: str) -> bool:
    """"Okay, thanks", "stop", "that's all, bye": the user's finished talking."""
    t = (text or "").strip()
    return bool(t) and len(t) <= 60 and bool(_DONE.match(t))


def wants_teach(text: str) -> bool:
    """"Watch me", "let me show you", "learn how I do this": start teaching a skill."""
    return bool(_TEACH.search(text or ""))


def skill_request(text: str) -> tuple[str, bool] | None:
    """"Run my invoice skill" → ("invoice", False); "do my invoice skill for me" → (…, True)."""
    m = _RUN_SKILL.search(text or "")
    if not m:
        return None
    return m.group(1).strip(), bool(_FOR_ME.search(text or ""))


def wants_guide(text: str) -> bool:
    return bool(_GUIDE.search(text or ""))


def is_retry(text: str) -> bool:
    """'Try again', 'again', 'retry', 'repeat that': re-ask the last question."""
    return bool(_RETRY.match(text or ""))


def needs_screen(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    return any(p.search(t) for p in _SCREEN_RE)


def is_yes_look(text: str) -> bool:
    """A short go-ahead after Oculiz asked to see the screen."""
    t = (text or "").strip()
    return bool(t) and len(t) <= 60 and bool(_YES.match(t)) and bool(_YES_CORE.search(t))


# ------------------------------------------------------------------ "switch to Claude" / "route to the best model"
_TOOL_WORDS = {
    "claude": "claude", "anthropic": "claude",
    "chatgpt": "gpt4o", "chat gpt": "gpt4o", "gpt": "gpt4o", "openai": "gpt4o", "open ai": "gpt4o",
    "gemini": "gemini", "google": "gemini",
    "grok": "grok", "openrouter": "openrouter", "open router": "openrouter",
    "perplexity": "perplexity", "mistral": "mistral", "deepseek": "deepseek", "deep seek": "deepseek",
    "llama": "ollama", "ollama": "ollama", "groq": "groq",
}
_VERB = r"(?:switch|change|swap|go|move|route|send|hand|use|try|ask)"
_BEST_RE = re.compile(
    rf"\b{_VERB}\b[^.?!]{{0,28}}?\b(?:the\s+)?(?:best|smartest|strongest|most capable|top|better|bigger|smarter)\s+"
    r"(?:model|ai|one|brain)\b", _I)
_AUTO_RE = re.compile(
    rf"\b{_VERB}\b\s+(?:it\s+)?(?:back\s+)?(?:to\s+)?(?:the\s+)?(?:oculiz(?:\s+ai)?|auto(?:matic)?|default|fast(?:est)?\s+(?:model|ai|mode))\b", _I)
_TOOL_RE = re.compile(
    rf"\b{_VERB}\b\s+(?:it\s+)?(?:back\s+)?(?:to\s+|over\s+to\s+)?(?:using\s+)?(?:the\s+)?"
    rf"({'|'.join(sorted((re.escape(k) for k in _TOOL_WORDS), key=len, reverse=True))})\b(?:\s+(?:model|ai))?", _I)


def model_command(text: str) -> tuple[str, str] | None:
    """A spoken or typed request to change which AI answers:
    "route to the best model", "switch to Claude", "go back to Oculiz".
    Returns (choice, rest): choice is "best", "auto" or a tool id; rest is
    whatever else they asked in the same breath ("" when it was only the
    switch)."""
    t = (text or "").strip()
    if not t:
        return None
    for rx, kind in ((_BEST_RE, "best"), (_AUTO_RE, "auto"), (_TOOL_RE, "tool")):
        m = rx.search(t)
        if not m:
            continue
        choice = kind if kind != "tool" else _TOOL_WORDS[m.group(1).lower()]
        rest = (t[:m.start()] + " " + t[m.end():]).strip(" ,.;:-!?")
        for _ in range(3):
            rest = re.sub(r"^(?:and|then|now|please|so|to|for (?:this|that|it|me)|instead)\b[\s,]*", "", rest,
                          flags=_I).strip()
        if len(rest.split()) < 3:
            rest = ""
        return choice, rest
    return None


# -- F16: one action on something (copy, open). Look is read-only, so these go to Query
# when the words carry the thing, and to Guide (which looks and may act) when it's on screen.
_ACT_VERB = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|now|please|oculiz)\W+)*(?:(?:can|could|would|will) you\s+)?"
                       r"(?:please\s+)?(copy|open|follow|visit)\b", re.I)
_ON_SCREEN_THING = re.compile(
    r"\b(?:this|that|these|those|the)\s+(?:[\w'-]+\s+){0,2}"
    r"(?:link|links|address|url|email|e-mail|number|code|text|phone|path|title|name|page|tab|message|reference)\b"
    r"|\b(?:on|from) (?:my|the|this) (?:screen|page|window|email)\b|\b(?:it|this|that|here)\W*$", re.I)
_IN_WORDS = re.compile(r"[\"“‘'][^\"”’']{1,}[\"”’']|https?://|\b[\w-]+\.(?:com|org|net|io|dev|co|uk|de|fr|app)\b"
                       r"|^\W*(?:please\s+)?copy\s+(?!this\b|that\b|these\b|those\b|the\b|it\b|my\b)\S.*\bto (?:my|the) clipboard",
                       re.I)


def action_in_words(text: str) -> str:
    """"copy 'hello' to my clipboard", "open https://…": the verb, when the
    words themselves carry what to copy or open; "" otherwise."""
    m = _ACT_VERB.search(text or "")
    return m.group(1).lower() if m and _IN_WORDS.search(text or "") else ""


def screen_thing(text: str) -> bool:
    """The words name a thing on the screen ("this page", "that link", "the address", "send it"), whatever the verb."""
    return bool(_ON_SCREEN_THING.search(text or ""))


def action_on_screen(text: str) -> str:
    """"copy that address", "open this link": the verb, when what to copy
    or open is on the screen; "" otherwise."""
    m = _ACT_VERB.search(text or "")
    if not m or action_in_words(text):
        return ""
    return m.group(1).lower() if screen_thing(text) else ""


# F16: sending something to someone ("reply to Priya", "email Sam the report"): an
# action on the screen, so Guide (which looks and may act, through the gate), not Look.
_SEND = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|now|please|oculiz)\W+)*(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
                   r"(?:help me\s+)?(?:reply to|respond to|write back to|e-?mail|send (?:an? )?(?:e-?mail|message|reply) to|"
                   r"forward (?:this|it|that) to|message)\s+\S", re.I)


def wants_send(text: str) -> bool:
    return bool(_SEND.search(text or ""))


# Phase 4: a spoken answer to the gate's confirm card. Short answers only;
# anything else (or both) is unclear, and unclear never confirms.
_ANSWER_YES = re.compile(r"\b(?:yes|yeah|yep|yup|sure|confirm|confirmed|go ahead|do it|ok(?:ay)?|please do|correct)\b", re.I)
_ANSWER_NO = re.compile(r"\b(?:no|nope|nah|cancel|don'?t|do not|stop|never ?mind|wait|not now)\b", re.I)


def yes_no(text: str) -> str:
    """"yes", "no" or "unclear" for a spoken answer to a confirm card."""
    t = (text or "").strip()
    if not t or len(t) > 40:
        return "unclear"
    yes, no = bool(_ANSWER_YES.search(t)), bool(_ANSWER_NO.search(t))
    if yes == no:
        return "unclear"
    return "yes" if yes else "no"


# A confirm card's answer heard with NO key held (routes.confirm_hands_free): the room is listening, not only the user.
# Live, 20 Dec (Windows): a hands-free listen once confirmed a card with nobody answering it, so a bare "okay", "sure"
# or "yeah" (said, and misheard from noise, all the time) never answers. But the user saying "Yeah, confirm." was
# refused too (later that day, the WhatsApp send): the answer word with casual words around it is an answer.
# Live, 22 Dec: "Yeah." said to a card four times was "unclear" each time and the card timed out. A plain yes-word said
# on its own is a deliberate answer; "okay" and "sure" stay casual (the user, 20 Dec: room talk never confirms).
_HF_YES = ("yes", "confirm", "confirmed", "go ahead", "send it", "send", "yes please", "yeah", "yep", "yup", "haan")
_HF_NO = ("no", "nope", "cancel", "stop", "don't", "dont", "do not", "wait", "not now", "never mind", "nevermind")
_HF_SOFT = frozenset("yeah yep yup ya ok okay sure please oculiz now it that just alright right correct do go ahead "
                     "send yes confirm confirmed sir so haan for".split())


def _hf_has(t: str, words) -> bool:
    return any(re.search(rf"(?<![\w']){re.escape(w)}(?![\w'])", t) for w in words)


CARD_TERMS = ("confirm", "cancel", "yes", "no", "stop", "go ahead")  # Deepgram key terms while a card listens


def hands_free_yes_no(text: str) -> str:
    """"yes", "no" or "unclear" for a confirm card's answer heard with no key held. Yes: an answer word ("yes",
    "confirm", "confirmed", "go ahead", "send it") with at most casual words round it ("Yeah, confirm.", "okay, go
    ahead"); no: a no word ("no", "cancel", "stop", "don't", "wait") and no yes. Anything longer, mixed, or only casual
    words ("okay", "sure", "yeah") is unclear: the card stays up and keeps listening."""
    t = " ".join(re.sub(r"[^\w\s']", " ", (text or "").lower()).split())
    if not t or len(t.split()) > 6:
        return "unclear"
    yes, no = _hf_has(t, _HF_YES), _hf_has(t, _HF_NO)
    if yes and no:
        return "unclear"
    if no:
        rest = t
        for w in sorted(_HF_NO, key=len, reverse=True):
            rest = re.sub(rf"(?<![\w']){re.escape(w)}(?![\w'])", " ", rest)
        return "no" if all(x in _HF_SOFT or x in ("that", "it", "please") for x in rest.split()) else "unclear"
    if yes and all(w in _HF_SOFT for w in t.split()):
        return "yes"
    return "unclear"


_STOP_ONLY = frozenset(("stop", "cancel", "never mind", "nevermind", "forget it", "leave it", "nothing", "no", "quit"))


def question_answer(text: str) -> str:
    """A question card's spoken answer (22 Dec): "stop" for a plain stop ("stop", "cancel", "never mind", with casual
    words round it), "" for nothing heard, else the user's own words, as said."""
    words = " ".join((text or "").split()).strip()
    t = " ".join(re.sub(r"[^\w\s']", " ", words.lower()).split())
    if not t:
        return ""
    rest = t
    for w in sorted(_STOP_ONLY, key=len, reverse=True):
        rest = re.sub(rf"(?<![\w']){re.escape(w)}(?![\w'])", " ", rest)
    if rest != t and all(x in _HF_SOFT or x in ("that", "it", "please") for x in rest.split()):
        return "stop"
    return words


# A choice card answered by voice ("Doctor Doom or Avengers: Doomsday?" -> "Dr. Doom"). The user, 20 Dec: when they are
# talking to Oculiz, saying the choice is enough.
_PICK_SAME = {"dr": "doctor", "mr": "mister", "mrs": "missus", "st": "saint", "vs": "versus", "&": "and", "1st": "first",
              "2nd": "second", "3rd": "third", "4th": "fourth"}
_PICK_FILLER = frozenset("the a an one page please oculiz i want open pick choose go with take that this it option "
                         "number i'd like id let's lets do um uh er yeah yes ok okay so just".split())
_PICK_ORDINAL = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1, "1": 0, "2": 1, "3": 2,
                 "4": 3, "5": 4, "two": 1, "three": 2, "four": 3, "five": 4}
_PICK_CANCEL = re.compile(r"^(?:cancel|none|neither|none of them|neither of them|no|stop|never ?mind|nothing)$")


def _pick_words(text: str) -> list[str]:
    t = re.sub(r"[^\w\s&']", " ", (text or "").lower())
    return [_PICK_SAME.get(w, w) for w in t.split()]


def pick_choice(text: str, choices, keyless: bool = False) -> str:
    """Which of a choice card's choices the user said: its answer id, "cancel", or "unclear".
    `choices`: (answer, label) pairs as the card shows them. A label is picked when the words said are (nearly) all in
    it and it is the only one that fits: "Dr. Doom" -> "Doctor Doom"; "the first one", "the second" by place.
    `keyless`: heard with no key held (the room is listening too): the words must be almost only the choice."""
    pairs = [(str(a), str(l)) for a, l in choices if str(a)]
    words = _pick_words(text)
    if not pairs or not words or len(words) > (10 if keyless else 14):
        return "unclear"
    plain = " ".join(words)
    if _PICK_CANCEL.match(plain):
        return "cancel"
    said = [w for w in words if w not in _PICK_FILLER]
    if not said:
        return "unclear"
    if len(said) == 1 and said[0] in _PICK_ORDINAL and said[0] not in ("one",):
        i = _PICK_ORDINAL[said[0]]
        return pairs[i][0] if -len(pairs) <= i < len(pairs) else "unclear"
    best, best_score, tie = "", 0.0, False
    for answer, label in pairs:
        lw = set(_pick_words(label))
        if not lw:
            continue
        # a whole word counts fully; a word that is only the start of one ("Avenger", "doomsday" for "Doom") counts less,
        # so "doomsday" picks "Avengers: Doomsday" over "Doctor Doom"
        hit = sum(1.0 if w in lw else 0.8 if len(w) >= 4 and any(x.startswith(w) or w.startswith(x) for x in lw
                                                                   if len(x) >= 4) else 0.0 for w in said)
        score = hit / len(said)
        if score > best_score:
            best, best_score, tie = answer, score, False
        elif score == best_score and score > 0:
            tie = True
    need = 0.8 if keyless else 0.6
    return best if best and not tie and best_score >= need else "unclear"


# Phase 5 (d): a spoken answer to the stuck card. "done"/"yes"/"I did it" = I
# did it, "skip" = Skip, "stop" = Stop. A bare "no", or anything else, is unclear.
_STUCK_DID = re.compile(r"\b(?:yes|yeah|yep|yup|done|did it|i did|i've done it|finished|it worked|got it)\b", re.I)
_STUCK_SKIP = re.compile(r"\bskip(?: it| this| that)?\b", re.I)
_STUCK_STOP = re.compile(r"\bstop\b", re.I)


def stuck_answer(text: str) -> str:
    """"did_it", "skip", "stop" or "unclear" for a spoken answer to the stuck card."""
    t = (text or "").strip()
    if not t or len(t) > 40 or re.search(r"\b(?:don'?t|do not|not)\b", t, re.I):
        return "unclear"
    hits = [a for a, rx in (("did_it", _STUCK_DID), ("skip", _STUCK_SKIP), ("stop", _STUCK_STOP)) if rx.search(t)]
    return hits[0] if len(hits) == 1 else "unclear"


# Phase 6 (d): the away card, "Carry on from here" or "Go back".
_AWAY_ON = re.compile(r"\b(?:carry on|continue|keep going|stay|from here|here)\b", re.I)
_AWAY_BACK = re.compile(r"\b(?:go back|back|return)\b", re.I)


def away_answer(text: str) -> str:
    """"carry_on", "go_back" or "unclear" for a spoken answer to the away card."""
    t = (text or "").strip()
    if not t or len(t) > 40 or re.search(r"\b(?:don'?t|do not|not)\b", t, re.I):
        return "unclear"
    on, back = bool(_AWAY_ON.search(t)), bool(_AWAY_BACK.search(t))
    return "carry_on" if on and not back else "go_back" if back and not on else "unclear"


# Phase 7 (a): the folder card. "Always" must be said; a bare yes is Allow once.
_FOLDER_ALWAYS = re.compile(r"\b(?:always|every ?time|for good|from now on)\b", re.I)


def folder_answer(text: str) -> str:
    """"allow_once", "always", "deny" or "unclear" for a spoken answer to the folder card."""
    t = (text or "").strip()
    if not t or len(t) > 40:
        return "unclear"
    if re.search(r"\b(?:don'?t|do not|never|no|nope|deny)\b", t, re.I):
        return "deny"
    if _FOLDER_ALWAYS.search(t):
        return "always"
    return "allow_once" if yes_no(t) == "yes" or re.search(r"\b(?:once|allow|this time)\b", t, re.I) else "unclear"


# Phase 4: "undo that" takes back the last reversible action (the router's undo shortcut).
_UNDO = re.compile(r"^\W*(?:(?:ok(?:ay)?|oops|please|oculiz|actually)\W+)*(?:(?:can|could|would) you\s+)?(?:please\s+)?"
                   r"(?:undo|take (?:that|it) back|revert|put (?:it|that) back)"
                   r"(?:\s+(?:that|it|this|the last (?:one|thing|action|change)|what you (?:just )?did))?"
                   r"(?:\s+please)?\W*$", re.I)


def is_undo(text: str) -> bool:
    return bool(_UNDO.match(text or ""))


# F106: "undo the todo.txt move", "undo the invoices changes": an undo that names what it is about (the resolver
# decides which task that is).
_UNDO_NAMED = re.compile(r"^\W*(?:please\s+)?(?:undo|revert|take\s+back)\s+(?:the|my|that|those)\s+\S.{0,60}$", re.I)


def is_undo_named(text: str) -> bool:
    return bool(_UNDO_NAMED.match(text or "")) and not is_undo(text)


# -- phase 7: Files ------------------------------------------------------------------------
# A request about files and folders, which the Files profile does without the screen.
_FILE_NOUN = (r"(?:files?|folders?|downloads|desktop|documents|pictures|photos?|images?|screenshots?|screen shots?|"
              r"pdfs?|invoices?|receipts?|installers?|dmgs?|zips?|archives?|spreadsheets?|videos?|movies?|"
              r"music|songs?|docs?|attachments?|statements?)")
_FILES_REQUEST = re.compile(
    r"\b(?:tidy(?:\s+up)?|organi[sz]e|clean\s+up|declutter|sort(?:\s+out)?|clear\s+out)\b.{0,40}?\b"
    + _FILE_NOUN + r"\b"
    r"|\brename\b.{0,40}?\b" + _FILE_NOUN + r"\b"
    r"|\b(?:find|locate|look\s+for|search\s+(?:for|my)|where(?:'s|\s+is|\s+are))\b.{0,40}?\b"
    r"(?:pdfs?|invoices?|receipts?|screenshots?|installers?|spreadsheets?|files?|documents?|downloads?|"
    r"photos?|statements?|resumes?|résumés?|cvs?|contracts?|letters?)\b"
    r"|\b(?:delete|trash|remove|get\s+rid\s+of|throw\s+away|bin)\b.{0,30}?\b(?:the|my|these|those|all|old)\s+"
    r"(?:\w+\s+)?" + _FILE_NOUN + r"\b.{0,20}?\b(?:in|from|on)\s+(?:my|the|this)\b"
    r"|\b(?:move|copy|trash|put|file)\b.{0,40}?\b" + _FILE_NOUN + r"\b.{0,40}?\b(?:into|in|to)\b.{0,30}?"
    r"\b(?:folders?|downloads|desktop|documents|pictures|trash)\b"
    r"|\b(?:what(?:'s|\s+is|\s+are)\s+in|list|what\s+files)\b.{0,20}?\b(?:this|that|the|my)\s+"
    r"(?:folder|downloads|desktop|documents|pictures)\b"
    # phase 7.2 (j): sizes, duplicates, new folders, names
    r"|\b(?:how\s+big|how\s+much\s+space|size\s+of|biggest|largest|smallest)\b.{0,40}?\b"
    r"(?:files?|folders?|downloads|desktop|documents|pictures)\b"
    r"|\b(?:which|what)\s+files\b.{0,40}?\b(?:in|on)\s+(?:my|the|this)\s+"
    r"(?:folder|downloads|desktop|documents|pictures)\b"
    r"|\b(?:make|create|add)\b.{0,25}?\bfolders?\b.{0,60}?\b(?:in|on|inside)\s+(?:my|the|this)\s+"
    r"(?:folder|downloads|desktop|documents|pictures)\b"
    r"|\b(?:add|put|append|prefix)\b.{0,40}?\b(?:to|in|before|after)\s+(?:the\s+|their\s+)?(?:file\s*)?names?\b"
    r".{0,40}?\b" + _FILE_NOUN + r"\b",
    re.I)
# Words that are about something on screen, not a folder: never Files.
_FILES_NOT = re.compile(r"\b(?:button|tab|tabs|menu|link|page|website|site|email|inbox|cell|column|row|"
                        r"slide|spreadsheet\s+cell|toolbar|screen)\b"
                        # learning how, not having it done: Guide walks it
                        r"|\bhow\s+(?:do|can|could|would|should|to)\b|\bwalk\s+me\b|\bshow\s+me\s+how\b|\bteach\s+me\b",
                        re.I)


_GUIDE_WORDS = re.compile(r"\bhow\s+(?:do|can|could|would|should|to)\b|\bwalk\s+me\b|\bshow\s+me\s+how\b|"
                          r"\bteach\s+me\b", re.I)


# Phase 7.2 (f): a settings request the Files profile does with a recipe
# ("turn on dark mode", "set the volume to 30", "change my wallpaper to …").
# "How do I…" and "walk me through…" stay with Guide (_FILES_NOT).
_SETTING_VERB = r"(?:turn|switch|set|put|change|make|use|enable|disable|go|lower|raise|mute|unmute)"
_SETTINGS = {
    "dark_mode": re.compile(r"\b(?:dark|light)\s+(?:mode|theme|appearance)\b", re.I),
    "volume": re.compile(r"\b(?:the\s+|my\s+)?(?:volume|sound)\b", re.I),
    "wallpaper": re.compile(r"\b(?:wallpaper|desktop\s+(?:background|picture)|background\s+(?:picture|image))\b",
                            re.I),
}
_SETTING_ACT = re.compile(r"\b" + _SETTING_VERB + r"\b|\b(?:on|off|up|down)\b|\d+\s*%?", re.I)


def settings_named(text: str) -> list[str]:
    """The recipes a request names and asks to change ("dark mode on": dark_mode)."""
    from .terminal import rules9

    t = text or ""
    if _GUIDE_WORDS.search(t):
        return []
    device = rules9.settings_named(t)  # phase 9, P6: brightness, Bluetooth, keep awake …
    if not _SETTING_ACT.search(t) or _FILES_NOT.search(t):
        return device
    return [name for name, rx in _SETTINGS.items() if rx.search(t)] + device


def files_request(text: str) -> bool:
    """ "Tidy my Downloads", "rename these screenshots by date", "find the PDF
    from last week", "move my invoices into a folder", "what's in this folder".
    A folder path counts as "the folder" (F63: "what's in ~/Oculiz Demo",
    "delete the installers in C:\\Users\\sam\\Demo")."""
    t = text or ""
    words = _strip_paths(t, " ")  # a folder's own name ("~/Work/Inbox") is no sign of the screen
    named = _strip_paths(t, " the folder ")
    if settings_named(t):
        return True  # phase 7.2 (f): settings recipes run in the Files profile
    return bool(_FILES_REQUEST.search(t) or _FILES_REQUEST.search(named)) and not _FILES_NOT.search(words)


_NAMED_FOLDERS = {"downloads": "~/Downloads", "download": "~/Downloads", "desktop": "~/Desktop",
                  "documents": "~/Documents", "pictures": "~/Pictures", "movies": "~/Movies", "music": "~/Music"}
# "in Pictures/Goa": a named folder with a subfolder after it (phase 7.2 (j)) keeps the subfolder.
_NAMED = re.compile(r"\b(?:my|the|in|from|of)\s+(downloads?|desktop|documents|pictures|movies|music)\b"
                    r"((?:[\\/][^\s\\/\"'“”,;:!?]+)*)", re.I)
# A folder path: ~/x, /x, and on Windows (F62) a drive letter (C:\\x, C:/x),
# a UNC share (\\\\server\\share) or ~\\x. Quoted, it ends at the quote;
# unquoted, it may run on over spaces ("~/Oculiz Demo") until a joining word.
_PATH_START = r"(?:~(?=[\\/]|\s|$)|/|[A-Za-z]:[\\/]|\\\\[^\s\\/\"'“”]+[\\/])"
_QUOTED_PATH = re.compile(r"[\"“'‘](" + _PATH_START + r"[^\"“”'‘’]*)[\"”'’]")
_A_PATH = re.compile(r"(?:^|\s)(" + _PATH_START + r"[^\s\"'“”]*"
                     r"(?:\s(?!(?:by|and|into|to|from|for|with|on|please)\b)[^\s\"'“”]+)*)", re.I)


def _a_path(text: str) -> re.Match | None:
    return _QUOTED_PATH.search(text) or _A_PATH.search(text)


def _strip_paths(text: str, repl: str) -> str:
    return _A_PATH.sub(repl, _QUOTED_PATH.sub(repl, text))
_THIS = re.compile(r"\b(?:this|that|the\s+open|the\s+current)\s+folder\b|\bhere\b|\bthese\b", re.I)


# "C:\x\trades.csv, in this file build a chart": the path ends at the file's ending; its folder is what's named.
_FILE_END = re.compile(r"^(.*?\.(?:pdf|docx?|xlsx?|xlsm|csv|tsv|pptx?|txt|md|rtf|json|zip|png|jpe?g|heic|webp|mp4|mov|"
                       r"mp3))(?=$|[\s,;:!?\"'”)]|\.(?:\s|$))", re.I)


def _folder_of_file(path: str) -> str:
    m = _FILE_END.match(path)
    if not m:
        return path
    head = re.sub(r"[\\/][^\\/]*$", "", m.group(1))
    return head or path


def files_folder(text: str) -> str:
    """The folder a Files request names: "~/Downloads" (a named one), a path
    ("~/Projects/2026", "/Users/me/x"), "front" ("this folder", "these",
    "here": Finder's front window), or "" (none: Files asks which)."""
    t = text or ""
    m = _a_path(t)
    if m:
        return _folder_of_file(m.group(1).rstrip(".,;:!?").strip())
    m = _NAMED.search(t)
    if m:
        return _NAMED_FOLDERS[m.group(1).lower()] + (m.group(2) or "").replace("\\", "/").rstrip(".")
    if _THIS.search(t):
        return "front"
    return ""
