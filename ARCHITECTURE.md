# Oculiz — Architecture Audit

Audit date: 2026-09-22. Produced by reading the actual code (backend/, frontend/,
src-tauri/) end to end — nothing here is inferred from filenames or assumed.
This is Phase 1 (audit) only. No implementation code has been changed as
part of producing this document.

## 1. System shape

```
┌─────────────────────────────────────────────────────────────┐
│ Tauri shell (Rust, src-tauri/src/main.rs)                    │
│  - spawns the Python backend as a sidecar child process       │
│  - owns 3 webviews: "main", "overlay", "quickpanel"           │
│  - owns the global hotkey (toggles "quickpanel")               │
│  - owns window geometry (float/widget mode, overlay position) │
└───────────────┬─────────────────────────────────────────────┘
                │ spawns, waits for port 7842, points webviews at it
                ▼
┌─────────────────────────────────────────────────────────────┐
│ Python backend (FastAPI, backend/main.py, port 7842)          │
│  - serves frontend/ as static files                            │
│  - /api/query, /api/live/turn, /api/voice/session (SSE)        │
│  - router.py: picks a connected AI tool + model                │
│  - clients/: one streaming .complete() per provider            │
│  - live.py: change-detected screenshot keyframing               │
│  - voice/: audio capture, faster-whisper STT, pyttsx3/say TTS   │
│  - oauth_engine.py + oauth_registry.py: OAuth plumbing for      │
│    9 "Connect Apps" providers (auth only — see §7)              │
│  - conversations.py / logs.py: local JSON/JSONL persistence     │
└───────────────┬─────────────────────────────────────────────┘
                │ HTTP + SSE over 127.0.0.1:7842
                ▼
┌─────────────────────────────────────────────────────────────┐
│ Frontend (frontend/, vanilla JS, no bundler, no framework)     │
│  - index.html + app.js (~1750 lines, one IIFE) — main window   │
│  - overlay.html/js — ambient top-bar while screen-sharing       │
│  - quickpanel.html/js — the hotkey-triggered mini panel         │
└─────────────────────────────────────────────────────────────┘
```

Three separate Tauri webviews, three separate small JS files — no shared
frontend state between them. Each polls or POSTs to the same backend.

## 2. Frontend architecture

- **No build step.** Plain `<script>` tags, ES2020+ syntax, one IIFE per
  file (`(function(){"use strict"; ...})()`). No React/Vue/bundler/npm.
- **State**: module-scope `let`/`const` variables inside the IIFE
  (`capabilities`, `attachments`, `conversationActive`, `liveActive`, ...).
  No store, no reactivity system — every state change is a direct DOM write
  right next to the assignment.
- **`els` object** (app.js:19): a flat map of `document.querySelector`
  results, built once at load. Every handler reads/writes through it.
- **Three windows, three files**: `app.js` (main chat + settings + the
  floating "widget" mode), `overlay.js` (ambient status bar, polls
  `/api/voice/status` every 300ms), `quickpanel.js` (the hotkey panel: its
  own composer, its own conversation loop, its own SSE parsing — duplicated
  from `app.js` rather than shared).
- **Cache-busting**: `index.html` references `app.js?v=N` /
  `style.css?v=N`; the Tauri shell also appends a per-launch nonce to the
  window URL, because WebView2 caches aggressively (documented in
  `main.rs`).

## 3. Backend architecture

- **FastAPI app**, single process, single port (7842), serves both the API
  and the static frontend (`backend/main.py`).
