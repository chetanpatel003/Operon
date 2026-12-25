"""HTTP API for the companion overlay windows (and dictation)."""

from __future__ import annotations

import asyncio
import threading
import json
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..same_name import fold
from .. import settings as app_settings
from .. import apps
from ..clients import oculiz_conn
from . import anchor, brain, platform, session, speech, wake
from .recorder import shared as shared_recorder

router = APIRouter(prefix="/api/companion")


class Where(BaseModel):
    monitor: dict | None = None
    cursor: list[float] | None = None


class PrepareBody(Where):
    shot: bool = False


class TurnBody(Where):
    text: str | None = None
    voice: bool = False
    continue_guide: bool = False
    clicked: dict | None = None
    look: bool = False  # the user said Oculiz may look at the screen for this question
    scrolled: bool = False  # guiding: the page moved under the target, look again
    mode: str = "companion"  # "companion" (points and guides) or "present" (Present mode)
    skill: str = ""  # run a taught skill (its id)
    auto: bool = False  # ...clicking through on its own ("Do it for me")
    do_it: bool = False  # "Do it for me" on a guided step: the backend asks the overlay to click (an "input" event)
    away: bool = False  # guiding: the user has been in another app or window for 3 s (phase 6 d)
    suggested: bool = False  # a follow-up pill the model wrote, clicked (never widens a task's scope)


class ModelBody(BaseModel):
    mode: str = "companion"
    choice: str = "auto"  # "auto" (Oculiz AI), "best", or a connected AI's id


class StopBody(BaseModel):
    end_guide: bool = False


def _sse(ev: dict) -> str:
    return "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"


def _in(body: Where, clicked: dict | None = None):
    """The overlay's monitor, cursor and click in logical points (W1: on
    Windows the overlay speaks physical pixels)."""
    return platform.get().from_overlay(body.monitor, body.cursor, clicked)


def _out(ev: dict) -> dict:
    """An event in the overlay's own coordinates (W1); in v1, with no model names (F74)."""
    from .. import edition

    ev = edition.card_event(ev)
    try:
        return platform.get().to_overlay(ev)
    except Exception:
        return ev


@router.post("/listen/start")
async def listen_start(body: Where) -> dict:
    """Key down: stop talking (barge-in), remember the user's window, open the
    mic, and open the connection to Oculiz AI now (F59) so the turn finds it ready."""
    session.STATE.stop()
    oculiz_conn.warm()
    monitor, cursor, _ = _in(body)
    await asyncio.to_thread(session.prepare, monitor, cursor)
    rec = shared_recorder()
    ok = await asyncio.to_thread(rec.start)
    return {"ok": ok, "error": rec.error}


@router.get("/level")
def level() -> dict:
    rec = shared_recorder()
    return {"level": rec.level(), "active": rec.active, "speech": rec.speaking()}


@router.post("/listen/cancel")
async def listen_cancel() -> dict:
    await asyncio.to_thread(shared_recorder().cancel)
    return {"ok": True}


@router.post("/prepare")
async def prepare(body: PrepareBody) -> dict:
    """Typed mode: remember the user's window *before* the type box takes
    focus. The screen itself is only captured later, and only if the
    question turns out to be about it."""
    oculiz_conn.warm()  # F59
    monitor, cursor, _ = _in(body)
    prep = await asyncio.to_thread(session.prepare, monitor, cursor, False)
    return {"ok": True, "window": (prep.window or {}).get("process", "")}


@router.post("/turn")
async def turn(body: TurnBody):
    monitor, cursor, clicked = _in(body, body.clicked)

    async def gen():
        # One request: session.handle hears it, runs the router's shortcuts,
        # then the router picks the lead profile and the loop runs it.
        async for ev in session.handle(session.TurnInput(
            text=body.text, voice=body.voice, monitor=monitor, cursor=cursor,
            continue_guide=body.continue_guide, look=body.look,
            mode="present" if body.mode == "present" else "companion",
            clicked=clicked or ({"scrolled": True} if body.scrolled else {"away": True} if body.away else None),
            skill=body.skill, auto=body.auto, do_it=body.do_it, suggested=body.suggested,
        )):
            yield _sse(_out(ev))

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/permissions")
def permissions() -> dict:
    """What the companion needs from the OS. On a Mac: Accessibility (keys,
    clicks, reading buttons) and Screen Recording (seeing the screen)."""
    import sys

    P = platform.get()
    if P.name != "mac":
        return {"platform": sys.platform, "needed": False}
    from .engine import doctor

    h = P.health()
    return {"platform": "darwin", "needed": True, **h, "all_set": doctor.all_set(doctor.permission_rows(h))}


