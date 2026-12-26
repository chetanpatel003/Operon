"""Bug 177: Enter for a new line in an email's text was taken for a send: 1.2 s of waiting, then "DID NOT SEND"."""

from __future__ import annotations

from tests.test_act_and_check import Search, run, shell  # noqa: F401


async def test_an_enter_that_is_only_a_new_line_is_no_message_that_wasnt_sent(monkeypatch):
    monkeypatch.setattr(Search, "box", "Message body")
    page, reads = Search(None, lands=None), []

    async def peek():
        reads.append(1)
        return ()
    async def typing_in():
        return {"box": True, "secure": False, "name": "Message body", "page": ""}
    page.peek, page.typing_in = peek, typing_in
    _, p, took = await run(page, 'type @2 "a line"\nkey "Enter"\n' * 3, 'done "x"\n', goal="write three lines")
    assert page.presses == 3 and not reads and took < 1.0
    assert "DID NOT SEND" not in p.requests[1].history
