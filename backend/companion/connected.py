"""PR D2 (feature/connected-first): the user's connected account first, in a live companion turn.

"play X on youtube / spotify": the connected YouTube or Spotify account's search finds it (no credits; Pro's monthly
app actions), before D1's site API, paid search and results page. Spotify, with an active device, starts playback there
(app_play: reversible, undo pauses; a device that isn't this computer asks first, on a card naming it).
"open the email from Sam", "open my budget file on drive": Gmail's or Drive's search, then the one match opens, or a
picker card lists them (code-written; subjects and file names go to that card only: never to a model, the trace or the
task file).

Only the actions in READS (read-only searches) and CHANGES (Spotify play and pause) are ever called from a turn, through
act() (app_read: read_only; app_play: reversible). A slug Composio doesn't know any more just fails, and that step is
skipped. Pro and the service's connection are checked first, so no app action is spent on a service that can't answer.
The trace keeps the service, the outcome, a count and the time: never a query, subject, name, id or link."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from . import act as act_mod

# (service, op) -> Composio action slug. The only allowlist: nothing else is callable from a turn.
READS: dict[tuple[str, str], str] = {
    ("youtube", "search"): "YOUTUBE_SEARCH_YOU_TUBE",
    ("spotify", "search"): "SPOTIFY_SEARCH_FOR_ITEM",
    ("spotify", "devices"): "SPOTIFY_GET_AVAILABLE_DEVICES",
    ("gmail", "search"): "GMAIL_FETCH_EMAILS",
    ("googledrive", "search"): "GOOGLEDRIVE_FIND_FILE",
}
CHANGES: dict[tuple[str, str], str] = {
    ("spotify", "play"): "SPOTIFY_START_RESUME_PLAYBACK",
    ("spotify", "pause"): "SPOTIFY_PAUSE_PLAYBACK",
}
NAME = {"youtube": "YouTube", "spotify": "Spotify", "gmail": "Gmail", "googledrive": "Google Drive"}
# The hosts an open may reach, exactly (scope.HOST_ONLY): never the rest of google.com (accounts, myaccount, …), which
# would otherwise stay in the task's scope for its later turns, Autopilot's included.
OPEN_HOSTS = {"gmail": ("mail.google.com",), "googledrive": ("drive.google.com", "docs.google.com")}
MAX_PICK = 5
RUN = None  # tests: async (slug, arguments) -> {"ok", "data", "error"}

NOT_FOUND = {"gmail": "I couldn't find that email in Gmail.", "googledrive": "I couldn't find that file in Google Drive."}
PICK = {"gmail": "Which email?", "googledrive": "Which file?"}
OPENED = {"gmail": "Opened it in Gmail.", "googledrive": "Opened it from Google Drive."}
PLAYING_ON = "Playing it on Spotify."
DEVICE_CARD = "Play on {device}?"

_VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")
_TRACK = re.compile(r"^[A-Za-z0-9]{22}$")
_THREAD = re.compile(r"^[0-9a-fA-F]{6,32}$")
_DRIVE_LINK = re.compile(r"^https://(?:drive|docs)\.google\.com/[\w/.?=&%-]+$")


# -- is it there: Pro and connected, before any action ----------------------------------------------------------------
async def ready(service: str) -> bool:
    """Pro (where the cloud needs it) and the service connected. A status read only: never an app action."""
    try:
        from ..connected_apps import service as apps

        m = apps.mode()
        if m == "none" or (m == "cloud" and not apps._is_pro()):
            return False
        rows = await apps.statuses()
    except Exception:
        return False
    return any(r.get("slug") == service and r.get("connected") for r in rows or [])


def ready_cached(service: str) -> bool:
    """The router's check, with no network: the last known connections (connected_apps.connected_names)."""
    try:
        from ..connected_apps import catalog
        from ..connected_apps import service as apps

        m = apps.mode()
        if m == "none" or (m == "cloud" and not apps._is_pro()):
            return False
        return service in catalog.BY_SLUG and catalog.BY_SLUG[service][1] in apps.connected_names()
    except Exception:
        return False


