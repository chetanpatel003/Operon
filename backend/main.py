"""Oculiz backend — FastAPI server.

Runs entirely on the local machine (default: http://127.0.0.1:7842). Serves
the overlay UI (frontend/) and the router API. No Oculiz server, no
telemetry, no data leaves this machine except the transcript + context of a
query the user actually submits, sent directly to the AI provider they
picked (or the router picked for them) using their own API key.
"""

from __future__ import annotations

import asyncio
import re
import os
import sys
import threading
import time
import webbrowser

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles
import json

from . import keychain_vault

# macOS: all secrets in one keychain item (one permission dialog, not ~8).
# Before anything below can read a key.
keychain_vault.install()

from . import account
from . import app_credentials
from . import auth_flow
from . import capability_registry as registry
from . import cloud_oauth
from . import config
from . import conversations
from . import live as live_engine
from . import logs
from . import oauth_engine
from . import pro_account
from . import router as router_engine
from . import screen
from . import settings as app_settings
from .clients import ModelClientError, get_client
from .models import (
    AppCredentialsRequest,
    AuthLoginRequest,
    AuthRegisterRequest,
    ConversationSaveRequest,
    KeySetRequest,
    LiveTurnRequest,
    OpenExternalRequest,
    QueryRequest,
    RouteDecision,
    RoutingLogEntry,
    StatusResponse,
    VoiceSessionRequest,
)
from .oauth_registry import APP_REGISTRY, AUTH_PROVIDERS
from .paths import data_dir, frontend_dir

from .agents import jobs as agent_jobs
from .agents.routes import router as agent_routes
from . import oculiz_account
from .connected_apps import catalog as connected_apps_catalog
from .connected_apps import service as connected_apps
from .connected_apps.composio_api import ComposioError
from .companion import displays as companion_displays
from .companion.routes import dictation as dictation_routes
from .companion.routes import router as companion_routes

# Physical pixels everywhere (screenshots, monitor rects, the companion's
# pointing) — must happen before anything touches GDI.
companion_displays.enable_dpi_awareness()

from .version import VERSION  # noqa: E402

app = FastAPI(title="Oculiz Router", version=VERSION)
app.include_router(companion_routes)
app.include_router(dictation_routes)
app.include_router(agent_routes)


@app.middleware("http")
async def _not_launched(request, call_next):
    """Skills and Memory are not part of the launch (skills.ENABLED / memory.ENABLED): their API answers 404."""
    p = request.url.path
    if p.startswith(("/api/skills", "/api/memory")):
        from . import memory as _memory, skills as _skills

        if (p.startswith("/api/skills") and not _skills.ENABLED) or (p.startswith("/api/memory") and not _memory.ENABLED):
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "Not available."}, status_code=404)
    return await call_next(request)


@app.middleware("http")
async def _connections_changed(request, call_next):
    """Adding or removing an AI key, or signing in/out, changes which AIs are
    connected: drop the short-lived cache so the next message sees it."""
    response = await call_next(request)
    p = request.url.path
    if request.method in ("POST", "PUT", "DELETE") and p.startswith(("/api/keys", "/api/ai/", "/api/oculiz/", "/auth/oculiz", "/api/auth/")):
        try:
            registry.invalidate_connected()
        except Exception:
            pass
    return response
from . import hub  # noqa: E402

app.include_router(hub.router)

def debug_log_path():
    return data_dir() / "click-debug.log"


@app.post("/api/debug/log")
def debug_log(body: dict) -> dict:
    """Temporary diagnostic sink for the live-share stop/exit button
    investigation — the frontend posts here on every click and on every
    caught exception in that flow, so real user clicks can be inspected
    after the fact instead of relying on synthetic-click automation, which
    WebView2 filters differently from genuine input."""
    data_dir().mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%H:%M:%S')} {json.dumps(body)}\n"
    with open(debug_log_path(), "a", encoding="utf-8") as f:
        f.write(line)
    return {"ok": True}

FRONTEND_DIR = frontend_dir()


