"""Phase 9: the words that send a request to Files for packs P5-P10 (words.kind
and intent.settings_named use these). They are checked before the screen-words
guard, so "lock my screen" is a thing to do, not a question about the screen;
"how do I …" stays with Guide (checked first by the caller)."""

from __future__ import annotations

import re

_I = re.I
_P6 = re.compile(
    r"\b(?:make|turn)\b.{0,25}\b(?:brighter|dimmer)\b|"
    r"\b(?:set|turn|raise|lower|increase|reduce|dim)\b.{0,20}\b(?:brightness|(?:the|my)\s+(?:screen|display))\b|"
    r"\bbrightness\b.{0,25}(?:\b(?:up|down|badhao|badha|kam)\b|\d)|"
    r"\b(?:turn|switch)\s+(?:on|off)\s+(?:the\s+|my\s+)?(?:bluetooth|wi-?fi|night\s*(?:shift|light)|do\s+not\s+disturb|"
    r"dnd|firewall)\b|"
    r"\b(?:turn|switch)\s+(?:the\s+|my\s+)?(?:bluetooth|wi-?fi|night\s*(?:shift|light)|do\s+not\s+disturb|dnd)"
    r"\s+(?:on|off)\b|\b(?:do\s+not\s+disturb|dnd)\s+(?:chalu|band|on|off)\s+kar|"
    # "wifi band karo", "bluetooth off" said as an order; "is my wifi on" is a question
    r"\b(?:bluetooth|wi-?fi|night\s*(?:shift|light))\s+(?:ko\s+)?(?:band|bandh|chalu|on|off)\s+(?:kar|ho\s+ja)|"
    r"^\W*(?:please\s+)?(?:bluetooth|wi-?fi|night\s*(?:shift|light))\s+(?:band|bandh|chalu|on|off)\W*$|"
    r"\bkeep\b.{0,30}\bawake\b|\b(?:don'?t|do\s+not)\s+let\b.{0,30}\bsleep\b|"
    r"\block\b\s+(?:my\s+|the\s+)?(?:screen|computer|mac|pc|laptop)\b|\b(?:screen|laptop|computer)\s+lock\s+kar|"
    r"^\W*(?:please\s+)?(?:restart|reboot|shut\s*down|power\s*off|sleep|sign\s*out|log\s*(?:out|off))"
    r"(?:\s+(?:my|the|this)\s+(?:computer|mac|macbook|pc|laptop))?(?:\s+(?:in|at|after)\b.*|\s+now|\s+please)?\W*$|"
    r"\bput\b.{0,25}\b(?:computer|mac|pc|laptop)\b.{0,10}\bto\s+sleep\b|"
    r"\b(?:computer|laptop|mac|pc)\s+(?:ko\s+)?(?:band|bandh|restart)\s+kar|"
    r"\bdefault\s+browser\b", _I)

_P5 = re.compile(
    r"\bbattery\s+(?:health|cycles?|condition)\b|\b(?:health\s+of\s+my\s+battery|how'?s\s+my\s+battery)\b|"
    r"\bbattery\s+(?:kaisi|kitni)\b|"
    r"\b(?:is|are)\s+(?:my|the|this)\s+(?:mac|computer|laptop|pc|files)\s+(?:been\s+)?backed\s+up\b|"
    r"\bbackup\s+(?:status|hua|hai)\b|\b(?:last|latest)\s+backup\b|"
    r"\b(?:disk|drive|mac|computer|laptop|pc)\b.{0,15}\bencrypted\b|\b(?:filevault|bitlocker)\b|"
    r"\b(?:is|check)\b.{0,15}\bfirewall\b|"
    r"\bwhat(?:'s|\s+is)\s+(?:my|the)\s+(?:wi-?fi|ip(?:\s+address)?|local\s+ip)\b|\bwi-?fi\s+(?:ka\s+naam|signal)\b|"
    r"\bis\s+(?:the\s+|my\s+)?internet\s+(?:ok(?:ay)?|working|up|down|fine)\b|\binternet\s+chal\b|"
    r"\bspeed\s*test\b|\b(?:internet|wi-?fi)\s+speed\b|"
    r"\bupdates?\s+(?:for|available\s+for|pending\s+on)\s+(?:my|this|the)\s+(?:computer|mac|laptop|pc)\b|"
    r"\b(?:system|software|windows|mac\s*os)\s+updates?\b|\bis\s+my\s+(?:computer|mac|laptop|pc)\s+up\s+to\s+date\b|"
    r"\bwhat(?:'s|\s+is)\s+(?:plugged|connected)\b|\b(?:connected|plugged[\s-]in)\s+devices\b|"
    r"\b(?:laptop|computer|mac)\s+mein\s+kya\s+(?:laga|connected)\b|"
    r"\bhow\s+long\b.{0,30}\b(?:since\s+(?:a|the|my)\s+restart|been\s+(?:on|running))\b|\buptime\b", _I)

