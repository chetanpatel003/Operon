"""PR D1 (feature/play-media): "play X on youtube", "play X on spotify", "play X" (YouTube), by code.

1. The worker's POST /ai/play finds it: the site's own search API first (0 credits), else a paid web search
   (3 credits, only when a link is found). Only a link of the site's playable kind is ever opened: checked there, and
   again here (PLAYABLE).
2. Found: opened through act() and the gate (profile "play": open_url only). A Spotify track opens in the Spotify app
   when it is installed (spotify:track:<id>, judged by the gate as its open.spotify.com page); on the Mac the play key
   goes only when that track is loaded and paused.
3. Not found (or busy, signed out): Autopilot starts on the site's results page when its setting is on; otherwise the
   results page opens, with a line written by code.
4. After a step that cost credits (the paid search, an Autopilot run), once the turn is done: "Connect <Service> to play
   without using credits." (Connect / Not now / Don't ask again), at most once a week per service, never again after
   Don't ask again, and only for a service Connected apps can connect here.

The trace keeps the site's host, the way it was found, the outcome, the lookup's time and the credits: never what was
asked for, an id or a full link."""

from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import quote, quote_plus

from . import act as act_mod
from .terminal import words

SITE_NAME = {"youtube": "YouTube", "spotify": "Spotify"}
SITE_HOST = {"youtube": "www.youtube.com", "spotify": "open.spotify.com"}
SITE_DOMAIN = {"youtube": "youtube.com", "spotify": "spotify.com"}
PLAYABLE = {
    "youtube": (re.compile(r"^https://(?:www\.|m\.|music\.)?youtube\.com/watch\?v=[A-Za-z0-9_-]{11}(?:&|$)"),
                re.compile(r"^https://youtu\.be/[A-Za-z0-9_-]{11}(?:\?|$)")),
    "spotify": (re.compile(r"^https://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?"
                           r"(?:track|album|playlist|episode)/[A-Za-z0-9]{22}(?:\?|$)"),),
}
_SPOTIFY_TRACK = re.compile(r"^https://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?track/([A-Za-z0-9]{22})(?:\?|$)")

LOOKUP_TIMEOUT_S = 10.0
SPOTIFY_WAIT_S = 2.5          # the app's time to load the track before its state is read
LOOKUP = None                 # tests: async (site, q) -> {"url", "via", "credits", "reason"}

PLAYING = "Playing it on {name}."
PLAYING_APP = "Playing it in Spotify."
OPEN_IN_APP = "It's open in Spotify: press play if it doesn't start."
MISS = "I couldn't find that to play, so here are the results on {name}."
BUSY = "I can't look that up right now, so here are the results on {name}."
NUDGE = "Connect {name} to play without using credits."
NUDGE_CHOICES = (("connect", "Connect"), ("not_now", "Not now"), ("never", "Don't ask again"))


def playable(site: str, url: str) -> bool:
    return any(p.match(url or "") for p in PLAYABLE.get(site, ()))


def results_url(site: str, q: str) -> str:
    if site == "spotify":
        return "https://open.spotify.com/search/" + quote(q)
    return "https://www.youtube.com/results?search_query=" + quote_plus(q)


def spotify_uri(url: str) -> str:
    """spotify:track:<id> for an open.spotify.com track link; "" for anything else (only tracks open in the app)."""
    m = _SPOTIFY_TRACK.match(url or "")
    return f"spotify:track:{m.group(1)}" if m else ""


async def lookup(site: str, q: str) -> dict:
    """The worker's /ai/play. Never raises: {"url": "", "reason": signed_out | credits | limit | busy | off | none} on a
    miss. PR I: the request and what came back are a `play` line in the debug trace."""
    import time as _time

    from . import debug_trace

    t0 = _time.perf_counter()
    out = await _lookup(site, q)
    try:
        debug_trace.lookup_call("play", {"site": site, "q": q}, out, round((_time.perf_counter() - t0) * 1000))
    except Exception:
        pass
    return out


