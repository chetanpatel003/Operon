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
    r"\b(?:turn|switch)\s+(?:the\s+|my\s+)?(?:bluetooth|wi-?fi|night\s*(?:shift|light))\s+(?:on|off)\b|"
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

ALL = [_P6]  # later packs add theirs

_SETTINGS = {
    "brightness": r"\bbright|\bdim(?:mer)?\b",
    "bluetooth": r"\bbluetooth\b",
    "wifi": r"\bwi-?fi\b",
    "night_shift": r"\bnight\s*(?:shift|light)\b",
    "keep_awake": r"\bawake\b|\blet\b.{0,30}\bsleep\b",
    "lock_screen": r"\block\b",
}


def matches(text: str) -> bool:
    return any(rx.search(text or "") for rx in ALL)


def settings_named(text: str) -> list[str]:
    """The P6 recipes a request asks to change (what its scope covers)."""
    t = text or ""
    if not _P6.search(t):
        return []
    return [name for name, rx in _SETTINGS.items() if re.search(rx, t, _I)]