_PLAY = r"\bplay\b.{0,40}\b(?:music|videos?|movies|downloads)\s+folder\b|"
_SHOT = re.compile(r"\b(?:take|grab|capture|get)\b.{0,20}\bscreen\s*shot\b|^\W*(?:please\s+)?screen\s*shot\W*$|"
                   r"\bscreen\s*shot\s+(?:le\b|lo\b|lelo|nikal)|\bcapture\s+(?:my|the|this)\s+(?:screen|window)\b",
                   _I)
_EJECT = re.compile(r"\b(?:eject|safely\s+remove|unmount)\b|\b(?:pen\s*drive|usb)\s+nikal", _I)
_P8 = re.compile(
    r"\b(?:pause|resume|play|skip)\s+(?:the\s+|my\s+)?(?:music|song|track)\b|\bnext\s+(?:song|track)\b|"
    r"\b(?:gaana|gana|music)\s+(?:band|bandh|roko|chalao|badlo)\b|\bagla\s+(?:gaana|gana)\b|"
    r"\bprint\b.{0,60}\.(?:pdf|docx?|xlsx?|pptx?|txt|md|csv|png|jpe?g|heic|sh|exe|dmg|pkg|msi|zip|py)\b|"
    r"\.(?:pdf|docx?|txt|png|jpe?g)\s+(?:ko\s+)?print\s+kar|"
    r"\bcopy\s+(?:the\s+)?(?:path|text|contents?)\s+(?:of|from)\b.{0,60}\.\w{2,4}\b|"
    + _PLAY + _SHOT.pattern + "|" + _EJECT.pattern, _I)

_P7 = re.compile(  # network changes (refused with the reason) and the Hinglish download
    r"\bflush\b.{0,12}\bdns\b|\bdns\b.{0,12}\bflush\b|\b(?:change|set|reset)\s+(?:my\s+|the\s+)?(?:dns|proxy)\b|"
    r"\b(?:connect|turn\s+on|set\s+up)\s+(?:to\s+|my\s+|the\s+|a\s+)?vpn\b|"
    r"https?://\S+\s+(?:ko\s+)?download\s+kar|\bdownload\s+kar\w*\s+https?://", _I)
_P9 = re.compile(
    r"^\W*(?:please\s+)?back\s*up\s+(?:my\s+|this\s+|the\s+)?(?:mac|computer|laptop|pc|files)\b|"
    r"\b(?:start|run|do|take)\b.{0,15}\bback\s*up\b|\bbackup\s+(?:le\s+lo|lelo|chalu|shuru|kar)|"
    r"\bscan\b.{0,30}\b(?:virus|viruses|malware)\b|\bvirus\s+scan\b|\bscan\s+my\s+(?:computer|pc|laptop|mac)\b|"
    r"\bsuspicious\b.{0,30}\bdownloads?\b|\bdownloads?\b.{0,30}\bsuspicious\b", _I)

_P10 = re.compile(
    r"\bautomations?\b(?!\s+(?:tools?|software|testing))(?=.*\b(?:do\s+i\s+have|my|list|show|pause|resume|delete|remove|"
    r"stop)\b)|\b(?:what|list|show|pause|resume|delete|remove|stop|change|reschedule)\b.{0,30}\bautomations?\b|"
    r"\b(?:every|each)\s+(?:day|week|month|morning|evening|weekday|monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday)\b.{0,60}\b(?:tidy|clean|organi[sz]e|sort)\b|"
    r"\b(?:tidy|clean|organi[sz]e|sort)\b.{0,60}\b(?:every|each)\s+(?:day|week|month|weekday|monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday)\b|"
    r"\bhar\s+(?:din|roz|hafte|mahine|somvar|mangalvar|budhvar|guruvar|shukravar|shanivar|ravivar)\b.{0,60}"
    r"\b(?:saaf|tidy|clean)\b|"
    r"\b(?:when(?:ever)?|if)\b.{0,50}\b(?:lands?|arrives?|appears?|shows?\s+up|comes?)\b.{0,30}"
    r"\b(?:downloads|desktop|documents|pictures)\b|\bjab\b.{0,30}\b(?:downloads|desktop)\b.{0,30}\baa?ye?\b|"
    r"\b(?:pause|resume|delete|review)\b.{0,20}\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|daily|"
    r"weekly)\b.{0,20}\b(?:one|tidy|filing|automation)\b|\breview\s+my\b.{0,40}\b(?:tidy|filing)\b", _I)