class PermissionPane(BaseModel):
    pane: str


@router.post("/permissions/open")
def open_permission(body: PermissionPane) -> dict:
    P = platform.get()
    opener = getattr(P, "open_settings", None)
    return {"ok": bool(opener(body.pane))} if opener is not None else {"ok": False}


@router.post("/permissions/microphone")
def ask_microphone() -> dict:
    """Show macOS's microphone dialog now (set-up), instead of at the first talk key."""
    from . import macos

    P = platform.get()
    if P.name != "mac":
        return {"ok": False}
    return {"ok": macos.request_microphone(), "microphone": macos.microphone_status()}


@router.get("/cursor-monitor")
def cursor_monitor() -> dict:
    """Which display the mouse is on (a skill run from the app starts there)."""
    try:
        P = platform.get()
        x, y = P.cursor()
        ms = P.displays()
    except Exception:
        return {"monitor": 0}
    for m in ms:
        if m.contains(x, y):
            return {"monitor": m.index}
    return {"monitor": next((m.index for m in ms if m.primary), 0)}


@router.get("/profiles")
def profile_policies() -> dict:
    """What each profile sends, and to whom (Settings → Companion; phase 7). Read only."""
    from . import folders, profiles

    labels = {"guide": "Guide", "look": "Look", "query": "Questions", "files": "Files"}
    return {"profiles": [{"name": p.name, "label": labels.get(p.name, p.name), "screen": p.looks_at_screen,
                          "sends": list(p.data.sends), "to": p.data.to}
                         for p in (profiles.GUIDE, profiles.LOOK, profiles.QUERY, profiles.FILES)],
            "files_folders": [folders.tilde(f) for f in folders.saved()]}


@router.get("/models")
async def models(mode: str = "companion") -> dict:
    """The model picker: Oculiz AI (fast default), Best connected AI, and each
    connected AI, with which one is chosen and which one would answer now."""
    mode = "present" if mode == "present" else "companion"
    choice = session.STATE.choice.get(mode, "auto")
    try:
        tool, model = await brain.resolve(choice)
    except brain.NoModel:
        tool, model = "", ""
    label = brain.label(tool, model) if tool else "No AI connected"
    if tool == "oculiz_ai":
        label = "Oculiz AI"
    return {"choices": await brain.choices(), "choice": choice, "tool": tool, "model": model, "label": label}


@router.post("/model")
async def set_model(body: ModelBody) -> dict:
    mode = "present" if body.mode == "present" else "companion"
    session.STATE.choice[mode] = body.choice or "auto"
    if mode == "companion":
        brain.set_choice(body.choice or "auto")  # saved: the engine, Settings and the orb share it
    return await models(mode)


@router.get("/focus")
def focus() -> dict:
    """The window the user is in right now. The overlay compares it with the
    window an answer was about, and hides its marks while they're elsewhere."""
    import os
    import sys

    w = platform.get().windows().front
    proc = fold(w.get("process"))
    own = apps.canonical(proc or w.get("app") or "") in apps.OWN or proc == fold(os.path.basename(sys.executable))
    return {"hwnd": w.get("hwnd") or 0, "title": w.get("title") or "", "process": w.get("process") or "", "own": own}


class AnchorBody(BaseModel):
    screen: list[float]
    name: str = ""
    kind: str = ""
    unique: bool = False
    hwnd: int = 0
    window: list[float] | None = None


@router.post("/anchor")
def anchor_check(body: AnchorBody) -> dict:
    """Whether a walkthrough's ring is still on its target, and where the target went (anchor.py)."""
    try:
        return anchor.check(body.model_dump())
    except Exception:  # noqa: BLE001 - can't tell: the overlay leaves the ring alone
        return {"state": "unknown"}


class InputResultBody(BaseModel):
    id: str
    status: str = ""  # an input's report: "ok" or "failed"; anything else counts as unknown
    error: str = ""
    answer: str = ""  # a card's answer: "confirm" or "cancel" (phase 4); did_it, skip, stop, dismiss (phase 5)


class CardChoice(BaseModel):
    answer: str
    label: str = ""


class ConfirmVoiceBody(BaseModel):
    id: str
    # a choice card's choices as the overlay shows them (answer id, label): only to match what was said; the answer
    # still has to be one the card takes (act.Confirms.answer checks it)
    choices: list[CardChoice] = []


@router.post("/input_result")
def input_result(body: InputResultBody) -> dict:
    """The overlay's report for an "input" event (a "Do it for me" click).
    Unauthenticated like the rest of the local API; phase 2's token check
    (T1) covers it. A report nothing is waiting for is ignored."""
    from . import act

    if body.answer:
        # Phase 4: the user's answer to a confirm card. Only a pending card's id counts.
        return {"ok": act.CONFIRMS.answer(body.id, body.answer)}
    took = act.INPUTS.report(body.id, body.status, {"error": body.error[:200]} if body.error else None)
    return {"ok": took}