async def _lookup(site: str, q: str) -> dict:
    import httpx

    from .. import oculiz_account

    from ..clients import oculiz_conn

    token = oculiz_account.get_token() or ""
    if not token:
        return {"url": "", "reason": "signed_out"}
    try:
        # E9: the shared kept-alive connection (oculiz_conn, F59): no new TLS handshake per lookup
        r = await oculiz_conn.http_client().post(oculiz_account.server_url() + "/ai/play",
                                                 headers={"authorization": "Bearer " + token},
                                                 json={"site": site, "q": q}, timeout=LOOKUP_TIMEOUT_S)
    except Exception:
        return {"url": "", "reason": "busy"}
    if r.status_code == 401:
        return {"url": "", "reason": "signed_out"}
    if r.status_code == 429:
        try:
            why = str(r.json().get("reason") or "")
        except Exception:
            why = ""
        return {"url": "", "reason": "limit" if why == "limit" else "credits"}  # #57: the account's daily lookups
    if r.status_code not in (200, 404):
        return {"url": "", "reason": "busy"}
    try:
        d = r.json()
    except Exception:
        return {"url": "", "reason": "busy"}
    return {"url": str(d.get("url") or ""), "via": str(d.get("via") or ""), "credits": float(d.get("credits") or 0),
            "reason": str(d.get("reason") or "")}


def _settings_on(name: str) -> bool:
    from .. import settings

    fn = getattr(settings, name, None)
    return bool(fn and fn())


async def _say(turn, host, line: str) -> None:
    from . import loop as agent_loop

    await agent_loop._say(turn, host, line, 30)


async def _spotify_key(turn, host, uri: str, *, sleep=asyncio.sleep) -> str:
    """Mac: the play key only when OUR track is loaded and paused. "started" (it played by itself), "key" (sent,
    through act(): media_play, reversible, undo = pause; in scope, the words asked to play there), "unknown" (no state
    to read: Windows, Spotify not answering, or another track loaded: never resume that one). The state read is a
    read-only platform call."""
    from .platform import media
    from .platform.opener import os_kind

    os_name = os_kind()
    if os_name == "win":
        return "unknown"
    await sleep(SPOTIFY_WAIT_S)
    state = await asyncio.to_thread(media.spotify_state, os_name)
    if state is None or state[1] != uri:
        return "unknown"
    if state[0] == "playing":
        return "started"
    res = await act_mod.act(turn, host, act_mod.Action("media_play", {"app": "spotify"}), profile="play")
    return "key" if res.ok else "unknown"


def _connectable(site: str) -> bool:
    """Connected apps can connect this service here (set up, and Pro where the cloud needs it), and it isn't yet."""
    try:
        from ..connected_apps import catalog, service

        if site not in catalog.BY_SLUG:
            return False
        m = service.mode()
        if m == "none" or (m == "cloud" and not service._is_pro()):
            return False
        return catalog.BY_SLUG[site][1] not in service.connected_names()
    except Exception:
        return False


async def nudge(turn, host, site: str, *, now=time.time) -> str:
    """The Connect card, after the task is done. "" when it isn't shown; else the answer."""
    from .. import settings
    from .autopilot.turn import CHOICE_IDS

    if not _connectable(site) or not settings.nudge_due(site, now()):
        return ""
    name = SITE_NAME[site]
    ids = CHOICE_IDS[:len(NUDGE_CHOICES)]
    cid, fut = act_mod.CONFIRMS.open((*ids, "cancel", "dismiss"))
    try:
        turn.emit({"type": "confirm", "id": cid, "timeout_s": act_mod.CONFIRM_TIMEOUT_S, "kind": "choice",
                   "summary": NUDGE.format(name=name),
                   "choices": [{"answer": i, "label": label} for i, (_a, label) in zip(ids, NUDGE_CHOICES)]})
        got = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
    turn.emit({"type": "confirm_end", "id": cid, "answer": got})
    answer = NUDGE_CHOICES[ids.index(got)][0] if got in ids else "not_now"  # Esc, a timeout: not now
    settings.nudge_answered(site, answer, now())
    if answer == "connect":
        # the user's click on Connect: Settings opens at Connected apps (only their click there connects anything)
        turn.emit({"type": "settings_link", "section": "apps", "app": site, "label": f"Connect {name}", "now": True})
    s = turn.tr.step("nudge", {}, answer)
    s["service"] = site
    return answer


