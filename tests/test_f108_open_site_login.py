"""F108: "open my irctc and log in with my account" is a web request: code opens the site's sign-in page
(open_url, rule words:open_site, no Files model) and says the user signs in there; nothing is typed, ever. A short
clarification right after ("on the browser", "in Chrome", "no, the PDF") continues the same task."""

from __future__ import annotations

import pytest

import context_harness as C


def _urls(rec) -> list[str]:
    return [a for argv in rec.opened for a in argv if str(a).startswith("http")]


def _typed(turn) -> list:
    return [s for s in turn.trace.get("steps") or [] if s.get("cmd") in ("type", "set_value", "keys")] + \
        [e for e in turn.events if e.get("type") == "input"]


def test_open_my_irctc_and_log_in_opens_the_sign_in_page_and_types_nothing(monkeypatch):
    turns, home, rec = C.run_script({"turns": [{"text": "open my irctc and log in with my account"}]}, monkeypatch)
    try:
        t = turns[0]
        assert t.trace["router"]["rule"] == "words:open_site", t.trace["router"]
        assert not t.calls  # code opened it: no model call
        urls = _urls(rec)
        assert len(urls) == 1 and "irctc.co.in" in urls[0], rec.opened
        assert not _typed(t)
        assert "sign in" in t.said.lower() and "irctc" in t.said.lower(), t.said
    finally:
        C.cleanup(home)


@pytest.mark.parametrize("clarify", ["on the browser", "in Chrome", "no, the PDF"])
def test_a_short_clarification_continues_the_same_task(monkeypatch, clarify):
    turns, home, _ = C.run_script({"turns": [
        {"text": "open my irctc and log in with my account"},
        {"text": clarify}]}, monkeypatch)
    try:
        assert turns[1].task_id == turns[0].task_id, (turns[1].resolver, turns[1].trace.get("router"))
        assert turns[1].resolver.get("decision") == "continue"
    finally:
        C.cleanup(home)


def test_known_sites_still_open_by_code_and_a_bare_service_name_is_not_files(monkeypatch):
    turns, home, rec = C.run_script({"turns": [{"text": "open gmail and sign in"}]}, monkeypatch)
    try:
        assert turns[0].trace["router"]["rule"] == "words:open_site" and not turns[0].calls
        assert any("google.com" in u for u in _urls(rec)), rec.opened
        assert not _typed(turns[0])
    finally:
        C.cleanup(home)


@pytest.mark.parametrize("words,clarify", [("on the browser", True), ("in Chrome", True), ("no, the PDF", True),
                                           ("I meant the invoice", True), ("my calendar", False),
                                           ("the weather", False), ("in my downloads folder please", False)])
def test_only_short_clarifications_count_as_one(words, clarify):
    from backend.companion import resolve

    assert bool(resolve.CLARIFY.match(words)) is clarify