@router.get("/grants")
def grants_list() -> dict:
    """Settings → Permissions (phase 7.2 h): the user's "Always allow" grants. Read only."""
    from . import folders, grants
    from .platform import recipes

    out = []
    for g in grants.all_grants():
        if g.kind == grants.FILES:
            what = f"Move, rename, copy, make folders and send to Oculiz's trash in {folders.tilde(g.folder)}"
        else:
            name = g.kind.split(":", 1)[1]
            what = f"Change {recipes.RECIPES[name].label}" if name in recipes.RECIPES else f"Change {name}"
        out.append({**g.to_dict(), "what": what})
    return {"grants": out, "files_max": grants.GRANT_FILES_MAX}


class GrantRemoveBody(BaseModel):
    kind: str
    folder: str = ""


@router.post("/grants/remove")
def grants_remove(body: GrantRemoveBody) -> dict:
    from . import grants

    return {"ok": grants.remove(body.kind, body.folder)}


def _settings_window(request: Request) -> None:
    from .. import security

    security.settings_only(request)


@router.get("/files/packs", dependencies=[Depends(_settings_window)])
def files_packs() -> dict:
    """Step i: Settings → What Oculiz can do. Read only."""
    from .terminal import switches

    return {"packs": switches.listing()}


class PackBody(BaseModel):
    id: str
    on: bool


@router.post("/files/packs", dependencies=[Depends(_settings_window)])
def files_packs_set(body: PackBody) -> dict:
    """A click on a pack's switch in Settings (the only way a switch changes)."""
    from .terminal import switches

    return {"ok": switches.set_pack(body.id, body.on), "packs": switches.listing()}


class AutopilotSwitchBody(BaseModel):
    id: Literal["autopilot", "profile"]
    on: bool


class DebugTraceBody(BaseModel):
    on: bool


DEBUG_TRACE_LINE = ("Keep a full debug log on this computer: your words, the AI's prompts and replies, screenshots "
                    "sent to it, each step and card. Kept 7 days, never uploaded. Passwords and keys are left out.")


@router.get("/debug-trace/settings", dependencies=[Depends(_settings_window)])
def debug_trace_settings() -> dict:
    """PR I: the debug trace's Settings row. Read only."""
    from . import debug_trace

    return {"on": debug_trace.enabled(), "title": "Debug log", "line": DEBUG_TRACE_LINE}


@router.post("/debug-trace/settings", dependencies=[Depends(_settings_window)])
def debug_trace_settings_set(body: DebugTraceBody) -> dict:
    """PR I: a click on the row: the only way it changes (no words, model output, page or file can)."""
    from . import debug_trace

    return {"on": debug_trace.set_enabled(body.on), "title": "Debug log", "line": DEBUG_TRACE_LINE}


# -- The engine (companion/engine/): Settings rows (a click only), the doctor, and Esc / Stop for a running task --------

class EngineSettingBody(BaseModel):
    id: str  # "mode" | "consent_background" | "consent_drive" | "legacy" | "mcp" | "live" | "live_talk"
    #          Freefall parity: "private" | "tolerance" | "own_keys"
    #          Jarvis, the two switches: "control" (mouse and keyboard: Drive, with its consent) | "teach" (Guide)
    on: bool = False
    value: str = ""  # for "mode": dry_run | background | drive | guide; "private": the app's id ("" = off);
    #                  "tolerance": normal | assistive
    name: str = ""  # for "private": the app's name as the user saw it


def _engine_listing() -> dict:
    from .engine import config as engine_config, disclosure, live as engine_live, mcp as engine_mcp
    from .engine import modes as engine_modes

    from .. import edition, settings as app_settings
    from .autopilot.desktop import signals as sig
    from .engine import private as engine_private

    return {**engine_modes.listing(), "legacy": engine_config.legacy_on(), "mcp": engine_mcp.enabled(),
            "live": engine_config.live_on(), "live_talk": engine_live.enabled(),
            "disclosure_seen": engine_config.disclosure_seen(), "disclosure": disclosure.as_dict(),
            # Freefall parity
            "private": engine_private.shared(), "own_keys": edition.own_keys(),
            "own_keys_built_in": bool(edition.OWN_AI_KEYS),
            "tolerance": "assistive" if app_settings.load().get(sig.TOLERANCE_KEY) == "assistive" else "normal"}