def prepare(turn, site: str) -> None:
    """The site the words name (or YouTube, for "play X") is the task's: its open passes the gate's in_scope row; for
    Spotify, the play key (media_play) is in the task's scope too. The play lane and the engine (E9) both start here."""
    from .autopilot.loop import seed_gate_scope

    seed_gate_scope(getattr(turn, "task", None), {SITE_DOMAIN[site]})
    if site == "spotify":
        from . import tasks as tasks_mod

        try:
            turn.task.add_user_rules([tasks_mod.ScopeRule("play", "spotify")])
        except Exception:
            pass


async def find(turn, host, site: str, q: str, *, dry: bool = False) -> dict:
    """The lookup, as the play lane does it: the user's connected account first (PR D2, no credits), then the worker's
    /ai/play (PR D1). {"done": outcome, "ms"} when Spotify already played on the active device (never in a dry run),
    else {"url" (playable, or ""), "via", "credits", "reason", "ms"}. Opens nothing."""
    from . import connected

    t0 = time.monotonic()
    mine = await connected.play(turn, host, site, q, dry=dry)
    if mine is not None and "done" in mine:
        return {"done": mine["done"], "ms": round((time.monotonic() - t0) * 1000)}
    found = mine if mine is not None else await (LOOKUP or lookup)(site, q)
    ms = round((time.monotonic() - t0) * 1000)
    url = str(found.get("url") or "")
    if url and not playable(site, url):
        url = ""  # the worker checked it too; a link of any other kind is never opened
    return {"url": url, "via": str(found.get("via") or "") if url else "results",
            "credits": float(found.get("credits") or 0) if url else 0.0,
            "reason": "" if url else str(found.get("reason") or "none"), "ms": ms}


def from_start(url: str) -> str:
    """A YouTube video asked for by name plays from its start. Live, 19 Dec: "play some lofi music" began 2 h 41 min
    into a 6-hour video, where the user's watch history had left it. A link that names its own time keeps it."""
    from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

    u = urlsplit(url or "")
    if u.path != "/watch" or not u.hostname or not u.hostname.endswith("youtube.com"):
        return url
    q = parse_qs(u.query, keep_blank_values=True)
    if "t" in q or "start" in q:
        return url
    return urlunsplit(u._replace(query=(u.query + "&" if u.query else "") + urlencode({"t": "0s"})))


async def open_found(turn, host, site: str, url: str) -> dict:
    """Open a found playable link through act() and the gate (profile "play"): a Spotify track in the Spotify app when
    it is installed, with the play key only when that track is loaded and paused. {"ok", "status", "app", "key",
    "line"}: the line to say when it opened."""
    if site == "youtube":
        url = from_start(url)
    uri = spotify_uri(url) if site == "spotify" else ""
    in_app = False
    if uri:
        from .platform import apps

        in_app = bool(await asyncio.to_thread(apps.find_app, "Spotify"))
    res = await act_mod.act(turn, host, act_mod.Action("open_url", {"url": uri if in_app else url}), profile="play")
    if not res.ok:
        return {"ok": False, "status": res.status, "app": in_app, "key": "", "line": ""}
    key = await _spotify_key(turn, host, uri) if in_app else ""
    line = (OPEN_IN_APP if in_app and key == "unknown" else PLAYING_APP if in_app
            else PLAYING.format(name=SITE_NAME[site]))
    return {"ok": True, "status": "ok", "app": in_app, "key": key, "line": line}