@app.middleware("http")
async def _no_store_frontend(request, call_next):
    """The desktop WebView2 caches http responses aggressively, so after a
    rebuild the window can keep running the previous build's HTML/JS. Never
    let the frontend be cached — always serve the freshly-installed files."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".css", ".png", ".jpg", ".jpeg", ".svg", ".ttf", ".woff", ".woff2")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    # T7: the app's pages are loaded from here (WebviewUrl::External), so their
    # CSP is this header; tauri.conf.json's csp only covers Tauri's own assets.
    from . import security as _security

    for k, v in _security.page_headers(path).items():
        response.headers[k] = v
    return response


def _background_priority() -> None:
    """Oculiz's backend works in the background: below-normal CPU priority, so
    whatever the user is doing (the mouse, typing, a video) always comes first."""
    if sys.platform != "win32" or "pytest" in sys.modules:
        return
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
    except Exception:
        pass


_background_priority()


@app.on_event("shutdown")
def _flush_companion_task() -> None:
    """The companion's task file: write the pending (debounced) save now.
    Runs when uvicorn shuts down (SIGTERM, Ctrl-C); atexit covers the rest."""
    from .companion import task_file

    task_file.flush()


@app.on_event("startup")
def _connect_autopilot_profile() -> None:
    """UIX-Z Z2: the Settings row "Let Oculiz fill forms from my saved details" works through UIX-C's profile_data.
    Connecting it reads nothing and turns nothing on: the switch stays off until its own click-only row."""
    from .companion.autopilot import profile_data, switches

    switches.connect_profile(profile_data)


@app.on_event("startup")
async def _preload_voice_pipeline() -> None:
    """Load the STT model and warm up a TTS engine in the background at
    startup rather than lazily on the first voice turn — otherwise the
    user's very first voice interaction eats several extra seconds of
    one-time model-load cost on top of the actual response time."""
    def _warm():
        from .voice import stt as voice_stt
        from .voice import tts as voice_tts

        voice_stt._get_model()
        voice_tts._ensure_worker()
        # The natural voice is loaded when the user starts talking, not here (voice/natural.py: IDLE_RELEASE_S)

    def _warm_companion():
        from .companion import platform as companion_platform

        companion_platform.get().warm_up()
        from .companion.platform import apps as companion_apps

        companion_apps.warm()

    threading.Thread(target=_warm, daemon=True).start()
    threading.Thread(target=_warm_companion, daemon=True).start()
    if "pytest" not in sys.modules:
        def _warm_ai():  # live, 18 Dec: the first question after a start waited ~3 s for these
            try:
                import openai  # noqa: F401

                from . import ai_models

                ai_models.refresh_status()
            except Exception:
                pass

        threading.Thread(target=_warm_ai, daemon=True).start()
    # Know which apps are connected from the start (for the companion and jobs).
    if "pytest" not in sys.modules and connected_apps.mode() != "none":
        async def _warm_apps():
            try:
                await connected_apps.statuses(force=True)
            except Exception:
                pass

        asyncio.get_running_loop().create_task(_warm_apps())
    # Know which AIs are connected before the first message (that check
    # otherwise adds a second to the very first answer).
    if "pytest" not in sys.modules:
        async def _warm_connected():
            try:
                await registry.connected_tools()
            except Exception:
                pass

        asyncio.get_running_loop().create_task(_warm_connected())
    # Install and go: get a guest pass so the built-in Oculiz AI works at once.
    if "pytest" not in sys.modules:
        async def _guest_pass():
            try:
                await oculiz_account.ensure_guest()
            except Exception:
                pass

        asyncio.get_running_loop().create_task(_guest_pass())
    # Automations: scheduled jobs (they run as background jobs).
    if "pytest" not in sys.modules:
        try:
            from . import automations as automations_mod

            automations_mod.start_scheduler()
        except Exception:
            pass
    # "Learn from my work" (only when the user turned it on).
    if "pytest" not in sys.modules:
        try:
            from . import skills as skills_mod

            if skills_mod.journal_enabled():
                skills_mod.start_journal()
        except Exception:
            pass
    # "Hey Oculiz" — local wake word (off in tests and when switched off).
    if "pytest" not in sys.modules and os.environ.get("OCULIZ_NO_WAKE") != "1":
        from .companion import wake as companion_wake

        companion_wake.LISTENER.apply()
    try:
        agent_jobs.recover_after_restart()
    except OSError:
        pass

# Shared "what is Oculiz doing right now" state. The main window writes it as
# the voice turn progresses (listening/thinking/speaking/idle); the separate
# always-on-top overlay window (its own webview, no shared JS state) polls it
# so the ambient bar shown while you work in another app reflects reality
# instead of a canned animation.
_voice_status_lock = threading.Lock()
_voice_status: dict = {"state": "idle", "text": "Oculiz is listening and watching your screen"}


@app.post("/api/voice/status")
def set_voice_status(payload: dict) -> dict:
    global _voice_status
    with _voice_status_lock:
        _voice_status = {
            "state": str(payload.get("state", "idle")),
            "text": str(payload.get("text", "")),
        }
    return {"ok": True}


@app.get("/api/voice/status")
def get_voice_status() -> dict:
    with _voice_status_lock:
        return dict(_voice_status)


# One-shot signal that the OVERLAY window's "Stop sharing" button was
# clicked, so the MAIN window (a separate webview — nothing shared directly)
# can put its own pin button and widget back to the off state. Deliberately
# a consumed-once trigger (same shape as the pre-existing _voice_trigger_pending
# above) rather than a persistent "is float mode on" flag that both windows
# poll and compare against their own local state: a level-compare version of
# this raced against the main window's own optimistic UI update — polling
# read the backend flag *before* the main window's own POST had landed,
# saw a stale "off", and immediately reverted the widget it had just shown,
# which is what "the pin just blinks" was.
_float_stop_lock = threading.Lock()
_float_stop_pending = False


@app.post("/api/float-mode/stop")
def request_float_stop() -> dict:
    global _float_stop_pending
    with _float_stop_lock:
        _float_stop_pending = True
    return {"ok": True}


@app.post("/api/float-mode/stop/take")  # F39: reading clears the flag, so not a GET
def check_float_stop() -> dict:
    global _float_stop_pending
    with _float_stop_lock:
        pending, _float_stop_pending = _float_stop_pending, False
    return {"stop_requested": pending}


# --- Live screen-share ("Gemini Live") session control --------------------
# Set when the session is being ended, so an in-progress mic recording in a
# live turn breaks out immediately rather than waiting out its silence timer.
_live_abort = threading.Event()


@app.post("/api/live/start")
def live_start() -> dict:
    """User clicked the screen-share button: begin watching the screen (the
    background keyframe capturer starts building change-detected context)."""
    if not screen.capture_permitted():
        return {"ok": False, "error": screen.PERMISSION_HELP}
    _live_abort.clear()
    live_engine.session.start()
    return {"ok": True}


@app.post("/api/live/stop")
def live_stop() -> dict:
    """End the live session from anywhere (main window's close, or the
    overlay's 'Stop sharing'). Stops the capturer, breaks any in-progress
    recording, and raises the one-shot stop signal the main window polls so
    its own UI winds the session down even when the overlay initiated it."""
    global _float_stop_pending
    _live_abort.set()
    live_engine.session.stop()
    with _float_stop_lock:
        _float_stop_pending = True
    return {"ok": True}


@app.post("/api/conversation/stop")
def conversation_stop() -> dict:
    """Ends an ongoing voice-only conversation (no screen involved, so
    unlike /api/live/stop this never touches live_engine.session — it just
    breaks whatever mic recording is currently in progress)."""
    _live_abort.set()
    return {"ok": True}


@app.post("/api/live/turn")
async def live_turn(request: LiveTurnRequest):
    """One turn of the live conversational loop: listen -> transcribe ->
    grab the right screen context -> route to a vision model -> stream and
    speak the answer. The frontend calls this in a loop while sharing; each
    call is bounded (one utterance), which keeps cancellation clean."""
    from .voice import audio as voice_audio
    from .voice import stt as voice_stt
    from .voice import tts as voice_tts

    log_id = logs.new_id()
    if request.share_screen and not screen.capture_permitted():
        async def _denied():
            yield _sse("error", {"message": screen.PERMISSION_HELP})
        return StreamingResponse(_denied(), media_type="text/event-stream")
    if request.share_screen and not live_engine.session.running:
        live_engine.session.start()

    async def event_stream():
        _live_abort.clear()
        yield _sse("listening", {})
        recorded = await asyncio.to_thread(voice_audio.record_until_silence, _live_abort.is_set)
        if _live_abort.is_set():
            yield _sse("stopped", {})
            return
        if recorded.size == 0:
            # No speech this window — the frontend just loops and listens
            # again. This is the natural "waiting for you" idle state.
            yield _sse("silence", {})
            return

        yield _sse("transcribing", {})
        transcript = await asyncio.to_thread(voice_stt.transcribe, recorded)
        if not transcript:
            yield _sse("silence", {})
            return

        yield _sse("transcript", {"text": transcript})

        if request.share_screen:
            images, labels = await asyncio.to_thread(live_engine.session.context_for_query, transcript)
            if images:
                # Hand the ask-moment frame (always last) to the UI so it can
                # attach it to the user's message in the chat.
                yield _sse("screenshot", {"image_b64": images[-1]})
        else:
            images, labels = [], []

        query_request = QueryRequest(
            transcript=transcript,
            context=request.context,
            user_override_tool=request.user_override_tool,
            user_override_model=request.user_override_model,
            attached_images_b64=images or None,
            image_labels=labels or None,
            history=request.history,
        )
        decision = await router_engine.route(query_request, fast=True)
        voice_tts.stop_pending()
        # Voice replies off (the default): the answer only streams onto the screen
        speaker = voice_tts.SentenceSpeaker() if app_settings.load().get("companion_voice_replies", False) \
            else voice_tts.SilentSpeaker()
        async for event in _stream_answer(query_request, decision, log_id, speaker=speaker):
            yield event

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/api/voice/voices")
async def get_voice_voices() -> dict:
    """List installed OS voices for the Settings picker, plus the
    currently-selected one."""
    from .voice import tts as voice_tts

    voices = await asyncio.to_thread(voice_tts.list_voices)
    current = app_settings.load()
    return {"voices": voices, "selected": current["voice_id"], "rate": current["voice_rate"]}


@app.post("/api/voice/test")
async def test_voice() -> dict:
    from .voice import tts as voice_tts

    voice_tts.speak("Hi, I'm Oculiz. This is what I sound like.")
    return {"ok": True}


@app.post("/api/voice/voices/select")
async def set_voice_voice(payload: dict) -> dict:
    from .voice import tts as voice_tts

    voice_id = str(payload.get("voice_id", ""))
    rate = payload.get("rate")
    update = {"voice_id": voice_id}
    if isinstance(rate, (int, float)):
        update["voice_rate"] = int(rate)
    saved = app_settings.save(update)
    voice_tts.set_voice(voice_id)
    if "voice_rate" in update:
        voice_tts.set_rate(update["voice_rate"])
    return saved


@app.get("/api/status", response_model=StatusResponse)
async def get_status() -> StatusResponse:
    connected = config.connected_providers()
    connected["ollama"] = await registry.is_connected("ollama")
    router_mode = "smart" if (app_settings.load_all().get("router_mode") == "smart") else "instant"
    return StatusResponse(connected_tools=connected, router_mode=router_mode)


@app.get("/api/capabilities")
async def get_capabilities() -> dict:
    from . import edition

    if not edition.own_keys():
        # F51: v1 offers Oculiz AI only: no Ollama probe, no OpenRouter catalogue.
        ollama_running, ollama_models, openrouter_catalogue = False, [], []
    else:
        ollama_running, ollama_models = await registry.ollama_status()
        # Fetched whether or not a key is present: Setup shows what a key would
        # unlock ("446 models, 14 of them free with vision") before you have one.
        openrouter_catalogue = await registry.openrouter_catalogue()
    out = {}
    for name, profile in registry.TOOL_REGISTRY.items():
        if not edition.tool_allowed(name):
            continue
        if name == "ollama":
            connected = bool(ollama_models)
        else:
            connected = await registry.is_connected(name)
        entry = {
            "label": profile["label"],
            "strengths": profile["strengths"],
            "models": profile["models"],
            "connected": connected,
            "requires_key": profile["requires_key"],
        }
        if name == "ollama":
            entry["server_running"] = ollama_running
        if name == "openrouter":
            # The dropdown gets every model; `models` above stays the short
            # router list so the routing prompt isn't swamped.
            entry["catalogue"] = [
                {"id": m["id"], "name": m["name"], "free": m["free"], "vision": m["vision"]}
                for m in openrouter_catalogue
            ]
            entry["total_models"] = len(openrouter_catalogue)
            entry["free_vision_models"] = sum(1 for m in openrouter_catalogue if m["free"] and m["vision"])
        out[name] = entry
    return out


# The webview inside the packaged desktop app doesn't send target="_blank"
# links to the OS browser, so "Get a key" links call this endpoint instead,
# which uses Python's webbrowser module to open the user's real default
# browser. Restricted to an exact allowlist — this must never become a way
# to open an arbitrary URL supplied by page content.
ALLOWED_EXTERNAL_URLS = {
    "https://aistudio.google.com/apikey",
    "https://console.anthropic.com/settings/keys",
    "https://platform.openai.com/api-keys",
    "https://www.perplexity.ai/settings/api",
    "https://console.mistral.ai/api-keys/",
    "https://platform.deepseek.com/api_keys",
    "https://ollama.com/download",
    "https://ollama.com/search",
    "https://console.groq.com/keys",
    "https://console.x.ai/",
    "https://openrouter.ai/settings/keys",
    "https://platform.composio.dev/",
    "https://oculiz.com/terms",
    "https://oculiz.com/privacy",
    "mailto:hello@oculiz.com",
    # Connect Apps / sign-in provider developer-app registration pages —
    # same allowlist reasoning as the AI provider key pages above.
    "https://console.cloud.google.com/apis/credentials",
    "https://portal.azure.com/#blade/Microsoft_AAD_RegisteredApps/CreateApplicationBlade",
    "https://api.slack.com/apps",
    "https://www.notion.so/my-integrations",
    "https://www.dropbox.com/developers/apps",
    "https://app.box.com/developers/console",
    "https://app.asana.com/0/my-apps",
    "https://www.canva.com/developers/apps",
    "https://developer.apple.com/account/resources/identifiers/list/serviceId",
}


@app.post("/api/open-external")
def open_external(body: OpenExternalRequest) -> dict:
    if body.url not in ALLOWED_EXTERNAL_URLS:
        raise HTTPException(400, "URL not allowed")
    opened = webbrowser.open(body.url)
    return {"ok": opened}


# --- Connect AI: catalog, key check + connect, model choice -------------------

from . import ai_catalog  # noqa: E402

ai_catalog.apply_preferences()


@app.post("/api/open-link")
def open_link(body: dict) -> dict:
    """A link the user clicked in an answer: open it in their browser."""
    url = str(body.get("url") or "")
    if not url.startswith(("https://", "http://")) or len(url) > 4000:
        raise HTTPException(400, "Only web links can be opened.")
    webbrowser.open(url)
    return {"ok": True}


@app.get("/api/edition")
def get_edition() -> dict:
    """F51: what this build offers (v1: Oculiz AI only, no own keys)."""
    from . import edition

    return {"own_keys": edition.own_keys()}


def _own_keys_or_403() -> None:
    from . import edition

    if not edition.own_keys():
        raise HTTPException(403, "This version of Oculiz uses Oculiz AI only; own AI keys aren't used.")


@app.get("/api/ai/catalog")
def ai_catalog_list() -> dict:
    from . import edition

    if not edition.own_keys():
        return {"store": config.key_store_label(), "providers": [], "own_keys": False}
    return {"store": config.key_store_label(), "providers": ai_catalog.catalog(), "own_keys": True}


@app.post("/api/ai/connect")
async def ai_connect(body: dict) -> dict:
    _own_keys_or_403()
    try:
        return await ai_catalog.connect(str(body.get("provider", "")), str(body.get("api_key", "")),
                                        str(body.get("model", "") or ""))
    except ai_catalog.KeyCheckFailed as e:
        raise HTTPException(400, str(e))


@app.get("/api/ai/models/{provider_id}")
async def ai_models(provider_id: str) -> dict:
    if provider_id not in ai_catalog.BY_ID:
        raise HTTPException(404, "Unknown AI provider")
    p = ai_catalog.BY_ID[provider_id]
    if not config.get_key(provider_id):
        return {"models": list(p.models), "live": False}
    try:
        return {"models": ai_catalog._sort_models(p, await ai_catalog.list_models(provider_id)), "live": True}
    except ai_catalog.KeyCheckFailed as e:
        return {"models": list(p.models), "live": False, "error": str(e)}


@app.post("/api/ai/model")
def ai_set_model(body: dict) -> dict:
    provider_id = str(body.get("provider", ""))
    if provider_id not in ai_catalog.BY_ID:
        raise HTTPException(404, "Unknown AI provider")
    ai_catalog.set_preferred_model(provider_id, str(body.get("model", "") or ""))
    return {"ok": True}


@app.get("/api/keys")
def list_keys() -> dict:
    """What the Settings keys list shows about each stored key — whether it
    is set, its last four characters, and when it was added. Never the key
    itself: nothing in Oculiz has a reason to send a key back out, and this
    response reaches the webview."""
    return {"store": config.key_store_label(), "keys": config.key_metadata()}


@app.post("/api/keys")
def set_key(body: KeySetRequest) -> dict:
    _own_keys_or_403()
    if not body.api_key.strip():
        raise HTTPException(400, "API key cannot be empty")
    config.set_key(body.provider, body.api_key.strip())
    return {"ok": True}


@app.delete("/api/keys/{provider}")
def delete_key(provider: str) -> dict:
    _own_keys_or_403()  # F51: v1 never deletes a key saved before it
    config.clear_key(provider)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Account — local email/password + "Sign in with Google/Apple". See
# account.py and auth_flow.py for why this is all local, no Oculiz server.
# ---------------------------------------------------------------------------


def _current_user(authorization: str | None) -> dict | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    return account.get_session_user(authorization.removeprefix("Bearer ").strip())


@app.post("/api/auth/register")
def auth_register(body: AuthRegisterRequest) -> dict:
    try:
        return account.register(body.email, body.password, body.display_name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/auth/login")
def auth_login(body: AuthLoginRequest) -> dict:
    try:
        return account.login(body.email, body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/auth/logout")
def auth_logout(authorization: str | None = Header(None)) -> dict:
    if authorization and authorization.startswith("Bearer "):
        account.logout(authorization.removeprefix("Bearer ").strip())
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(authorization: str | None = Header(None)) -> dict:
    user = _current_user(authorization)
    return {"user": user}


@app.get("/api/auth/providers")
async def auth_providers() -> dict:
    managed = await cloud_oauth.managed_providers()
    return {
        pid: {
            "label": p.label, "configured": app_credentials.has_credentials(pid), "docs_url": p.docs_url,
            # True means Oculiz has its own app for this one — the
            # frontend shows a plain "Sign in" button, no credential
            # paste-in needed. Either because Oculiz bundles its own
            # default (Google's Desktop-app client — see
            # oculiz_shared_credentials.py) or because the cloud service
            # mediates it (SIGN_IN_AND_CONNECTIONS.md). The frontend
            # doesn't need to know which.
            "oculiz_managed": pid in managed or app_credentials.has_oculiz_default(pid),
        }
        for pid, p in AUTH_PROVIDERS.items()
    }


@app.post("/api/auth/providers/{provider_id}/credentials")
def auth_set_credentials(provider_id: str, body: AppCredentialsRequest) -> dict:
    if provider_id not in AUTH_PROVIDERS:
        raise HTTPException(404, "unknown identity provider")
    if not body.client_id.strip():
        raise HTTPException(400, "Client ID cannot be empty")
    app_credentials.set_credentials(
        provider_id, body.client_id.strip(), body.client_secret,
        body.apple_team_id, body.apple_key_id, body.apple_private_key,
    )
    return {"ok": True}


@app.post("/api/auth/oauth/{provider_id}/start")  # F39: opens the browser, starts a sign-in
async def auth_oauth_start(provider_id: str) -> dict:
    provider = AUTH_PROVIDERS.get(provider_id)
    if not provider:
        raise HTTPException(404, "unknown identity provider")
    callback_url = f"{_LOCAL_BASE}/api/auth/oauth/{provider_id}/callback"
    try:
        if app_credentials.has_credentials(provider_id) or app_credentials.has_oculiz_default(provider_id):
            # Exchanged directly from this desktop — either the user's own
            # pasted BYOK credentials, or (for Google) Oculiz's bundled
            # Desktop-app client, which needs no cloud hop at all: Google's
            # loopback convention for that client type IS this exact
            # local exchange. See oculiz_shared_credentials.py.
            url = oauth_engine.build_authorize_url("auth", provider_id, provider)
        elif await cloud_oauth.is_managed(provider_id):
            # A provider whose client type genuinely needs a confidential
            # secret kept off this desktop — mediated by the cloud
            # service instead. See cloud/oauth.py.
            url = await cloud_oauth.start("auth", provider_id, callback_url)
        else:
            # Neither configured — raises the same clear "no client ID
            # set" message build_authorize_url always has.
            url = oauth_engine.build_authorize_url("auth", provider_id, provider)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    webbrowser.open(url)
    return {"opened": True}


@app.get("/api/auth/oauth/{provider_id}/callback", response_class=HTMLResponse)
async def auth_oauth_callback(
    provider_id: str, code: str = "", state: str = "", error: str = "", ref: str = "",
) -> str:
    provider = AUTH_PROVIDERS.get(provider_id)
    if not provider:
        return _oauth_landing_page("Unknown provider.", ok=False)
    if error:
        auth_flow.set_pending_error(error)
        return _oauth_landing_page(f"{provider.label} sign-in was cancelled.", ok=False)
    try:
        if ref:
            # Oculiz-mediated path: cloud/oauth.py already resolved who
            # this is (see its own identity-resolution step) — just
            # upsert the local account directly, same as complete_sign_in
            # does for the BYOK path, without re-deriving identity here.
            result = await cloud_oauth.resolve("auth", provider_id, ref)
            identity = result["identity"]
            session = account.upsert_oauth_user(
                email=identity["email"], display_name=identity["display_name"],
                avatar_url=identity["avatar_url"], provider=provider_id,
            )
            auth_flow.set_pending_result(session)
        else:
            tokens = await oauth_engine.exchange_code(provider, code, state)
            await auth_flow.complete_sign_in(provider_id, tokens)
    except Exception as e:  # noqa: BLE001 — shown to the user in the landing page + surfaced via /pending
        return _oauth_landing_page(f"Sign-in failed: {e}", ok=False)
    return _oauth_landing_page(f"Signed in with {provider.label}.", ok=True)


@app.post("/api/auth/pending")  # F39: one-shot, consumed on read
def auth_pending() -> dict:
    """The desktop app polls this right after opening the system browser for
    a sign-in — one-shot, consumed on read, same pattern as the rest of
    Oculiz's cross-window state sync."""
    result = auth_flow.take_pending_result()
    error = auth_flow.take_pending_error()
    return {"session": result, "error": error}


def _oauth_landing_page(message: str, ok: bool) -> str:
    color = "#1fe3a1" if ok else "#ef4444"
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>Oculiz</title>
<style>body{{background:#0a0d10;color:#e0e6ed;font-family:system-ui,sans-serif;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
.card{{text-align:center;padding:32px}}.dot{{width:10px;height:10px;border-radius:50%;
background:{color};display:inline-block;margin-right:8px}}</style></head>
<body><div class="card"><p><span class="dot"></span>{message}</p>
<p style="color:#6b7a8d;font-size:13px">You can close this tab and return to Oculiz.</p>
</div></body></html>"""


# ---------------------------------------------------------------------------
# Oculiz Pro — subscription-based access to a hosted model proxy (cloud/),
# additive to (never replacing) the BYOK path above: a Free user's
# experience is unchanged if they never touch this. See pro_account.py and
# clients/oculiz_pro_client.py. The checkout success/cancel URLs are this
# same loopback address (127.0.0.1:7842), same pattern as every OAuth flow
# above — the browser step happens in the system browser, never an in-app
# webview, and lands back here once Stripe is done with it.
# ---------------------------------------------------------------------------

_LOCAL_BASE = "http://127.0.0.1:7842"


@app.post("/api/pro/checkout/start")  # F39: creates a checkout, opens the browser
async def pro_checkout_start() -> dict:
    try:
        url = await pro_account.start_checkout(
            success_url=f"{_LOCAL_BASE}/api/pro/callback",
            cancel_url=f"{_LOCAL_BASE}/",
        )
    except pro_account.ProNotConfigured as e:
        raise HTTPException(503, str(e))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    webbrowser.open(url)
    return {"opened": True}


@app.get("/api/pro/callback", response_class=HTMLResponse)
async def pro_callback(session_id: str = "") -> str:
    if not session_id:
        return _oauth_landing_page("Missing checkout session — try upgrading again.", ok=False)
    try:
        await pro_account.resolve_checkout(session_id)
    except Exception as e:  # noqa: BLE001 — shown directly to the user in the landing page
        return _oauth_landing_page(f"Couldn't activate Oculiz Pro: {e}", ok=False)
    registry.reset_oculiz_pro_cache()
    return _oauth_landing_page("Oculiz Pro is active. Welcome!", ok=True)


@app.get("/api/pro/status")
async def pro_status() -> dict:
    if not pro_account.CLOUD_URL:
        return {"configured": False, "connected": False}
    try:
        status = await pro_account.fetch_status()
    except Exception as e:  # cloud service unreachable — distinct from "not connected"
        return {"configured": True, "connected": pro_account.is_connected(), "error": str(e)}
    if status is None:
        return {"configured": True, "connected": False}
    return {"configured": True, "connected": True, **status}


@app.post("/api/pro/disconnect")
def pro_disconnect() -> dict:
    pro_account.disconnect()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Connected apps (Gmail, Slack, Notion, ... through Composio) — see
# backend/connected_apps/. One Connect button per app: Composio's hosted
# sign-in opens in the browser and keeps the tokens; nothing to register.
# ---------------------------------------------------------------------------


def _apps_error(e: Exception) -> HTTPException:
    status = getattr(e, "status", 502) or 502
    return HTTPException(status if 400 <= status < 600 else 502, str(e))


@app.get("/api/apps")
async def apps_list(refresh: bool = False) -> dict:
    return await connected_apps.list_apps(force=refresh)


@app.get("/api/apps/search")
async def apps_search(q: str = "") -> dict:
    try:
        return {"apps": await connected_apps.search(q)}
    except ComposioError as e:
        raise _apps_error(e)


@app.post("/api/apps/{slug}/connect")
async def apps_connect(slug: str) -> dict:
    try:
        url = await connected_apps.connect(slug)
    except ComposioError as e:
        raise _apps_error(e)
    if not url.startswith("https://"):
        raise HTTPException(502, "The sign-in link didn't look right.")
    webbrowser.open(url)
    return {"opened": True}


@app.post("/api/apps/{slug}/disconnect")
async def apps_disconnect(slug: str) -> dict:
    try:
        await connected_apps.disconnect(slug)
    except ComposioError as e:
        raise _apps_error(e)
    return {"ok": True}


class AppsSetupRequest(BaseModel):
    api_key: str


@app.post("/api/apps/setup")
async def apps_setup(body: AppsSetupRequest) -> dict:
    """Developer setup: a Composio API key, kept in Windows Credential Manager."""
    try:
        await connected_apps.set_key(body.api_key)
    except ComposioError as e:
        raise _apps_error(e)
    return {"ok": True}


@app.delete("/api/apps/setup")
def apps_setup_clear() -> dict:
    connected_apps.clear_key()
    return {"ok": True}


# --- Oculiz account (Sign in with Google via the Oculiz server) -------------------
@app.get("/api/oculiz/account")
async def oculiz_account_status(refresh: bool = False) -> dict:
    return await oculiz_account.status(force=refresh)


@app.post("/api/oculiz/signin")
def oculiz_account_signin() -> dict:
    webbrowser.open(oculiz_account.signin_url())
    return {"opened": True}


@app.post("/api/oculiz/signout")
async def oculiz_account_signout() -> dict:
    await oculiz_account.sign_out()
    return {"ok": True}


class EmailAuthBody(BaseModel):
    email: str
    password: str
    name: str = ""
    recovery_code: str = ""


def _account_http(e: Exception) -> HTTPException:
    return HTTPException(getattr(e, "status", 400) or 400, str(e))


@app.post("/api/oculiz/email/signup")
async def oculiz_email_signup(body: EmailAuthBody) -> dict:
    try:
        return await oculiz_account.email_signup(body.email, body.password, body.name)
    except oculiz_account.AccountError as e:
        raise _account_http(e)


@app.post("/api/oculiz/email/signin")
async def oculiz_email_signin(body: EmailAuthBody) -> dict:
    try:
        return await oculiz_account.email_signin(body.email, body.password)
    except oculiz_account.AccountError as e:
        raise _account_http(e)


@app.post("/api/oculiz/email/recover")
async def oculiz_email_recover(body: EmailAuthBody) -> dict:
    try:
        return await oculiz_account.email_recover(body.email, body.recovery_code, body.password)
    except oculiz_account.AccountError as e:
        raise _account_http(e)


@app.get("/api/oculiz/profile")
async def oculiz_profile_get(refresh: bool = True) -> dict:
    data = await oculiz_account.get_profile(refresh)
    data["onboarded"] = bool(app_settings.load_all().get("onboarding_done"))
    return data


@app.put("/api/oculiz/profile")
async def oculiz_profile_put(body: dict) -> dict:
    try:
        out = await oculiz_account.save_profile(body)
    except oculiz_account.AccountError as e:
        raise _account_http(e)
    if body.get("onboarded"):
        app_settings.save_raw({"onboarding_done": True})
        _companion_follow_settings()
    return out


@app.post("/api/oculiz/onboarding")
def oculiz_onboarding(body: dict) -> dict:
    """Mark onboarding finished (or reset it to see it again)."""
    app_settings.save_raw({"onboarding_done": bool(body.get("done", True))})
    _companion_follow_settings()
    return {"ok": True}


def _companion_follow_settings() -> None:
    """Setup finished (or reset): start or stop "Hey Oculiz" to match."""
    try:
        from .companion import wake as _wake

        _wake.LISTENER.apply()
    except Exception:
        pass


@app.delete("/api/oculiz/account")
async def oculiz_account_delete() -> dict:
    try:
        await oculiz_account.delete_account()
    except oculiz_account.AccountError as e:
        raise _account_http(e)
    return {"ok": True}


@app.get("/auth/oculiz/callback", response_class=HTMLResponse)
async def oculiz_account_callback(ref: str = "") -> str:
    if not ref:
        return _oauth_landing_page("Sign-in didn't finish. Try again from Oculiz.", ok=False)
    try:
        who = await oculiz_account.resolve(ref)
    except oculiz_account.AccountError as e:
        return _oauth_landing_page(str(e), ok=False)
    return _oauth_landing_page(f"Signed in to Oculiz as {who.get('email') or 'you'}.", ok=True)


@app.get("/apps/connected", response_class=HTMLResponse)
def apps_connected_page(app: str = "", status: str = "") -> str:
    """Where the browser lands after signing in to an app."""
    entry = connected_apps_catalog.BY_SLUG.get(app)
    name = entry[1] if entry else "Your app"
    if status and status.lower() not in ("success", "active", "ok"):
        return _oauth_landing_page(f"Connecting {name} didn't finish. You can try again from Oculiz.", ok=False)
    return _oauth_landing_page(f"{name} is connected to Oculiz.", ok=True)


@app.post("/api/route")
async def route_only(request: QueryRequest) -> dict:
    """Dry-run the router: return the decision without calling any model."""
    decision = await router_engine.route(request)
    entry = RoutingLogEntry(
        id=logs.new_id(),
        timestamp=logs.now_iso(),
        transcript=request.transcript,
        context_types=[k for k, v in request.context.model_dump().items() if v],
        decision=decision,
        status="routed",
    )
    logs.append(entry)
    return {"decision": decision.model_dump(), "log_id": entry.id}


_APP_ALIASES = {
    "googledocs": ("google doc", "google docs", "gdoc", "docs document"),
    "googlesheets": ("google sheet", "google sheets", "spreadsheet"),
    "gmail": ("gmail", "my email", "my inbox", "my mail", "an email to", "email to"),
    "googlecalendar": ("google calendar", "my calendar", "calendar event", "meeting invite"),
    "googledrive": ("google drive", "my drive"),
}
_ACTION_WORDS = re.compile(
    r"\b(write|send|create|add|draft|schedule|post|update|edit|append|put|save|make|reply|delete|remove|share|"
    r"read|check|find|search|list|summari[sz]e|open|move|invite|book|set up|organi[sz]e)\b", re.I)


async def _app_task(request: QueryRequest) -> tuple[str, str] | None:
    """A chat message asking Oculiz to do something in one of the user's
    connected apps -> (app name, slug). Those run as a background job with
    the app's tools (anything that changes things asks first)."""
    text = (request.transcript or "").lower()
    from .connected_apps import catalog as app_catalog

    if request.app_slug and not request.dry_run:
        # Picked from the + menu: run it in that app, whatever the wording.
        try:
            rows = await connected_apps.statuses()
        except Exception:
            rows = []
        for r in rows:
            if r.get("slug") == request.app_slug and r.get("connected"):
                name = app_catalog.BY_SLUG[r["slug"]][1] if r["slug"] in app_catalog.BY_SLUG else r.get("name") or r["slug"]
                return name, r["slug"]
    if request.dry_run or request.user_override_tool or not _ACTION_WORDS.search(text):
        return None

    wanted = []
    for slug, name, *_ in app_catalog.APPS:
        aliases = _APP_ALIASES.get(slug, ()) + (name.lower(),)
        if any(a in text for a in aliases):
            wanted.append((slug, name))
    if not wanted:
        return None
    try:
        rows = await connected_apps.statuses()
    except Exception:
        return None
    live = {r["slug"] for r in rows if r.get("connected")}
    for slug, name in wanted:
        if slug in live:
            return name, slug
    return None


async def _stream_app_handoff(request: QueryRequest, app_name: str):
    from .agents import jobs as agent_jobs

    started = time.perf_counter()
    yield _sse("route", {"tool": "oculiz_ai", "model": "Oculiz agent", "source": "app_action",
                         "reason": f"This is something to do in {app_name}, so an Oculiz agent does it with your "
                                   f"connected {app_name} (it asks before changing anything).",
                         "connected_tools": [], "chain": None})
    try:
        job = await agent_jobs.start(request.transcript, f"{app_name}: {request.transcript[:40]}", source="app")
    except Exception as e:
        yield _sse("error", {"message": f"Couldn't start that in {app_name}: {e}"})
        return
    msg = (f"On it. I'm working in **{app_name}** now as a background job. You can follow it (and approve anything "
           f"that would change your {app_name}) in **Background jobs**, top right. I'll let you know when it's done.")
    for part in re.split(r"(\s+)", msg):
        yield _sse("token", {"text": part})
    hub.log_activity("app", question=request.transcript, tool="oculiz_ai", model=f"Agent · {app_name}", kind="app",
                     duration_ms=(time.perf_counter() - started) * 1000, extra={"job": job.get("id")})
    yield _sse("job", {"id": job.get("id"), "title": job.get("title")})
    yield _sse("done", {"full_text": msg})


@app.post("/api/query")
async def query(request: QueryRequest):
    """Route the query, then stream the chosen model's response back as SSE."""
    app_task = await _app_task(request)
    if app_task:
        return StreamingResponse(_stream_app_handoff(request, app_task[0]), media_type="text/event-stream")
    decision = await router_engine.route(request)
    log_id = logs.new_id()
    return StreamingResponse(_stream_answer(request, decision, log_id), media_type="text/event-stream")


async def _first_word_timeout(agen, tool: str, first_s: float = 10.0, gap_s: float = 30.0):
    """Give up on a model that hasn't said a word in 10 s (or goes silent
    mid-answer), so the chat moves on to the next AI instead of hanging."""
    it = agen.__aiter__()
    first = True
    while True:
        try:
            chunk = await asyncio.wait_for(it.__anext__(), timeout=first_s if first else gap_s)
        except StopAsyncIteration:
            return
        except asyncio.TimeoutError:
            try:
                await it.aclose()
            except Exception:
                pass
            raise ModelClientError(tool, "took too long to answer", is_retryable=True) from None
        first = False
        yield chunk


def _log_both(entry: RoutingLogEntry, request: QueryRequest, speaker=None) -> None:
    """Routing log (as before) + the human Activity log: when, the question,
    the files that came with it (kept in the Library) and the AI that answered."""
    logs.append(entry)
    try:
        files = []
        for fid in (getattr(request, "library_ids", None) or []):
            item = hub.lib_get(fid)
            if item:
                files.append(item)
        d = entry.decision
        hub.log_activity(
            "app", question=request.transcript, tool=d.tool if d else "", model=(d.model or "") if d else "",
            status={"executed": "answered", "error": "error", "routed": "routed"}.get(entry.status, entry.status),
            duration_ms=entry.latency_ms, files=files, kind="voice" if speaker else "chat", error=entry.error or "",
            extra={"expert": request.expert_id} if getattr(request, "expert_id", None) else None,
        )
    except Exception:
        pass


async def _stream_answer(request: QueryRequest, decision: RouteDecision, log_id: str, speaker=None):
    """Shared by /api/query and /api/voice/session: route -> stream tokens
    with quota-fallback -> log. If `speaker` (a voice.tts.SentenceSpeaker)
    is given, completed sentences are also spoken aloud as they stream.
    """
    started = time.perf_counter()
    # Oculiz AI: the model picker's choice, or Auto's pick for this question.
    if decision.tool == "oculiz_ai":
        from . import ai_models

        has_image = bool(request.attached_images_b64 or request.attached_image_b64 or decision.needs_image)
        await asyncio.to_thread(ai_models.refresh_status)
        if ai_models.is_model(decision.model):
            chosen = decision.model
            if has_image and not ai_models.MODELS[chosen]["vision"]:
                chosen = ai_models.for_image(chosen)
                decision = decision.model_copy(update={
                    "model": chosen,
                    "reason": f"{ai_models.label(decision.model)} can't see images, so {ai_models.label(chosen)} answered this one."})
            else:
                decision = decision.model_copy(update={"reason": f"You picked {ai_models.label(chosen)}."})
        elif ai_models.server_auto():
            decision = decision.model_copy(update={"model": "oculiz-ai", "reason": "Auto: the fastest strong model answers."})
        else:
            key, why = ai_models.auto_pick(request.transcript, has_image)
            decision = decision.model_copy(update={"model": key, "reason": "Auto: " + why})
    yield _sse("route", decision.model_dump())

    if request.dry_run:
        entry = RoutingLogEntry(
            id=log_id, timestamp=logs.now_iso(), transcript=request.transcript,
            context_types=[k for k, v in request.context.model_dump().items() if v],
            decision=decision, status="routed",
        )
        _log_both(entry, request, speaker)
        yield _sse("done", {})
        return

    if decision.requested_tool_unavailable and decision.tool not in decision.connected_tools:
        message = (
            'Ollama has no models pulled yet. Run "ollama pull mistral" (or any model) in a terminal, then try again.'
            if decision.tool == "ollama"
            else "No API key configured for the selected tool. Add one in Settings."
        )
        from . import edition

        if not edition.own_keys():
            message = edition.V1_SWITCH  # F51: v1 runs on Oculiz AI only
        entry = RoutingLogEntry(
            id=log_id, timestamp=logs.now_iso(), transcript=request.transcript,
            context_types=[k for k, v in request.context.model_dump().items() if v],
            decision=decision, status="error", error=message,
        )
        _log_both(entry, request, speaker)
        yield _sse("error", {"message": message})
        return

    if not decision.model:
        label = registry.TOOL_REGISTRY.get(decision.tool, {}).get("label", decision.tool)
        message = (
            f"{label} has no model to run. If this is Ollama, pull one first — "
            f"run \"ollama pull mistral\" (or any model) in a terminal, then try again."
            if decision.tool == "ollama"
            else f"{label} has no usable model configured."
        )
        entry = RoutingLogEntry(
            id=log_id, timestamp=logs.now_iso(), transcript=request.transcript,
            context_types=[k for k, v in request.context.model_dump().items() if v],
            decision=decision, status="error", error=message,
        )
        _log_both(entry, request, speaker)
        yield _sse("error", {"message": message})
        return

    try:
        from . import memory

        memory.learn_from(request.transcript)
    except Exception:
        pass
    messages = _history_messages(request.history) + [{"role": "user", "content": _compose_prompt(request)}]
    full_text = ""
    current_tool = decision.tool
    current_model = decision.model
    tried: set[str] = set()
    reset_estimates: dict[str, float] = {}  # tool -> retry_after_seconds
    vision_unsupported: set[str] = set()  # tools whose current model rejected an image this turn
    gemini_tried: set[str] = set()  # Gemini models already tried for this message
    transient_retries = 0  # same-tool retries for a non-quota transient error (e.g. a 503), not a fallback
    screen_caption: str | None = None  # filled in lazily, at most once, if a fallback tool needs it
    screen_caption_tried = False

    images: list[str] = []
    if request.attached_images_b64:
        # Live screen-share keyframes (already captured, possibly several).
        images = [img for img in request.attached_images_b64 if img]
    elif request.attached_image_b64:
        images = [request.attached_image_b64]
    elif decision.needs_image:
        from . import screen

        shot = await asyncio.to_thread(screen.capture_screenshot_b64)
        if shot:
            images = [shot]
        yield _sse("notice", {"message": (
            "Captured your current screen to answer this." if shot
            else "Couldn't capture your screen — answering from the request text alone."
        )})
    elif router_engine.needs_screen_capture(request.transcript):
        yield _sse("notice", {"message": (
            "This needs to see your screen, but none of your connected tools support images "
            "(Claude, GPT-4o, Gemini, or a vision-capable Ollama model can) — answering from text alone."
        )})

    while True:
        tried.add(current_tool)
        try:
            client = get_client(current_tool)
            tool_images = (
                images
                if current_tool in registry.VISION_CAPABLE_ORDER and current_tool not in vision_unsupported
                else None
            )
            first_chunk = True
            async for chunk in _first_word_timeout(client.complete(model=current_model, messages=messages, images_b64=tool_images),
                                                   current_tool):
                if first_chunk:
                    first_chunk = False
                    if current_tool == "oculiz_ai":
                        # Name the model that really answered (the server may have had to fall back).
                        actual = getattr(client, "answered_by", "") or ""
                        from . import ai_models

                        if actual != current_model:
                            note = (f"{ai_models.label(current_model)} was busy, so {ai_models.label(actual)} answered."
                                    if ai_models.is_model(actual) else decision.reason)
                            current_model = actual if ai_models.is_model(actual) else "oculiz-ai"
                            yield _sse("route", {**decision.model_dump(), "tool": current_tool, "model": current_model,
                                                 "reason": note})
                full_text += chunk
                if speaker:
                    speaker.push(chunk)
                yield _sse("token", {"text": chunk})
            if speaker:
                speaker.flush()
                # Wait for Oculiz to actually finish speaking before this
                # turn is considered "done" — TTS runs on its own
                # queue/thread, decoupled from this response, so without
                # this the caller starts listening again while Oculiz is
                # still talking, either picking up its own voice or just
                # missing the user's actual reply.
                #
                # But don't just block on that: race it against the mic —
                # if the user starts talking while Oculiz is still
                # speaking, stop immediately instead of finishing the
                # sentence out. The caller's next listen cycle (already
                # running back-to-back in conversation mode) then picks up
                # the rest of what they're saying, which is what makes
                # this feel like a real interruption instead of "wait your
                # turn." No dedicated echo cancellation is wired in, so
                # audio.monitor_for_speech uses a higher, sustained-only
                # threshold to avoid Oculiz's own voice (bleeding back
                # through the mic without headphones) triggering this.
                from .voice import audio as voice_audio
                from .voice import tts as voice_tts

                done_event = threading.Event()

                def _wait_then_signal() -> None:
                    voice_tts.wait_until_done()
                    done_event.set()

                wait_task = asyncio.create_task(asyncio.to_thread(_wait_then_signal))
                monitor_task = asyncio.create_task(
                    asyncio.to_thread(voice_audio.monitor_for_speech, done_event.is_set)
                )
                done, _pending = await asyncio.wait(
                    {wait_task, monitor_task}, return_when=asyncio.FIRST_COMPLETED
                )
                if monitor_task in done and monitor_task.result():
                    await asyncio.to_thread(voice_tts.interrupt)
                    await wait_task
                else:
                    await monitor_task
            latency_ms = (time.perf_counter() - started) * 1000
            final_decision = decision.model_copy(update={"tool": current_tool, "model": current_model})
            entry = RoutingLogEntry(
                id=log_id, timestamp=logs.now_iso(), transcript=request.transcript,
                context_types=[k for k, v in request.context.model_dump().items() if v],
                decision=final_decision, status="executed", latency_ms=latency_ms,
            )
            _log_both(entry, request, speaker)
            yield _sse("done", {"full_text": full_text})
            return
        except ModelClientError as e:
            if e.is_retryable and not full_text:
                try:  # remember it, so the next message doesn't wait on it again
                    from .companion import brain as _brain

                    _brain.note_busy(current_tool, current_model or "", e)
                except Exception:
                    pass
            if e.is_vision_unsupported and tool_images:
                # Don't just drop the screenshot and answer blind — try to
                # get a text description of it from another connected tool
                # that CAN see images first, and fold that into the prompt.
                # That's Oculiz doing its own screen-reading step so a
                # text-only fallback model still has real context to work
                # with, instead of nothing.
                vision_unsupported.add(current_tool)
                tried.discard(current_tool)  # let the retry-without-image attempt count fresh
                if screen_caption is None and not screen_caption_tried:
                    screen_caption_tried = True
                    yield _sse("notice", {"message": "Reading your screen before answering…"})
                    screen_caption = await _caption_screen_for_fallback(
                        images, request.transcript, decision.connected_tools, exclude_tool=current_tool
                    )
                    if screen_caption:
                        messages[0]["content"] += (
                            "\n\n[What's visible on the user's screen, described for you since "
                            f"you can't view images directly]\n{screen_caption}"
                        )
                base_message = str(e).split(": ", 1)[-1]
                suffix = (
                    " Answering using a description of your screen instead." if screen_caption
                    else " Answering from your words alone."
                )
                yield _sse("notice", {"message": base_message + suffix})
                continue

            if e.is_retryable and not e.is_quota_error and transient_retries < 2:
                # A transient provider-side blip (503 "overloaded") rather
                # than real capacity exhaustion — worth a couple of quick
                # retries on the SAME tool before downgrading to a
                # potentially much weaker fallback tool, since the outage is
                # often gone within a second or two.
                transient_retries += 1
                tried.discard(current_tool)
                await asyncio.sleep(1.5 * transient_retries)
                continue

            if not e.is_retryable:
                entry = RoutingLogEntry(
                    id=log_id, timestamp=logs.now_iso(), transcript=request.transcript,
                    context_types=[k for k, v in request.context.model_dump().items() if v],
                    decision=decision, status="error", error=str(e),
                )
                _log_both(entry, request, speaker)
                yield _sse("error", {"message": str(e)})
                return

            if e.retry_after_seconds is not None:
                reset_estimates[current_tool] = e.retry_after_seconds

            if current_tool == "gemini":
                # Same Google key, lighter model: Flash-Lite usually has room when Flash is busy.
                try:
                    from .companion import brain as _brain

                    lighter = next((g for g in _brain.GEMINI_LADDER
                                    if g != current_model and g not in gemini_tried and _brain._usable("gemini", g)), None)
                except Exception:
                    lighter = None
                gemini_tried.add(current_model or "")
                if lighter:
                    current_model = lighter
                    tried.discard("gemini")
                    yield _sse("route", {**decision.model_dump(), "tool": "gemini", "model": lighter,
                                          "source": "fallback", "reason": "Gemini Flash is busy, so Flash-Lite answers."})
                    continue
            next_tool = registry.next_fallback(tried, decision.connected_tools)
            current_label = registry.TOOL_REGISTRY[current_tool]["label"]
            if next_tool is None:
                message = (
                    f"Out of capacity on {current_label}." if e.is_quota_error
                    else f"{current_label} is temporarily unavailable."
                )
                if reset_estimates:
                    soonest_tool = min(reset_estimates, key=reset_estimates.get)
                    wait_str = _format_reset_time(reset_estimates[soonest_tool])
                    message = (
                        f"All connected AI tools are at capacity right now. Closest reset: "
                        f"{registry.TOOL_REGISTRY[soonest_tool]['label']} around {wait_str}."
                    )
                elif not reset_estimates and e.is_quota_error:
                    message = "All connected AI tools are at capacity right now. Please try again shortly."
                from . import edition

                if not edition.own_keys():
                    message = edition.busy_message(str(getattr(e, "detail", "") or e))  # F51: Oculiz AI only
                entry = RoutingLogEntry(
                    id=log_id, timestamp=logs.now_iso(), transcript=request.transcript,
                    context_types=[k for k, v in request.context.model_dump().items() if v],
                    decision=decision, status="error", error=message,
                )
                _log_both(entry, request, speaker)
                yield _sse("error", {"message": message})
                return

            next_label = registry.TOOL_REGISTRY[next_tool]["label"]
            why = "hit its rate limit" if e.is_quota_error else "was temporarily unavailable"
            yield _sse("notice", {"message": f"{current_label} is busy right now, so {next_label} is answering."})
            current_tool = next_tool
            current_model = registry.TOOL_REGISTRY[next_tool]["best_model"]
            yield _sse("route", {**decision.model_dump(), "tool": current_tool, "model": current_model,
                                  "source": "fallback", "reason": f"Rerouted after {current_label} {why}."})


@app.post("/api/voice/session")
async def voice_session(request: VoiceSessionRequest):
    """Record from the mic (push-to-talk, silence-terminated), transcribe
    locally, then run the exact same routing/streaming pipeline as a typed
    query — plus speak the response aloud as it streams. No wake word, no
    background listening: this only runs when explicitly triggered (hotkey
    or the mic button).
    """
    from .voice import audio as voice_audio
    from .voice import stt as voice_stt
    from .voice import tts as voice_tts

    log_id = logs.new_id()

    async def event_stream():
        yield _sse("listening", {})
        recorded = await asyncio.to_thread(voice_audio.record_until_silence)
        if recorded.size == 0:
            yield _sse("error", {"message": "Didn't catch any speech — try again and speak right after the tone."})
            return

        yield _sse("transcribing", {})
        transcript = await asyncio.to_thread(voice_stt.transcribe, recorded)
        if not transcript:
            yield _sse("error", {"message": "Couldn't make out any words in that — try again."})
            return

        yield _sse("transcript", {"text": transcript})

        query_request = QueryRequest(
            transcript=transcript,
            context=request.context,
            user_override_tool=request.user_override_tool,
            user_override_model=request.user_override_model,
            attached_image_b64=request.attached_image_b64,
            history=request.history,
        )
        decision = await router_engine.route(query_request, fast=True)
        voice_tts.stop_pending()
        # Voice replies off (the default): the answer only streams onto the screen
        speaker = voice_tts.SentenceSpeaker() if app_settings.load().get("companion_voice_replies", False) \
            else voice_tts.SilentSpeaker()
        async for event in _stream_answer(query_request, decision, log_id, speaker=speaker):
            yield event

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/api/conversations")
def list_conversations() -> list[dict]:
    return conversations.list_all()


@app.post("/api/conversations")
def create_conversation() -> dict:
    return conversations.create()


@app.get("/api/conversations/search")
def search_conversations(q: str = "") -> list[dict]:
    return conversations.search(q)


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> dict:
    doc = conversations.get(conversation_id)
    if doc is None:
        raise HTTPException(404, "Conversation not found")
    return doc


@app.put("/api/conversations/{conversation_id}")
def save_conversation(conversation_id: str, body: ConversationSaveRequest) -> dict:
    return conversations.save(
        conversation_id,
        [m.model_dump() for m in body.messages],
        title=body.title,
    )


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str) -> dict:
    conversations.delete(conversation_id)
    return {"ok": True}


async def _caption_screen_for_fallback(
    images: list[str], transcript: str, connected_tools: list[str], exclude_tool: str
) -> str | None:
    """Called when the tool about to answer can't view images. Rather than
    just dropping the screenshot and answering blind, ask whichever OTHER
    connected vision-capable tool is available to describe it in words
    first — Oculiz doing its own screen-reading step so a text-only tool
    still gets real context instead of nothing. Only the most recent frame
    is captioned (the "ask-moment" one), matching what the live overlay
    already treats as the one that matters. Returns None if no other
    vision-capable tool is connected to ask, or if the captioning call
    itself fails (e.g. that tool is also out of quota) — the caller then
    just answers blind, same as before this existed.
    """
    if not images:
        return None
    candidates = [t for t in registry.VISION_CAPABLE_ORDER if t != exclude_tool and t in connected_tools]
    if not candidates:
        return None
    vision_tool = candidates[0]
    try:
        vision_model = await registry.vision_model_for(vision_tool)
        client = get_client(vision_tool)
        caption_prompt = (
            "Describe exactly what is visible on this screen in concrete, specific detail — "
            "visible text, UI elements, what app or content is shown — so someone who cannot "
            "see the image can still answer this question about it:\n" + transcript
        )
        caption = ""
        async for chunk in client.complete(
            model=vision_model,
            messages=[{"role": "user", "content": caption_prompt}],
            images_b64=[images[-1]],
        ):
            caption += chunk
        return caption.strip() or None
    except Exception:
        return None


def _history_messages(history) -> list[dict]:
    """Prior conversation turns as chat messages for the provider clients.
    Providers need the first turn to be the user's, and consecutive
    same-role turns are merged (Claude would merge them itself; Gemini
    won't). Blank turns are dropped."""
    out: list[dict] = []
    for m in history or []:
        text = (m.text or "").strip()
        if not text:
            continue
        if not out and m.role != "user":
            continue
        if out and out[-1]["role"] == m.role:
            out[-1]["content"] += "\n\n" + text
        else:
            out.append({"role": m.role, "content": text})
    return out


def _compose_prompt(request: QueryRequest) -> str:
    parts = []
    expert = hub.expert_prompt(getattr(request, "expert_id", None) or "")
    if expert:
        parts.append(expert + "\n")
    # What the user let Oculiz remember, and (for writing) how they write.
    try:
        from . import memory

        mem = memory.prompt_block()
        if mem:
            parts.append(mem + "\n")
        style = memory.style_block(request.transcript, getattr(request, "expert_id", None) or "")
        if style:
            parts.append(style + "\n")
    except Exception:
        pass
    project = hub.project_context(getattr(request, "project_id", None) or "")
    if project:
        parts.append(project + "\n\n[The user's message]")
    labels = request.image_labels or []
    if request.attached_images_b64 and labels:
        # Live screen-share: tell the model these are screenshots of the
        # user's screen and, when there's more than one, which is which and
        # in what order — so "combine the sheet with the slide" resolves.
        if len(labels) == 1:
            parts.append(
                "You are looking at a screenshot of the user's screen (labelled "
                f"'{labels[0]}'). Answer their spoken request using what is visible on it."
            )
        else:
            listing = "; ".join(f"image {i + 1} = {lbl}" for i, lbl in enumerate(labels))
            parts.append(
                "You are looking at several screenshots of the user's screen, in order "
                f"({listing}). They may be from different apps or moments. Use whichever "
                "are relevant to answer their spoken request, combining them if needed."
            )
    elif request.attached_images_b64 and len(request.attached_images_b64) > 1:
        parts.append(f"You are looking at {len(request.attached_images_b64)} images the user shared (pictures they "
                     "uploaded, or the pages of a scanned document), in order. Answer their request using them.")
    elif request.attached_images_b64 or request.attached_image_b64:
        parts.append("You are looking at an image the user shared. Answer their request using it.")

    parts.append(request.transcript)
    ctx = request.context
    if ctx.app:
        parts.append(f"\n[Active app: {ctx.app}]")
    if ctx.window_title:
        parts.append(f"[Window: {ctx.window_title}]")
    if ctx.pasted_text:
        parts.append(f"\n[Pasted context]\n{ctx.pasted_text}")
    if ctx.url:
        parts.append(f"[Browser URL: {ctx.url}]")
    return "\n".join(parts)


def _format_reset_time(retry_after_seconds: float) -> str:
    from datetime import datetime, timedelta

    reset_at = datetime.now() + timedelta(seconds=retry_after_seconds)
    return reset_at.strftime("%I:%M %p").lstrip("0")


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.get("/api/logs")
def get_logs(limit: int = 50) -> list[dict]:
    return logs.read_recent(limit)


@app.post("/api/logs/{log_id}/feedback")
def set_feedback(log_id: str, feedback: str) -> dict:
    # Simple append-only log: MVP just records a feedback event, no rewrite.
    entry = RoutingLogEntry(
        id=logs.new_id(), timestamp=logs.now_iso(), transcript=f"[feedback for {log_id}]",
        decision=router_engine.RouteDecision(
            tool="claude", model="-", reason="feedback event", source="fallback", connected_tools=[]
        ),
        status="routed", feedback=feedback if feedback in ("helpful", "not_helpful") else None,
    )
    logs.append(entry)
    return {"ok": True}


app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

# T1: the launch token on /api/ and the Host check, outermost (added last), so
# nothing else sees a request first; `token=` never reaches a log.
from . import security  # noqa: E402

app.add_middleware(security.ApiGuard)
security.install_log_scrub()  # and again on the first request, once uvicorn has set up its handlers
security.write_token_file()  # source mode only (OCULIZ_EXTERNAL_BACKEND=1)
security.write_settings_key_file()  # phase 8: the Settings window's key, source mode only