@router.get("/engine/settings", dependencies=[Depends(_settings_window)])
def engine_settings() -> dict:
    """Settings → Engine. Read only."""
    return _engine_listing()


@router.get("/engine/apps", dependencies=[Depends(_settings_window)])
def engine_apps() -> dict:
    """Freefall parity, Private mode's picker: the apps with a window open now (never Oculiz's own), by name and
    identity. Read only; nothing is shared until the user picks one on the Settings row."""
    from . import platform
    from .engine import entry as engine_entry, private as engine_private

    seen: dict = {}
    try:
        w = platform.get().windows()
        wins = [w.front] + list(w.stack or [])
    except Exception:
        wins = []
    for win in wins:
        if not win or engine_entry.own_window(win):
            continue
        ident = engine_private.identity(win)
        name = str(win.get("app") or win.get("process") or ident).strip()
        if ident and ident not in seen:
            seen[ident] = name.removesuffix(".exe")[:60]
    return {"apps": [{"id": k, "name": v} for k, v in sorted(seen.items(), key=lambda kv: kv[1].lower())][:40]}


@router.post("/engine/settings", dependencies=[Depends(_settings_window)])
def engine_settings_set(body: EngineSettingBody) -> dict:
    """A click on one of the engine's rows: the only way any of them changes (the generic save drops them all)."""
    from .engine import config as engine_config, modes as engine_modes

    ok = True
    try:
        if body.id == "mode":
            engine_modes.set_mode(body.value)
        elif body.id == "control":  # Jarvis: one switch. On: the user's yes to Drive and Drive itself; off: plan only
            if body.on:
                ok = engine_modes.set_consent(engine_modes.Mode.DRIVE, True)
                engine_modes.set_mode("drive")
            else:
                engine_modes.set_mode("dry_run")
        elif body.id == "teach":  # Jarvis: show the steps on the screen instead of doing them
            if body.on:
                engine_modes.set_mode("guide")
            else:
                drive_ok = bool(engine_modes.listing().get("consent", {}).get("drive"))
                engine_modes.set_mode("drive" if drive_ok else "dry_run")
        elif body.id == "consent_background":
            ok = engine_modes.set_consent(engine_modes.Mode.BACKGROUND, body.on)
        elif body.id == "consent_drive":
            ok = engine_modes.set_consent(engine_modes.Mode.DRIVE, body.on)
        elif body.id == "legacy":
            ok = engine_config.set_legacy(body.on) is body.on
        elif body.id == "live_talk":  # E8: live talk (the disclosure must be read again: it names the audio)
            from .engine import live as engine_live

            ok = engine_live.set_enabled(body.on)
        elif body.id == "live":  # E6: live mode (acting modes only)
            ok = engine_config.set_live(body.on)
        elif body.id == "mcp":  # E5: other apps on this computer may use the engine (local, stdio)
            from .engine import mcp as engine_mcp

            ok = engine_mcp.set_enabled(body.on)
        elif body.id == "private":  # Freefall parity: only the one app the user picked is read and pictured
            from .engine import private as engine_private

            got = engine_private.set_shared(body.value, body.name)
            ok = (got is None) if not body.value.strip() else got is not None
        elif body.id == "tolerance":  # Freefall parity: an assistive pointer's drift isn't taking over
            from .. import settings as app_settings
            from .autopilot.desktop import signals as sig

            if body.value not in sig.TOLERANCES:
                raise ValueError(body.value)
            app_settings.save_raw({sig.TOLERANCE_KEY: body.value})
        elif body.id == "own_keys":  # Freefall parity: the user's own provider keys (the disclosure is read again)
            from .. import edition

            ok = edition.set_own_keys(body.on)
        else:
            ok = False
    except ValueError:
        ok = False
    return {"ok": ok, **_engine_listing()}


@router.post("/engine/disclosure", dependencies=[Depends(_settings_window)])
def engine_disclosure_seen() -> dict:
    """"I've read this" under What leaves your computer: until then the engine sends nothing."""
    from .engine import config as engine_config

    return {"ok": engine_config.set_disclosure_seen(), **_engine_listing()}


@router.get("/engine/doctor", dependencies=[Depends(_settings_window)])
def engine_doctor() -> dict:
    """Settings → Engine → Check: permissions, drivers, Oculiz AI, the engine's state. Read only, no model call."""
    from .engine import doctor

    r = doctor.run()
    return {**r, "text": doctor.text(r)}


@router.post("/engine/escape")
def engine_escape() -> dict:
    """One Esc press from the overlay or the shell; the second within a second stops the running task."""
    from .engine import entry as engine_entry, live as engine_live

    talk = engine_live.escape()  # E8: Esc twice ends a live talk too
    return {"stopped": engine_entry.escape() or talk}


