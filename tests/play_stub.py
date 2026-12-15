"""PR D1: one stub for tests that send "play X on youtube / spotify" (a code turn, backend/companion/play.py).

install(mp): the worker's lookup is a miss (so the results page opens, as the Files turn did before PR D1), and the
companion's HOST.open_url records instead of opening (the home guard blocks a real one). Returns the list of opened
links. A test that wants a hit sets play.LOOKUP itself afterwards. Used by conftest's `play_stub` fixture and by
tests/router_eval/run.py."""

from __future__ import annotations


def install(mp) -> list[str]:
    from backend.companion import play, session

    opened: list[str] = []

    async def miss(site, q):
        return {"url": "", "via": "", "credits": 0, "reason": "none"}

    mp.setattr(play, "LOOKUP", miss)
    mp.setattr(session.HOST, "open_url", lambda url: opened.append(url), raising=False)
    return opened