ALL = [_P5, _P6, _P7, _P8, _P9, _P10]  # later packs add theirs
_ASKED = {"screenshot": _SHOT, "eject": _EJECT}


def asked(op: str, text: str) -> bool:
    """Did the user's own words ask for this? (Else it gets a card.)"""
    return bool(_ASKED[op].search(text or ""))

_SETTINGS = {
    "brightness": r"\bbright|\bdim(?:mer)?\b",
    "bluetooth": r"\bbluetooth\b",
    "wifi": r"\bwi-?fi\b",
    "night_shift": r"\bnight\s*(?:shift|light)\b",
    "keep_awake": r"\bawake\b|\blet\b.{0,30}\bsleep\b",
    "lock_screen": r"\block\b",
}


_IT = r"(?:it|that|them|those|(?:that|this|the)\s+(?:one|automation)s?)(?:\s+please)?\W*$"
_LEAD_IN = r"^\W*(?:(?:ok(?:ay)?|now|and|then|also|please|no|actually)\W+)*"
_FOLLOW = {
    "delete": re.compile(_LEAD_IN + r"(?:delete|remove|trash|cancel|get\s+rid\s+of|scrap)\s+" + _IT, _I),
    "pause": re.compile(_LEAD_IN + r"(?:pause|disable|turn\s+off|switch\s+off|hold)\s+" + _IT, _I),
    "resume": re.compile(_LEAD_IN + r"(?:resume|enable|unpause|turn\s+on|switch\s+on|restart)\s+" + _IT, _I),
    "list": re.compile(_LEAD_IN + r"(?:show|list)\s+(?:me\s+)?" + _IT, _I),
}


def automation_follow_up(text: str) -> str:
    """F97: what a bare "delete it", "pause that" asks, when "it" is an automation. "" when it asks nothing."""
    return next((how for how, rx in _FOLLOW.items() if rx.search(text or "")), "")


_DND = re.compile(r"\b(?:do\s+not\s+disturb|dnd)\b", _I)
_DND_CHANGE = re.compile(r"\b(?:turn|switch|enable|disable|set|put|on|off|chalu|band|kar)\b", _I)
_HOW_TO = re.compile(r"\bhow\s+(?:do|can|could|would|should|to)\b|\bwalk\s+me\b|\bteach\s+me\b", _I)
_POWER_WORDS = {"shutdown": re.compile(r"\b(?:shut\s*down|power\s*off|turn\s+off\s+(?:my|the)\s+"
                                       r"(?:computer|mac|pc|laptop)|(?:laptop|computer)\s+band)\b", _I),
                "restart": re.compile(r"\b(?:restart|reboot)\b", _I)}


def code_answer(text: str) -> str:
    """What Oculiz says itself, with no model call: Do Not Disturb, and a shutdown or restart for later."""
    from ..platform import recipes
    from .run import _DELAY

    t = text or ""
    if _HOW_TO.search(t):
        return ""
    if _DND.search(t) and _DND_CHANGE.search(t):
        return recipes.DROPPED["do_not_disturb"]
    if _P6.search(t) and _DELAY.search(t):
        for what, rx in _POWER_WORDS.items():
            if rx.search(t):
                return f"I can't schedule a {what} yet."
    return ""


def about_automation(text: str) -> bool:
    """Making or managing an automation: the words are about Oculiz's schedule, not about files to change now."""
    return bool(_P10.search(text or ""))


def matches(text: str) -> bool:
    return any(rx.search(text or "") for rx in ALL)


def settings_named(text: str) -> list[str]:
    """The P6 recipes a request asks to change (what its scope covers)."""
    t = text or ""
    if not _P6.search(t):
        return []
    return [name for name, rx in _SETTINGS.items() if re.search(rx, t, _I)]