async def call(slug: str, arguments: dict) -> dict:
    """One allowlisted action (act.py calls this; nothing else does). {"ok", "data"}; never raises."""
    if slug not in READS.values() and slug not in CHANGES.values():
        return {"ok": False, "data": None, "error": "not_allowed"}
    try:
        if RUN is not None:
            out = await RUN(slug, arguments)
        else:
            from ..connected_apps import service as apps

            out = await apps.run_action(slug, arguments)
    except Exception:
        return {"ok": False, "data": None, "error": "failed"}
    out = out if isinstance(out, dict) else {}
    ok = bool(out.get("ok", out.get("successful", False))) and not out.get("error")
    return {"ok": ok, "data": out.get("data"), "error": "" if ok else "failed"}


# -- reading results (each shape defensively: Composio's wrappers nest the provider's answer) ---------------------------
def _dicts(x: Any, depth: int = 0):
    if depth > 6:
        return
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from _dicts(v, depth + 1)
    elif isinstance(x, list):
        for v in x:
            yield from _dicts(v, depth + 1)


def parse(service: str, op: str, data: Any) -> list[dict]:
    out: list[dict] = []
    if service == "youtube":
        for d in _dicts(data):
            vid = d.get("videoId") or (d.get("id") if d.get("kind") == "youtube#video" else None)
            if isinstance(vid, str) and _VIDEO.match(vid) and vid not in [o["id"] for o in out]:
                out.append({"id": vid})
    elif service == "spotify" and op == "search":
        for d in _dicts(data):
            uri = str(d.get("uri") or "")
            tid = uri.split(":")[-1] if uri.startswith("spotify:track:") else (
                d.get("id") if d.get("type") == "track" else "")
            if isinstance(tid, str) and _TRACK.match(tid) and tid not in [o["id"] for o in out]:
                out.append({"id": tid})
    elif service == "spotify" and op == "devices":
        for d in _dicts(data):
            if "is_active" in d and d.get("id"):
                out.append({"id": str(d["id"]), "name": str(d.get("name") or "")[:60],
                            "type": str(d.get("type") or ""), "active": bool(d.get("is_active"))})
    elif service == "gmail":
        for d in _dicts(data):
            tid = d.get("threadId") or d.get("thread_id")
            if isinstance(tid, str) and _THREAD.match(tid) and tid not in [o["thread"] for o in out]:
                label = str(d.get("subject") or "") or "(no subject)"
                out.append({"thread": tid, "label": label[:80]})
    elif service == "googledrive":
        for d in _dicts(data):
            link = str(d.get("webViewLink") or "")
            if _DRIVE_LINK.match(link) and link not in [o["link"] for o in out]:
                out.append({"link": link, "label": str(d.get("name") or d.get("title") or "a file")[:80]})
    return out


def arguments(service: str, op: str, q: str = "", **kw) -> dict:
    """The action's arguments, built by code from the user's words (no model). Composio's parameter names, as its
    toolkits document them; a renamed one makes the call fail, and that step is skipped."""
    if (service, op) == ("youtube", "search"):
        return {"q": q, "part": "snippet", "type": "video", "maxResults": 3}
    if (service, op) == ("spotify", "search"):
        return {"q": q, "type": ["track"], "limit": 1}
    if (service, op) == ("spotify", "devices"):
        return {}
    if (service, op) == ("gmail", "search"):
        return {"query": q, "max_results": MAX_PICK, "include_payload": False}
    if (service, op) == ("googledrive", "search"):
        return {"q": q, "pageSize": MAX_PICK}
    if (service, op) == ("spotify", "play"):
        return {"device_id": kw.get("device", ""), "uris": [f"spotify:track:{kw.get('track', '')}"]}
    if (service, op) == ("spotify", "pause"):
        return {"device_id": kw.get("device", "")}
    return {}


async def read(turn, host, service: str, op: str, q: str = "", profile: str = "play") -> list[dict] | None:
    """One read through act() (app_read, read_only). None: not run (refused) or failed; else the items found."""
    res = await act_mod.act(turn, host, act_mod.Action("app_read", {"service": service, "op": op,
                                                                       "arguments": arguments(service, op, q)}),
                            profile=profile)
    if not res.ok:
        return None
    return list(res.detail.get("items") or [])