async def open_results(turn, host, site: str, q: str) -> str:
    """The site's results page, through act(): it becomes the task's page (Autopilot or the engine carries on there).
    act()'s status: "ok", or refused / cancelled.

    Jarvis (17 Dec 2026): with the Spotify app installed (the Store app too), the search opens IN THE APP
    (spotify:search:<words>, judged by the gate as its open.spotify.com page), never the website; the engine then
    starts the top match there. The website is for a computer without the app."""
    url = results_url(site, q)
    if site == "spotify" and await spotify_app_installed():
        url = "spotify:search:" + quote(q)
    res = await act_mod.act(turn, host, act_mod.Action("open_url", {"url": url}), profile="play")
    return "ok" if res.ok else str(res.status)


async def spotify_app_installed() -> bool:
    from .platform import apps

    try:
        return bool(await asyncio.to_thread(apps.find_app, "Spotify"))
    except Exception:
        return False


async def run(turn, host) -> None:
    turn.tr.set_path("play")
    # PR E1: what and where come from the intent call (turn.play_req); the word rule only when it failed
    got = getattr(turn, "play_req", None) or words.play_request(str(getattr(turn, "user_text", "") or ""))
    if got is None:  # the router sends only what play_request reads; nothing to do otherwise
        turn.tinfo["outcome"] = "error"
        return
    q, site = got
    name = SITE_NAME[site]
    prepare(turn, site)
    found = await find(turn, host, site, q)
    ms = found["ms"]
    if "done" in found:  # Spotify played on the active device (or the user said no on its card)
        from . import connected

        _record(turn, {"site": SITE_HOST[site], "via": "connected", "lookup_ms": ms, "credits": 0.0, "reason": "",
                       "outcome": found["done"]})
        turn.tinfo["outcome"] = "answered" if found["done"] == "played" else "cancelled"
        if found["done"] == "played":
            await _say(turn, host, connected.PLAYING_ON)
        return
    url, credits = found["url"], found["credits"]
    rec = {"site": SITE_HOST[site], "via": found["via"], "lookup_ms": ms, "credits": credits,
           "reason": found["reason"]}
    ran_autopilot = False
    if url:
        got_open = await open_found(turn, host, site, url)
        if got_open["ok"]:
            rec.update(outcome="played", app=got_open["app"], key=got_open["key"])
            await _say(turn, host, got_open["line"])
        else:
            rec.update(outcome=got_open["status"])  # refused or cancelled on a card: act() said so
    else:
        # the results page, through act() (it becomes the task's page: Autopilot in the user's own browser carries on
        # in that tab; "play the latest" next turn knows it)
        status = await open_results(turn, host, site, q)
        ok = status == "ok"
        rec.update(outcome="results" if ok else status)
        if ok and _settings_on("autopilot_enabled"):
            from .autopilot import turn as autopilot_turn

            rec.update(outcome="autopilot")
            ran_autopilot = True
            turn.play_results = name  # PR E1: Autopilot carries on in that tab, or stops there; never a second window
            _record(turn, rec)
            turn.tinfo["outcome"] = "answered"  # Autopilot's own outcome replaces it
            await autopilot_turn.run(turn, host)
        elif ok:
            await _say(turn, host, (BUSY if rec["reason"] in ("busy", "signed_out", "credits", "limit") else MISS)
                       .format(name=name))
    if not ran_autopilot:
        _record(turn, rec)
        turn.tinfo["outcome"] = "answered" if rec.get("outcome") in ("played", "results") else "error"
    if credits > 0 or ran_autopilot:
        await nudge(turn, host, site)


def _record(turn, rec: dict) -> None:
    """The turn's `play` entry: host, way, outcome, time and credits; never the words, an id or a link."""
    try:
        turn.tr.rec["play"] = dict(rec)
    except Exception:
        pass