class LiveMuteBody(BaseModel):
    on: bool


@router.post("/engine/talk/start")
async def engine_talk_start() -> dict:
    """E8: start a live talk (the overlay's or Settings' button). Off unless its Settings row is on and the disclosure
    (version 2, which names the audio) was read."""
    from .engine import live as engine_live

    return await engine_live.start()


@router.post("/engine/talk/stop")
def engine_talk_stop() -> dict:
    from .engine import live as engine_live

    return {"stopped": engine_live.stop("stop")}


@router.post("/engine/talk/mute")
def engine_talk_mute(body: LiveMuteBody) -> dict:
    """Mute: no audio is played; captions still show."""
    from .engine import live as engine_live

    return {"muted": engine_live.set_muted(body.on)}


@router.get("/autopilot/settings", dependencies=[Depends(_settings_window)])
def autopilot_settings() -> dict:
    """UIX-A: the two Settings rows of the UI executor (both off by default). Read only."""
    from .autopilot import switches

    return switches.listing()


@router.post("/autopilot/settings", dependencies=[Depends(_settings_window)])
def autopilot_settings_set(body: AutopilotSwitchBody) -> dict:
    """A click on one of the two switches in Settings: the only way either changes (the generic save drops both)."""
    from .autopilot import switches

    if body.id == "autopilot":
        ok = switches.set_autopilot(body.on) is body.on
    else:
        ok = switches.set_profile(body.on)
    return {"ok": ok, **switches.listing()}


@router.get("/files/did", dependencies=[Depends(_settings_window)])
def files_did() -> dict:
    """Step i: What Oculiz did (local only). Read only."""
    from .terminal import did

    return did.listing()


class DidUndoBody(BaseModel):
    id: str


@router.post("/files/did/undo", dependencies=[Depends(_settings_window)])
def files_did_undo(body: DidUndoBody) -> dict:
    from .terminal import did

    return did.undo(body.id)


@router.get("/files/trash")
def files_trash() -> dict:
    """F81: Settings → Oculiz's trash: its size, and the part more than 30 days old. Read only."""
    from .terminal import trash

    return trash.summary()


class TrashEmptyBody(BaseModel):
    confirm: bool = False


@router.post("/files/trash/empty", dependencies=[Depends(_settings_window)])
def files_trash_empty(body: TrashEmptyBody) -> dict:
    """F81: Settings' Empty, after its own "This can't be undone" step (confirm=true). Irreversible."""
    from .terminal import trash

    if not body.confirm:
        return {"ok": False, "error": "confirm"}
    out = trash.empty()
    return {"ok": True, **out}


@router.post("/undo")
async def undo_last() -> dict:
    """The "Done: … · Undo" toast (phase 7.2 h): the same as saying "undo that"."""
    events = [ev async for ev in session.handle(session.TurnInput(text="undo that", voice=False, monitor=None,
                                                                    cursor=None, mode="companion"))]
    said = [str(e.get("text") or "") for e in events if e.get("type") in ("say", "line") and e.get("text")]
    return {"ok": True, "message": said[-1] if said else ""}


@router.post("/confirm/listen")
async def confirm_listen(body: ConfirmVoiceBody) -> dict:
    """The talk key while a confirm card is up: open the mic for a yes or no.
    Unlike /listen/start it never stops the turn (that turn is waiting for
    this answer)."""
    from . import act

    if not act.CONFIRMS.pending(body.id):
        return {"ok": False, "error": "stale"}
    ev = _HANDS_FREE.get(body.id)
    if ev is not None:  # the talk key takes over from a hands-free listen
        ev.set()
        for _ in range(40):
            if body.id not in _HANDS_FREE:
                break
            await asyncio.sleep(0.05)
    rec = shared_recorder()
    ok = await asyncio.to_thread(rec.start)
    return {"ok": ok, "error": rec.error}


# A card waiting for a spoken answer with no key held ("confirm", "go ahead", "cancel"). The talk key still works and
# takes over: it ends this listen first.
_HANDS_FREE: dict[str, "threading.Event"] = {}
HANDS_FREE_MAX_S = 8.0       # no speech in this long: stop listening, the card stays
HANDS_FREE_QUIET_S = 0.9     # this long quiet after speech: the answer is whole