def _not_connected(turn, service: str) -> None:
    s = turn.tr.step("app_read", {}, "not_connected")
    s["service"] = service


# -- play ----------------------------------------------------------------------------------------------------------------
async def play(turn, host, site: str, q: str, *, ready_fn=None, dry: bool = False) -> dict | None:
    """The connected account's turn at "play X on <site>". None: not connected, or nothing found (D1 carries on).
    {"url", "via": "connected"}: open it as D1 opens a found link. {"done": outcome}: Spotify played (or the user said
    no on the device card)."""
    if not await (ready_fn or ready)(site):
        _not_connected(turn, site)
        return None
    items = await read(turn, host, site, "search", q)
    if not items:
        return None
    if site == "youtube":
        return {"url": f"https://www.youtube.com/watch?v={items[0]['id']}", "via": "connected"}
    track = items[0]["id"]
    url = f"https://open.spotify.com/track/{track}"
    if dry:  # E9: a dry run acts on nothing: what was found, never played on a device
        return {"url": url, "via": "connected"}
    devices = await read(turn, host, "spotify", "devices") or []
    device = next((d for d in devices if d.get("active")), None)
    if device is None:
        return {"url": url, "via": "connected"}  # nothing playing anywhere: open it (the app or the page), as D1
    from . import commits

    # 23 Dec (commits.ONLY): Spotify plays where it is already playing, as its own app does; no "Play on your phone?"
    if not commits.ONLY and device.get("type", "").lower() != "computer":
        answer = await _card(turn, DEVICE_CARD.format(device=device.get("name") or "your other device"))
        if answer != "confirm":
            return {"done": "cancelled"}
    res = await act_mod.act(turn, host, act_mod.Action("app_play", {"service": "spotify", "device": device["id"],
                                                                     "track": track}), profile="play")
    if res.ok:
        return {"done": "played"}
    return {"url": url, "via": "connected"}  # Premium needed, or the device went away: open it instead


async def _card(turn, summary: str) -> str:
    cid, fut = act_mod.CONFIRMS.open(act_mod.ANSWERS)
    try:
        turn.emit({"type": "confirm", "id": cid, "timeout_s": act_mod.CONFIRM_TIMEOUT_S, "summary": summary})
        answer = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
    turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    return answer


# -- open an email or a file ---------------------------------------------------------------------------------------------
def open_url(service: str, item: dict) -> str:
    if service == "gmail":
        # u/0 is the first signed-in Google account: with several, it may be another one (a known limit; never an
        # address in the link)
        return f"https://mail.google.com/mail/u/0/#all/{item['thread']}" if _THREAD.match(item.get("thread", "")) else ""
    if service == "googledrive":
        return item["link"] if _DRIVE_LINK.match(item.get("link", "")) else ""
    return ""


async def open_run(turn, host, *, ready_fn=None, say=None) -> bool:
    """"open the email from Sam" / "open my budget file on drive". False: not connected (the caller runs Files, as
    before). True: handled (opened, picked, cancelled or nothing found, said by code)."""
    from .autopilot.loop import seed_gate_scope
    from .terminal import words

    req = getattr(turn, "open_req", None)  # PR E1: from the intent call; the word rule only when it failed
    got = query_of(req) if req else words.connected_open(str(getattr(turn, "user_text", "") or ""))
    if got is None:
        return False
    service, q = got
    say = say or _say
    if not await (ready_fn or ready)(service):
        _not_connected(turn, service)
        return False
    turn.tr.set_path("connected")
    from .scope import HOST_ONLY

    seed_gate_scope(getattr(turn, "task", None), {HOST_ONLY + h for h in OPEN_HOSTS[service]})
    items = await read(turn, host, service, "search", q, profile="connected")
    if items is None or not items:
        turn.tinfo["outcome"] = "answered"
        await say(turn, host, NOT_FOUND[service])
        return True
    pick = items[0]
    if len(items) > 1:
        pick = await _picker(turn, service, items[:MAX_PICK])
        if pick is None:
            turn.tinfo["outcome"] = "cancelled"
            return True
    url = open_url(service, pick)
    if not url:
        turn.tinfo["outcome"] = "error"
        return True
    res = await act_mod.act(turn, host, act_mod.Action("open_url", {"url": url}), profile="connected")
    turn.tinfo["outcome"] = "answered" if res.ok else "error"
    if res.ok:
        await say(turn, host, OPENED[service])
    return True