- **No ORM, no database.** Persistence is plain files under a per-user data
  dir (`backend/paths.py::data_dir()` — `%APPDATA%\com.oculiz.desktop\` on
  Windows, resolved from `OCULIZ_DATA_DIR` set by the Rust shell):
  - `settings.json` — voice choice/rate, hotkey binding (shared with Rust)
  - `routing_log.jsonl` — one line per routed query (see §12)
  - `conversations/<id>.json` — one file per chat thread
  - `accounts.db` (referenced by `account.py`, not read in this pass)
- **Secrets**: `keyring` (OS credential store — Windows Credential
  Manager / macOS Keychain), three separate service namespaces:
  `"oculiz"` (AI provider keys, `config.py`), `"oculiz_apps"` (Connect-Apps
  OAuth client secrets + tokens, `app_credentials.py` /
  `oauth_engine.py`). No plaintext secrets on disk anywhere in this
  codebase.
- **Global mutable state** is a handful of module-level dicts/locks in
  `main.py` (`_voice_status`, `_float_stop_pending`, `_live_abort`), each
  guarded by its own `threading.Lock`. Fine at the current scale (single
  desktop user, single process) but ad hoc — no unified state container.

## 4. Provider / router architecture (current state vs. what's being asked for)

**What exists** (`backend/clients/`, `backend/capability_registry.py`,
`backend/router.py`):

- A clean `ModelClient` ABC (`clients/base.py`): one async streaming
  `.complete(model, messages, system, image_b64, images_b64)` per
  provider. 8 providers implemented: Claude, OpenAI (gpt4o), Perplexity,
  Gemini, Mistral, DeepSeek, Ollama (local), OpenRouter. Adding a 9th is
  "write a client class + one registry line" — the abstraction the spec
  asks for already exists at this layer.
- `TOOL_REGISTRY` (`capability_registry.py`): per-tool label, one-line
  "strengths" string, `cheapest_model`/`best_model`/`models` list,
  `requires_key`. Ollama and OpenRouter refresh their model list live
  (pulled models / OpenRouter's catalogue) rather than hardcoding it.
- **Two-tier routing** (`router.py::route()`):
  1. *LLM router* — when 2+ tools are connected and it's not a voice
     "fast" turn, a cheap connected model (Haiku, gpt-4o-mini, etc.) is
     asked to classify the request and return `{tool, model, reason,
     chain}` as JSON. `chain` exists in the schema but nothing downstream
     reads or executes it (see §4's gap list).
  2. *Rule-based router* — ~10 ordered regex rules (research → Perplexity,
     code → GPT-4o, "run locally" → Ollama, long-context → Gemini, math →
     Claude, ...). Always available, zero-cost, zero-dependency; the
     fallback when no router-capable key exists, and the only path in a
     one-tool-connected setup (skipped intentionally to save a round trip).
- **Fallback on failure** (`main.py::_stream_answer`, the `while True`
  retry loop): a `ModelClientError` distinguishes `is_quota_error` /
  `is_retryable` / `is_vision_unsupported`. Quota/retryable errors walk
  `FALLBACK_ORDER` to the next connected tool and tell the user in plain
  language ("Out of Claude capacity — rerouting to GPT-4o"). Non-retryable
  errors surface once, in plain language, with the raw provider detail
  available (not hidden, but not the primary message either).
- Vision routing is a real, separate decision: if the request needs an
  image (explicit attachment, live screen-share frame, or wording like
  "what's on my screen") and the chosen tool can't see images, the router
  re-picks from `VISION_CAPABLE_ORDER`. If the tool that ends up answering
  *still* can't see images (e.g. quota fallback landed on a non-vision
  Ollama model), `main.py::_caption_screen_for_fallback` asks a *different*
  connected vision-capable tool to describe the screenshot in words first,
  so a text-only model still gets real context instead of nothing — this
  is the one place genuine cross-model context-passing already exists.

**What the spec asks for that does not exist yet:**

- No capability *dimensions* beyond `supports_vision` and a free-text
  "strengths" string — no context-window size, no cost-per-token, no
  measured latency, no tool-calling/structured-output/audio-capability
  flags per model.
- No cost-aware or latency-aware selection. The router picks a *tier*
  (cheap/mid/best) by keyword match or LLM judgment, never by an actual
  cost/latency number, and never enforces a budget.
- No "try fast model, escalate on low confidence" logic — `chain` is
  parsed but never executed.
- No **telemetry** beyond what's already in `RoutingLogEntry` (§12): no
  time-to-first-token, no token counts, no estimated cost, no fallback-used
  flag, no retry count, no cancellation tracking.
- The routing log stores the **raw transcript** in plaintext
  (`logs.py::append` / `RoutingLogEntry.transcript`) — this is a real gap
  against the spec's "do not log sensitive content by default" requirement
  (§4 / §22 of the request). Flagged here, not yet changed.

## 5. Screen context pipeline

Two genuinely different code paths, not one:

- **One-shot** (`backend/screen.py`): `ImageGrab.grab()` of the whole
  primary screen, resized to Claude's documented ideal long edge (1568px),
  JPEG quality 82. Used for a typed query that mentions the screen. macOS
  gets a `CGPreflightScreenCaptureAccess` permission check first (never
  silently returns a wallpaper image and reports success).
- **Live session** (`backend/live.py`): a background thread samples the
  screen every ~1.1s, keeps a frame only when a 256-bit average-hash of a
  16×16 thumbnail differs enough from the last one (scroll, tab switch,
  app switch) — steady state costs almost nothing. Up to 5 recent keyframes
  ring-buffered with a foreground-window-title label and timestamp. At the
  moment the user actually asks something, a fresh full-res frame is
  grabbed (`capture_now`); whether older keyframes are *also* sent depends
  on whether the transcript's own wording implies multi-screen context
  ("compare", "earlier", "the other tab", ...) — capped at 2 extras.
  Nothing is retained once the session stops (`stop()` clears the buffer).

**What this is**: a real, well-engineered *screenshot* context engine.
**What it is not**: the spec's broader "context engine" (§7) — there is no
selected-text extraction, no clipboard read, no browser URL/tab detection,
no document-structure read (cell/formula, slide text, email thread). The
only signal about *what app* the user is in is the OS foreground-window
title string (`live.py::_active_window_title` — `user32.GetForegroundWindow`
on Windows, `lsappinfo` on macOS). There is no per-app adapter of any kind.

## 6. Voice pipeline

- **Capture** (`backend/voice/audio.py`): `record_until_silence()` —
  blocking, RMS-energy VAD on 100ms chunks (`SILENCE_RMS_THRESHOLD=0.012`,
  `SILENCE_MS_TO_STOP=1100`), 25s hard cap. No streaming/partial capture —
  the whole utterance is buffered in memory, then handed to STT as one array.
- **STT** (`backend/voice/stt.py`): faster-whisper `"base"` model, CPU,
  int8, `language="en"`, `vad_filter=True`. **Not streaming** — transcribes
  the complete utterance in one blocking call after recording ends. This is
  a real, measurable latency source: nothing happens between "user stops
  talking" and "transcript exists" except this one call.
- **TTS** (`backend/voice/tts.py`): platform-branched at import time.
  Windows: `pyttsx3`/SAPI5 with per-utterance COM apartment cycling (a
  real, hard-won fix earlier in this project — reusing one COM apartment
  silently stopped speaking after the first utterance). macOS: shells out
  to `/usr/bin/say` per sentence, `-v` always pinned (unset voice resolves
  non-deterministically call-to-call). Both expose `speak()` (queues one
  sentence), `interrupt()` (stops the current utterance and drops the
  queue), `wait_until_done()` (blocks until the queue drains).
- **Barge-in interruption**: implemented in `main.py::_stream_answer` — 
  after the answer streams, it races "TTS finishes naturally"
  (`wait_until_done`) against "user starts talking"
  (`audio.py::monitor_for_speech`, a higher/sustained RMS threshold than
  normal VAD, since there's no acoustic echo cancellation to tell the
  user's voice apart from Oculiz's own voice bleeding back through the
  mic). Whichever finishes first wins; on interruption, TTS stops
  immediately and the turn ends so the next listen cycle picks up the rest
  of what the user is saying.
- **Turn loop** (`main.py::/api/live/turn`, mirrored independently in
  `app.js::runConversationTurn` / `quickpanel.js`): listen → transcribe →
  route → stream+speak → (race TTS-vs-interruption) → loop. Every stage is
  sequential and blocking end-to-end; nothing overlaps.
- **State machine**: `listening` / `transcribing` / `thinking` /
  `answering` (SSE event names) is what the frontend actually switches on
  today (`setVoiceState` in app.js, `data-state` attribute in overlay.html)
  — not the fuller `idle/listening/processing/thinking/speaking/
  interrupted/error` set the spec describes. `interrupted` and a distinct
  `error` ring-state aren't first-class visual states yet, though the SSE
  `error` event exists and is handled as text.

**No voice-provider abstraction.** TTS is platform-branched, not
provider-abstracted (no interface a future ElevenLabs/Azure voice client
would implement) — noted in `tts.py`'s own docstring as "Phase 1... 
ElevenLabs is a later, explicitly-optional upgrade, not built."

## 7. Connect Apps / OAuth (auth exists; connectors do not)

- `backend/oauth_registry.py`: a declarative table of 9 real OAuth 2.0
  providers — Google Workspace (Gmail/Calendar/Drive/Docs/Sheets/Slides
  scopes), Microsoft 365 (Outlook/Excel/Word/PowerPoint/OneDrive/Teams/
  To Do), Power BI, Slack, MS Teams, Notion, Dropbox, Box, Asana, Canva.
  Real endpoints, real scopes, BYOK client credentials (same pattern as AI
  provider keys) since each needs the user's own registered developer app.
- `backend/oauth_engine.py`: a genuinely complete, provider-agnostic
  Authorization-Code+PKCE engine — loopback redirect URI (the correct
  pattern for installed desktop apps), state/PKCE verifier tracked
  in-memory per pending flow, token exchange, refresh-token rotation,
  Apple's JWT-based client-secret special case. This is solid,
  production-shaped code.
- **What's missing**: nothing calls these providers' actual data APIs.
  There is no code anywhere that uses a stored Gmail token to list
  messages, no code that reads an Excel/Word document via Microsoft Graph,
  no `get_context()`/`get_selection()`/`perform_action()` of any kind.
  `/api/apps/{id}/connect` + `/callback` get you a stored, refreshable
  token and nothing else. This is exactly the gap the spec's §8/§9
  (`Connector` interface: `authenticate / get_context / get_selection /
  perform_action / capabilities / disconnect`) describes — and it's a
  clean, well-scoped next phase precisely *because* the OAuth plumbing
  underneath it is already solid.

## 8. Hotkey / window management (Tauri shell)

- **Hotkey**: customizable (Settings → Shortcuts), stored as a string like
  `"Ctrl+Shift+KeyO"` in `settings.json`, parsed via a small
  `parse_shortcut`/`code_from_spec` pair in `main.rs` that mirrors the DOM
  `KeyboardEvent.code` spelling exactly (so the JS capture UI and the Rust
  parser never need a separate mapping table). Registration failure is
  non-fatal (logged, app still starts) as of this session's crash fix.
- **Windows**: `main` (normal chat window), `overlay` (ambient top bar,
  shown only while screen-sharing), `quickpanel` (the hotkey-triggered
  panel) — three separate `WebviewWindowBuilder`s, no shared JS runtime
  between them.
- **Quickpanel UX**: fixed-size window; a CSS-only collapsed
  ("just the glowing logo")/expanded (composer+mic+tool picker) toggle
  driven by mouse-enter/leave and a 10s idle timer (`quickpanel.js`) — the
  OS window itself never resizes, avoiding a round-trip-per-hover.
- **Float/widget mode**: `set_float_mode` shrinks the main window to a
  small always-on-top corner widget and restores it later, including
  macOS-fullscreen-aware restore (saves/replays the pre-float frame).
- **App detection**: `user32.GetForegroundWindow` + `GetWindowText`
  (Windows) / `lsappinfo` (macOS) — a window *title string* only. No
  process-name detection, no structured "this is Excel vs this is
  Notepad" classification beyond string-matching the title, and nothing
  today does that matching — the title is only ever shown to the user as
  a label ("2s ago: Excel"), never parsed to change app behavior.

## 9. Packaging / build

- **Windows**: `build_exe.ps1` — PyInstaller `--onefile` freeze of
  `backend/` → staged as the Tauri sidecar binary
  (`src-tauri/binaries/oculiz-backend-<target-triple>.exe`) → `cargo tauri
  build` → NSIS installer + MSI (both, since `tauri.conf.json`'s
  `bundle.targets` is `"all"`).
- **macOS**: `build_mac.sh` — same shape (PyInstaller onefile → staged
  sidecar → `cargo tauri build --bundles app,dmg`), plus a local
  self-signed dev certificate script (`scripts/make_dev_cert.sh`) so
  Screen Recording/Microphone TCC grants survive rebuilds (ad-hoc signing
  changes the app's identity — and therefore its permission grants — on
  every single build otherwise).
- Both scripts are real and were verified this session (Windows build
  confirmed working end-to-end; macOS build has not been run — no Mac
  available in this environment, see the earlier rebrand conversation).

## 10. What's implemented vs. partial vs. missing — mapped to your spec

| Spec section | State |
|---|---|
| §3 Router — unified provider interface | **Implemented.** 8 providers, one `.complete()` shape. |
| §3 Router — capability-aware selection (cost/latency/context-window) | **Missing.** Selection is keyword/LLM-judgment based, not metric-based. |
| §3 Fallback logic | **Implemented.** Quota/retryable errors walk a fallback order automatically. |
| §3 "try fast, escalate on low confidence" | **Missing.** `chain` field exists in the schema, unused. |
| §4 Router observability/telemetry | **Partial.** Basic fields logged (latency, status, feedback); no TTFT, tokens, cost, fallback-used, retry count. Raw transcript logged in plaintext (privacy gap). |
| §5 Latency — parallel context capture, streaming, etc. | **Partial.** Responses stream token-by-token already. Voice turn stages are fully sequential (no instrumentation exists yet to say where the time actually goes — that's the first real task). |
| §6 Voice — states, interruption, turn-taking | **Mostly implemented.** Barge-in interruption, turn-taking wait-for-TTS, and a working (if narrower) state model all exist and were built this session. STT is not streaming (whole-utterance blocking call). |
| §6 Voice provider abstraction | **Missing.** TTS is platform-branched, not provider-abstracted. |
| §7 Screen context engine | **Partial.** Sophisticated screenshot/keyframe pipeline exists; no selected-text/clipboard/URL/document-structure signals, no relevance ranking beyond "does the wording imply more than one frame." |
| §8/§9 App integration framework / connectors | **Auth only.** OAuth engine + 9 registered providers are solid; zero `get_context`/`perform_action` connector code exists yet. |
| §10 Dynamic home suggestions | **Missing.** Starter chips are a static hardcoded list in `index.html`. |
| §11 Personalization engine | **Missing.** No preference/workflow learning of any kind. |
| §12 Cross-model context object | **Partial.** `_caption_screen_for_fallback` is one real, working instance of cross-model context passing (vision model describes a screenshot in words for a text-only fallback model). No general `OculizContext` object — context is passed as ad hoc function parameters. |
| §13 File sharing | **Partial.** Image + pasted-text attachments work in the composer (`app.js::attachments`). No PDF/DOCX/XLSX/PPTX/CSV local extraction. |
| §14 Prompt engineering layer | **Partial.** `main.py::_compose_prompt` assembles context into a prompt; it's a fixed template, not a structured objective/constraints/output builder. |
| §15 Model selection UX | **Implemented** (Auto by default, manual tool+model override dropdowns exist) but no Fast/Best/Cheap/Reasoning/Creative/Vision/Local presets — only per-provider model pickers. |
| §16 Streaming | **Implemented** for text. Voice TTS streams per-sentence already. |
| §17 Error handling | **Implemented.** Plain-language errors with automatic reroute; raw provider detail is included in the message rather than hidden behind a separate "Details" disclosure. |
| §18 Cost control | **Missing.** No cost estimation or budget enforcement anywhere. |
| §22 Security/privacy basics | **Mostly good.** No hardcoded secrets, OS-keychain storage throughout, no plaintext credential files. Two real gaps: routing log stores raw transcripts (see §4 above), and there is no documented data-retention/consent story yet (no PRIVACY.md). |

## 11. Known/likely latency bottlenecks (from reading the code — not yet measured)

Per your instruction to instrument before optimizing, these are
**hypotheses**, not a performance report:

1. Voice turn is fully sequential: record (blocks until silence) → STT
   (blocks, whole-utterance) → route (LLM router call, when applicable,
   is a full extra network round trip before the real answer starts) →
   stream answer → wait-for-TTS-or-interrupt. Nothing overlaps.
2. `router.route()` calls `registry.openrouter_catalogue()` synchronously
   in the hot path whenever OpenRouter is connected, on every single
   request — cached after the first call within a process lifetime, but
   the first request in any session pays a live fetch of "hundreds of
   models."
3. STT model load (`voice/stt.py::_get_model`) is lazy on first use —
   `main.py` does warm it in a background thread at startup
   (`_preload_voice_pipeline`), so this is likely already mitigated, but
   worth confirming with real numbers.
4. The quickpanel/overlay/main windows are all separate WebviewWindows
   pointed at server-rendered HTML over HTTP (not `tauri://` asset
   protocol) — each carries its own WebView2 process and its own
   cache-busted fetch of index.html/app.js/style.css on every window
   *creation* (not every show/hide, since windows are created once at
   startup and just shown/hidden after).

