"""Shared builders for the UIX-A tests: controls, observations, scopes."""

from __future__ import annotations

from backend.companion.autopilot.translator import translate
from backend.companion.autopilot.types import Control, Lane, Observation

WHERE = "https://flights.example.com/search"
REQUEST = "find flights from Delhi to Mumbai on the 20th on flights.example.com"
COMMIT_REQUEST = "book the cheapest flight from Delhi to Mumbai on flights.example.com and pay"


def C(ref, role, name, state=(), secure=False, value=None, hidden=False):
    return Control(ref=ref, role=role, name=name, state=frozenset(state), value=value, secure=secure, hidden=hidden,
                   fingerprint={"role": role, "name": name, "path": [str(ref)]})


def obs(controls, data_text="", where=WHERE, lane=Lane.WEB):
    return Observation(lane=lane, controls=tuple(controls), data_text=data_text, title="t", where=where)


def cmd(text):
    p = translate(text)
    assert p.ok, (text, p.reason)
    return p.command
