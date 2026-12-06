"""F59: one kept-alive HTTPS connection to Oculiz's server across turns.

Every Oculiz AI call used to open a new client, so every turn paid for a new
TLS connection to Cloudflare (0.4–1.3 s from India, more on a bad moment).
Calls now share one httpx client per event loop, and the companion opens the
connection early with warm() when the talk key goes down or the type box
opens, so the turn's call finds it ready. warm() is a GET of the server's
/healthz: no token, no credits.
"""

from __future__ import annotations

import asyncio
import time

import httpx

KEEPALIVE_S = 120.0  # how long an idle connection is kept (httpx's default is 5 s)

_client: httpx.AsyncClient | None = None
_loop: asyncio.AbstractEventLoop | None = None
_warming: asyncio.Task | None = None


def http_client() -> httpx.AsyncClient:
    """The shared client for the running event loop (a new loop, as in tests
    and evals that call asyncio.run per turn, gets its own)."""
    global _client, _loop
    loop = asyncio.get_running_loop()
    if _client is None or _loop is not loop or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(600.0, connect=10.0),
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4, keepalive_expiry=KEEPALIVE_S),
        )
        _loop = loop
    return _client


async def _warm() -> float | None:
    from .. import oculiz_account

    t0 = time.perf_counter()
    try:
        await http_client().get(oculiz_account.server_url() + "/healthz", timeout=10.0)
    except Exception:
        return None
    return (time.perf_counter() - t0) * 1000


def warm() -> asyncio.Task | None:
    """Open the connection now, in the background, if Oculiz AI is what will
    answer (signed in). One at a time; never blocks the caller."""
    global _warming
    from .. import oculiz_account

    try:
        if not oculiz_account.has_token():
            return None
    except Exception:
        return None
    if _warming is not None and not _warming.done():
        return _warming
    _warming = asyncio.get_running_loop().create_task(_warm())
    return _warming