## 12. Files inventory (for reference)

```
backend/
  main.py                 FastAPI app, all HTTP/SSE routes, _stream_answer
  router.py                Two-tier routing (LLM + rule-based), fallback selection
  capability_registry.py   TOOL_REGISTRY, connection status, live Ollama/OpenRouter lookups
  models.py                 Pydantic request/response schemas
  config.py                 AI provider key storage (keyring, service "oculiz")
  app_credentials.py        Connect-Apps OAuth client_id/secret storage (keyring, "oculiz_apps")
  oauth_engine.py            Generic OAuth2 + PKCE flow engine
  oauth_registry.py          Declarative table of 9 app connectors + 2 identity providers
  account.py / auth_flow.py  Local email/password + Google/Apple sign-in
  live.py                    Change-detected screenshot keyframing for live screen-share
  screen.py                  One-shot screenshot capture + macOS permission preflight
  conversations.py           Per-conversation JSON persistence
  logs.py                    Routing-decision JSONL log
  paths.py / settings.py     Data-dir resolution, small settings.json
  clients/
    base.py                  ModelClient ABC + ModelClientError
    claude_client.py, openai_client.py, gemini_client.py, mistral_client.py,
    deepseek_client.py, perplexity_client.py, ollama_client.py,
    openrouter_client.py     One per provider
  voice/
    audio.py                 Mic capture, silence VAD, interruption monitor
    stt.py                   faster-whisper transcription
    tts.py                   pyttsx3 (Windows) / say (macOS) TTS, interrupt/queue

frontend/
  index.html / app.js / style.css   Main window (chat, settings, floating widget)
  overlay.html / overlay.js          Ambient top bar during screen-share
  quickpanel.html / quickpanel.js    Hotkey-triggered mini panel
  assets/                             logo-ring.png (unchanged), wordmark.png, fonts/

src-tauri/
  src/main.rs               Sidecar spawn/lifecycle, 3 windows, hotkey, float mode
  Cargo.toml / tauri.conf.json / capabilities/default.json / Info.plist
  binaries/, icons/

Root:
  build_exe.ps1 / build_mac.sh   Platform build scripts
  run.ps1 / run.sh                 Dev-mode launchers
  requirements.txt / requirements-dev.txt
  tests/                            pytest suite (macOS TTS/window-title branches, OpenRouter parsing, config keys)
```