def _hands_free_audio(cid: str, stop: "threading.Event"):
    """Listen on the shared recorder until the user has spoken and gone quiet, the card is answered or taken over,
    or HANDS_FREE_MAX_S passes. Blocking; run in a thread."""
    import time as _t

    from . import act

    rec = shared_recorder()
    if rec.active or not rec.start():
        return None
    t0, spoke, quiet_since = _t.monotonic(), False, None
    try:
        while not stop.is_set() and act.CONFIRMS.pending(cid) and _t.monotonic() - t0 < HANDS_FREE_MAX_S:
            _t.sleep(0.05)
            if rec.speaking():
                spoke, quiet_since = True, None
            elif spoke:
                quiet_since = quiet_since or _t.monotonic()
                if _t.monotonic() - quiet_since >= HANDS_FREE_QUIET_S:
                    break
    finally:
        # Live, 20 Dec (Windows): an error here once left the mic open, so every later card heard nothing at once and
        # "Hey Oculiz" stayed paused (it waits while the shared recorder is in use). The mic is always closed.
        audio = rec.stop()
    return audio if spoke and not stop.is_set() and act.CONFIRMS.pending(cid) else None


@router.post("/confirm/hands_free")
async def confirm_hands_free(body: ConfirmVoiceBody) -> dict:
    """A plain confirm card is up: listen for "confirm", "confirmed", "go ahead", "yes" (or "cancel", "no") without a
    key. Unclear or silence leaves the card as it is (never a yes, never a cancel). Off with the `confirm_by_voice`
    setting (settings.json, default on). A choice card (the overlay sends its choices only for a spoken request, or in
    a conversation) listens for the choice's name: "Dr. Doom" picks "Doctor Doom" (the user, 20 Dec). The other cards
    keep their own ways."""
    from . import act, intent

    if app_settings.load().get("confirm_by_voice", True) is False:
        return {"answer": "off"}
    if not act.CONFIRMS.pending(body.id):
        return {"answer": "stale"}
    choice = bool(body.choices) and act.CONFIRMS.picks_by_voice(body.id)
    question = act.CONFIRMS.kind(body.id) == "question"
    if act.CONFIRMS.kind(body.id) != "confirm" and not choice and not question:
        return {"answer": "skipped"}
    if shared_recorder().active:
        return {"answer": "busy"}  # another listen has the mic (the talk key): the overlay tries again in a moment
    stop = threading.Event()
    _HANDS_FREE[body.id] = stop
    try:
        audio = await asyncio.to_thread(_hands_free_audio, body.id, stop)
    finally:
        _HANDS_FREE.pop(body.id, None)
    if not act.CONFIRMS.pending(body.id):
        return {"answer": "stale"}
    if audio is None:
        _log_hands_free(body.id, "", "no_speech")  # nothing heard in this listen; the overlay listens again
        return {"answer": "none"}
    text = await asyncio.to_thread(session.transcribe, audio, _card_terms(body)) or ""
    if question:  # 22 Dec: the user's own words are the answer ("open the latest one"); "stop" ends the task
        said = intent.question_answer(text)
        _log_hands_free(body.id, text, "stop" if said == "stop" else ("reply" if said else "no_speech"))
        return {"answer": _answer_question(body.id, said) or "none"}
    if choice:
        picked = intent.pick_choice(text, [(c.answer, c.label) for c in body.choices], keyless=True)
        _log_hands_free(body.id, text, picked)
        return {"answer": _answer_choice(body.id, picked) or "none"}
    heard = intent.hands_free_yes_no(text)
    _log_hands_free(body.id, text, heard)
    if heard == "unclear":
        return {"answer": "none"}
    return {"answer": act.CONFIRMS.voice(body.id, heard)}


def _card_terms(body: "ConfirmVoiceBody") -> list:
    """The words a card's spoken answer is likely to be, for the speech-to-text: its choices' names, or confirm, cancel,
    yes, no (live, 22 Dec: short answers were heard as "Start" and "Stay")."""
    from . import intent

    from . import act

    if act.CONFIRMS.kind(body.id) == "question":
        return []
    return [c.label for c in (body.choices or []) if c.label][:8] + list(intent.CARD_TERMS)


def _log_hands_free(cid: str, text: str, answer: str) -> None:
    try:  # the local debug log (off by default): what a keyless listen heard, and what it made of it
        from . import debug_trace

        debug_trace.hands_free(cid, text, answer)
    except Exception:
        pass


def _answer_question(cid: str, said: str) -> str:
    """A question card answered by voice: "cancel" for a stop, "reply" for words, "" for nothing heard."""
    from . import act

    if not said:
        return ""
    if said == "stop":
        return "cancel" if act.CONFIRMS.answer(cid, "cancel") else ""
    return "reply" if act.CONFIRMS.answer(cid, "reply:" + said) else ""


