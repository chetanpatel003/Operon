"""Turns a static HTML page in tests/fixtures/uix_c/ into a FakeDriver Screen: its text (blank line between blocks),
its buttons and links as controls, a password input as a secure textbox. No browser, no network."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from backend.companion.autopilot.fake_driver import FakeControl, Screen

DIR = Path(__file__).parent / "fixtures" / "uix_c"
_BLOCK = {"article", "section", "nav", "h1", "h2", "div", "body"}


class _P(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.blocks: list[list[str]] = [[]]
        self.controls: list[FakeControl] = []
        self._in = ""
        self._text = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in _BLOCK:
            self.blocks.append([])
        if tag == "input" and a.get("type") == "password":
            self.controls.append(FakeControl("textbox", a.get("name", "Password"), secure=True))
        elif tag == "input":
            self.controls.append(FakeControl("textbox", a.get("name", "")))
        self._in, self._text = tag, ""

    def handle_data(self, data):
        self._text += data

    def handle_endtag(self, tag):
        t = self._text.strip()
        if tag == "title":
            self.title = t
        elif tag in ("p", "h1", "a", "button", "label") and t:
            self.blocks[-1].append(t)
            if tag == "button":
                self.controls.append(FakeControl("button", t))
            elif tag == "a":
                self.controls.append(FakeControl("link", t))
        self._text = ""


def load_screen(name: str, where: str, screen_name: str = "page") -> Screen:
    p = _P()
    p.feed((DIR / name).read_text(encoding="utf-8"))
    blocks = ["\n".join(b) for b in p.blocks if b]
    return Screen(screen_name, p.controls, data_text="\n\n".join(blocks), title=p.title, where=where)