def query_of(req: dict) -> tuple[str, str] | None:
    """The search, built by code from the intent call's {"service", "by", "text"} (quotes already removed)."""
    service, by, text = req.get("service"), req.get("by"), str(req.get("text") or "").strip()
    if not text or service not in OPEN_HOSTS:
        return None
    if service == "gmail":
        return service, (f"from:{text}" if by == "from" else f'subject:"{text}"')
    return service, f"name contains '{text}'"


async def _picker(turn, service: str, items: list[dict]) -> dict | None:
    """The picker card: the subjects or file names, shown to the user only (never traced, never kept)."""
    from .autopilot.turn import CHOICE_IDS

    ids = CHOICE_IDS[:len(items)]
    cid, fut = act_mod.CONFIRMS.open((*ids, "cancel", "dismiss"))
    try:
        turn.emit({"type": "confirm", "id": cid, "timeout_s": act_mod.CONFIRM_TIMEOUT_S, "kind": "choice",
                   "summary": PICK[service],
                   "choices": [{"answer": i, "label": it["label"]} for i, it in zip(ids, items)]})
        got = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
    turn.emit({"type": "confirm_end", "id": cid, "answer": got if got in ids else "cancel"})
    s = turn.tr.step("pick", {}, "picked" if got in ids else "cancelled")
    s["count"] = len(items)
    return items[ids.index(got)] if got in ids else None


async def _say(turn, host, line: str) -> None:
    from . import loop as agent_loop

    await agent_loop._say(turn, host, line, 30)


# -- act.py's side: the two kinds ----------------------------------------------------------------------------------------
async def run_read(turn, action, tier: str):
    """act.run for app_read: the allowlisted read, parsed. The trace: service, outcome, count, ms only."""
    service, op = str(action.args.get("service") or ""), str(action.args.get("op") or "")
    slug = READS.get((service, op))
    t0 = time.monotonic()
    out = await call(slug, dict(action.args.get("arguments") or {})) if slug else {"ok": False}
    items = parse(service, op, out.get("data")) if out.get("ok") else []
    outcome = "error" if not out.get("ok") else "found" if items else "none"
    s = turn.tr.step("app_read", {}, outcome, tier=tier)
    s.update(service=service, op=op, count=len(items), ms=round((time.monotonic() - t0) * 1000))
    return act_mod.Result("ok" if out.get("ok") else "failed", {"items": items})


async def run_play(turn, action, tier: str):
    """act.run for app_play: Spotify playback on the device found (reversible: "undo that" pauses it)."""
    device, track = str(action.args.get("device") or ""), str(action.args.get("track") or "")
    ok = bool(_TRACK.match(track)) and (await call(CHANGES[("spotify", "play")],
                                                    arguments("spotify", "play", device=device, track=track)))["ok"]
    s = turn.tr.step("app_play", {}, "ok" if ok else "failed", tier=tier)
    s["service"] = "spotify"
    if ok:
        act_mod._keep_undo(turn, "app_play", {"device": device}, "playing on Spotify", action)
    return act_mod.Result("ok" if ok else "failed")


async def undo_play(turn, action, tier: str):
    ok = (await call(CHANGES[("spotify", "pause")], arguments("spotify", "pause",
                                                             device=str(action.args.get("device") or ""))))["ok"]
    s = turn.tr.step("app_play", {}, "undone" if ok else "failed", tier=tier)
    s["undo"], s["service"] = True, "spotify"
    return act_mod.Result("ok" if ok else "failed")