def _answer_choice(cid: str, picked: str) -> str:
    """A choice card answered by voice: the picked answer id, or the card's own cancel. "" when nothing was picked or the
    card doesn't take that answer."""
    from . import act

    if picked == "unclear":
        return ""
    if picked == "cancel":
        picked = next((a for a in ("cancel", "dismiss") if act.CONFIRMS.takes(cid, a)), "")
        if not picked:
            return ""
        return "cancel" if act.CONFIRMS.answer(cid, picked) else ""
    return picked if act.CONFIRMS.answer(cid, picked) else ""


@router.post("/confirm/voice")
async def confirm_voice(body: ConfirmVoiceBody) -> dict:
    """Key up: what was said, as the card's answer. "again" once when it
    wasn't a clear yes or no; unclear never confirms."""
    from . import act, intent

    audio = await asyncio.to_thread(shared_recorder().stop)
    if not act.CONFIRMS.pending(body.id):
        return {"answer": "stale"}
    if act.CONFIRMS.kind(body.id) in ("picker", "choice") and not (body.choices and act.CONFIRMS.picks_by_voice(body.id)):
        return {"answer": "click_only"}  # phase 8: the file picker and a choice that acts by itself take a click only
    # the recording is a numpy array: `if audio` raised for any real one, so every talk-key answer to a card failed
    text = await asyncio.to_thread(session.transcribe, audio, _card_terms(body)) if audio is not None and len(audio) \
        else ""
    if act.CONFIRMS.kind(body.id) in ("picker", "choice"):
        # the user, 20 Dec: "Doctor Doom or Avengers: Doomsday?" -> saying "Dr. Doom" picks it
        done = _answer_choice(body.id, intent.pick_choice(text or "", [(c.answer, c.label) for c in body.choices]))
        return {"answer": done or "again"}
    if act.CONFIRMS.kind(body.id) == "question":
        return {"answer": _answer_question(body.id, intent.question_answer(text or "")) or "again"}
    if act.CONFIRMS.kind(body.id) == "stuck":
        return {"answer": act.CONFIRMS.voice_stuck(body.id, intent.stuck_answer(text or ""))}
    if act.CONFIRMS.kind(body.id) == "offer":
        return {"answer": act.CONFIRMS.voice_offer(body.id, intent.yes_no(text or ""))}
    if act.CONFIRMS.kind(body.id) == "away":
        return {"answer": act.CONFIRMS.voice_away(body.id, intent.away_answer(text or ""))}
    if act.CONFIRMS.kind(body.id) == "folder":
        return {"answer": act.CONFIRMS.voice_folder(body.id, intent.folder_answer(text or ""))}
    return {"answer": act.CONFIRMS.voice(body.id, intent.yes_no(text or ""))}


@router.post("/stop")
def stop(body: StopBody) -> dict:
    session.STATE.stop()
    from .engine import entry as engine_entry

    engine_entry.stop("stop")  # the engine's task too (Esc in the overlay, the bar's Stop)
    from .engine import live as engine_live

    engine_live.stop("stop")  # E8: and a live talk
    if body.end_guide:
        session.STATE.end_guide("cancelled", "stopped")  # Esc / Stop: the walkthrough and its task
    return {"ok": True}


@router.get("/mics")
def mics() -> dict:
    """Microphones for Settings (Bluetooth ones flagged), and the current choice."""
    from ..voice import devices

    try:
        items = devices.inputs()
    except Exception:
        items = []
    talk, _ = devices.pick_input("talk")
    wake_dev, why = devices.pick_input("wake")
    name = lambda i: next((m.get("label") or m["name"] for m in items if m["index"] == i), "")
    return {"items": [{"name": m["name"], "label": m.get("label") or m["name"], "bluetooth": m["bluetooth"],
                       "default": m["default"]} for m in items],
            "selected": app_settings.load().get("mic_device") or "auto",
            "talk_uses": name(talk) or "Windows default microphone",
            "wake_uses": name(wake_dev) if wake_dev is not None else "",
            "reason": why}


@router.get("/languages")
def languages() -> dict:
    """The languages Settings offers for listening, and the saved one exactly as it is."""
    from . import hearing

    saved = str(app_settings.load().get("companion_language") or "en")
    return {"items": hearing.choices(saved), "selected": saved}


def _signed_in() -> bool:
    from .. import oculiz_account

    return oculiz_account.signed_in()


@router.get("/config")
async def config_info() -> dict:
    try:
        tool, model = await brain.pick()
        ai = {"tool": tool, "model": model}
    except brain.NoModel:
        ai = None
    s = app_settings.load()
    orb_pos = s.get("orb_position") or None
    try:
        if orb_pos and int(orb_pos.get("display", 0)) >= len(platform.get().displays()):
            orb_pos = None  # that display was unplugged: back to the default spot
    except Exception:
        orb_pos = None
    return {
        "ai": ai,
        "voice": speech.describe(),
        # Nothing of the companion appears until setup is finished.
        "enabled": bool(s.get("companion_enabled", True)) and bool(app_settings.load_all().get("onboarding_done"))
        and _signed_in(),
        "enabled_setting": bool(s.get("companion_enabled", True)),
        "set_up": bool(app_settings.load_all().get("onboarding_done")),
        "guiding": session.STATE.guide is not None,
        # Talking back and forth needs a spoken answer: only with voice replies on
        # the user, 20 Dec: the conversation keeps going after a spoken turn whether or not answers are read out
        "conversation": bool(s.get("companion_conversation", True)),
        "voice_replies": bool(s.get("companion_voice_replies", False)),
        "orb": {
            "enabled": bool(s.get("orb_enabled", True)),
            "open_on": s.get("orb_open_on") or "hover",
            "position": orb_pos,
        },
        "wake": wake.LISTENER.status(),
    }


_SETTING_KEYS = {
    "companion_enabled", "companion_voice_provider", "companion_voice",
    "natural_voice", "voice_engine", "mic_device",
    "companion_model", "companion_language", "companion_speech_speed",
    "orb_enabled", "orb_open_on", "wake_word_enabled", "run_in_background", "start_at_login",
    "companion_conversation", "companion_voice_replies",
}


@router.post("/settings")
def save_settings(body: dict) -> dict:
    partial = {k: v for k, v in body.items() if k in _SETTING_KEYS}
    if partial.get("orb_open_on") not in (None, "hover", "click"):
        partial.pop("orb_open_on")
    if partial.get("companion_voice_provider") not in (None, "auto", "natural", "system"):
        partial.pop("companion_voice_provider")
    if "companion_voice_provider" in partial:
        # One voice choice for the whole app: the Windows voice everywhere, or natural.
        partial["voice_engine"] = "system" if partial["companion_voice_provider"] == "system" else "natural"
    saved = app_settings.save(partial)
    if "mic_device" in partial:
        wake.LISTENER.stop()  # reopen with the newly chosen microphone
        import time as _t

        _t.sleep(0.3)
        wake.LISTENER.apply()
    elif partial.keys() & {"wake_word_enabled", "companion_enabled"}:
        wake.LISTENER.apply()
    return saved


class OrbPosition(BaseModel):
    display: int = 0
    fx: float  # 0..1 across that display
    fy: float


@router.post("/orb/position")
def orb_position(body: OrbPosition) -> dict:
    pos = {"display": body.display, "fx": min(1.0, max(0.0, body.fx)), "fy": min(1.0, max(0.0, body.fy))}
    app_settings.save_raw({"orb_position": pos})
    return {"ok": True, "position": pos}


@router.post("/orb/reset")
def orb_reset() -> dict:
    app_settings.save_raw({"orb_position": None})
    return {"ok": True}


@router.get("/wake/stream")
async def wake_stream():
    """Server-sent events: {"type": "wake", "command", "x", "y"} when someone
    says "Hey Oculiz"."""
    q = wake.LISTENER.subscribe()

    async def gen():
        try:
            yield ": hello\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20)
                    yield _sse(_out(ev))
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            wake.LISTENER.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/log")
def overlay_log(body: dict) -> dict:
    """A line from an overlay window (they have no console in the app)."""
    session.log(f"overlay {body.get('i', '?')}: {str(body.get('msg', ''))[:300]}")
    return {"ok": True}


@router.post("/wake/pause")
def wake_pause(body: dict) -> dict:
    """The overlay is busy with a hands-free turn: don't listen for the wake word."""
    wake.LISTENER.pause(float(body.get("seconds") or 3))
    return {"ok": True}


# -- dictation: hold, speak, and the words are typed where you are ---------------
dictation = APIRouter(prefix="/api/dictation")


@dictation.post("/start")
async def dictation_start() -> dict:
    session.STATE.stop()
    rec = shared_recorder()
    ok = await asyncio.to_thread(rec.start)
    return {"ok": ok, "error": rec.error}


@dictation.post("/stop")
async def dictation_stop() -> dict:
    audio = await asyncio.to_thread(shared_recorder().stop)
    text = await asyncio.to_thread(session.transcribe, audio)
    return {"text": _tidy_dictation(text)}


def _tidy_dictation(text: str) -> str:
    """Whisper output -> what gets typed: trimmed, no leading space, a
    sentence-final period kept only if the user spoke a full sentence."""
    text = (text or "").strip()
    if text.lower() in ("you", "thank you.", "thanks for watching!", "."):
        # Classic Whisper hallucinations on near-silence.
        return ""
    return text
