# Oculiz — Router Engine + Desktop Shell (Step 1)

This is the first build increment of Oculiz: the **automatic intelligent AI
tool and model selector** described in `Operon_Engineering_Spec.pdf`
(Section 04, "The Router Engine") and `Operon_Final_Product_PRD.pdf`
(Sections 10.6–10.9, 13). Everything here runs locally on this PC. No
Oculiz server exists or is contacted — the only network calls are direct,
from this machine to whichever AI tool (Claude / GPT-4o / Perplexity /
Gemini / Mistral / DeepSeek / your local Ollama) gets picked, using your
own API keys — or, for Ollama, no key at all.

## What's built

- **On-screen companion** (Windows; `backend/companion/`, `src-tauri/src/companion.rs`,
  `frontend/companion.*`) — hold Ctrl+O and talk: Oculiz looks at your
  screen, answers out loud and draws on the exact controls it means, or
  guides you click by click. Double-tap Ctrl to type instead; hold
  Ctrl+Win to dictate into any app. Longer work goes to **background jobs**
  (`backend/agents/`). Design notes: [docs/COMPANION.md](docs/COMPANION.md).
- **Router engine** (`backend/router.py`) — given a request (+ optional
  screen/app context), decides which connected AI tool + model should
  handle it, and why. Two tiers:
  - **LLM router**: uses a cheap model (Claude Haiku or GPT-4o-mini,
    whichever you've connected) to classify the request, per the spec's
    routing prompt.
  - **Rule-based router**: deterministic keyword rules matching the routing
    table in the spec (research → Perplexity, code → GPT-4o, writing/
    reasoning → Claude, very-long-context → Gemini, etc). This is the
    always-available fallback and lets you exercise the whole thing with
    zero API keys.
  - Manual override is supported (dropdowns in the UI), same as the spec's
    Decision 05.
- **OpenRouter — one key, hundreds of models** (`backend/clients/openrouter_client.py`)
  — a single key reaches every major lab's models through one
  OpenAI-compatible endpoint, instead of a separate account and prepaid
  balance per provider. Oculiz fetches the live catalogue (446 models at
  time of writing) and, crucially for a screen-first app, **14 of them are
  free *and* accept images** — so "what's on my screen?" can be answered at
  zero cost, which no local model small enough for an 8GB machine does well.
  The routing prompt only ever sees a short shortlist of those models (a
  free text one, a free vision one, and the strongest paid ones); the full
  catalogue is in the manual model dropdown, grouped by free/paid and
  whether it can read images.
- **Capability registry** (`backend/capability_registry.py`) — tracks which
  tools are actually connected (have a key) so the router never routes to
  something you haven't set up.
- **Unified model client** (`backend/clients/`) — one `.complete()`
  streaming interface implemented per provider: Claude, OpenAI, Perplexity
  and Mistral and DeepSeek (all OpenAI-compatible APIs), Gemini, and
  **Ollama** — a local model runtime, not a cloud API. If you have Ollama
  installed (free, ollama.com) with any model pulled (Mistral, DeepSeek-R1,
  Llama, Qwen, Phi, Gemma, ...), Oculiz detects it automatically and can
  route to it with **zero API key, zero account, zero cost** — the only
  "connect any AI tool without an API key" option that's actually real
  (see "Connecting AI tools" below for why the others can't work that way).
- **Key storage** (`backend/config.py`) — keys go into Windows Credential
  Manager via `keyring`, never written to disk in plain text, never sent
  anywhere but the provider they belong to.
- **Routing decision log** (`backend/logs.py`) — every routed query is
  recorded locally to `data/routing_log.jsonl` (request, chosen route,
  reason, latency, outcome, feedback) per PRD Section 13.3. Viewable from
  the UI's "Show logs" panel.
- **UI** (`frontend/`) — a proper two-view app, not a single scrolling page:
  - **Chat**: an actual conversation thread (message bubbles, not a
    one-shot composer+result). The whole thread is sent with every turn,
    so the model has the conversation's context, not just the latest
    message (Gemini included — its client builds proper multi-turn
    `contents`). Each assistant reply carries a small route
    pill ("Perplexity · sonar-pro · Max") that expands in place to show the
    full reasoning and source, and per-message copy/feedback actions.
    Empty state shows suggested starter prompts (PRD 10.2) you can click.
  - **Settings**: a permanent Accounts section (moved out of a modal) with
    all 7 provider rows.
  - A slide-over **Activity** panel (routing history) reachable from the
    header, independent of either view.
  - Motion throughout is spring-eased CSS (view transitions, message
    entrances, collapsible sections via the grid `0fr → 1fr` technique,
    hover/press micro-interactions) — no animation library, kept fully
    local and dependency-free.

- **Quota/rate-limit fallback** (`backend/main.py`'s `query()` loop) — if
  the tool currently handling your request hits its API rate limit, Oculiz
  automatically reroutes to the next connected tool and tells you so
  ("Out of Claude capacity — rerouting to GPT-4o"), and if every connected
  tool is exhausted it tells you the soonest reset time it knows about
  ("All connected AI tools are at capacity. Closest reset: Perplexity
  around 3:45 PM").
- **Desktop shell** (`src-tauri/`) — a real Windows/macOS app. Rust (Tauri)
  spawns the Python backend (frozen into a standalone `oculiz-backend.exe`
  via PyInstaller — no Python installation required on the end-user's
  machine) as a child process, waits for it to come up, then opens a
  window pointed at it. Packaged as an NSIS installer on Windows and a
  `.app`/`.dmg` on macOS.
- **Ollama fix**: a running-but-empty Ollama (server up, zero models
  pulled) used to be silently treated as "connected," causing routed
  queries to fail with an empty model name and no clear reason. Fixed:
  Ollama now only counts as connected once it actually has a pulled
  model, the Settings row distinguishes "not installed" from "installed,
  no models yet," and any empty-model situation surfaces a specific,
  actionable error instead of a silent failure.
- **Black/green visual identity using your actual logo file** — processed
  `Operon_Logo.png` (brightness→alpha, so it blends into any background
  instead of sitting in a black box) into `frontend/assets/logo-ring.png`
  and the app icons; self-hosted Michroma for the "OCULIZ" wordmark;
  tagline "One Intelligence. Million Possibilities." Full palette swap
  (mint/teal on near-black), plus thinking-dots while waiting for the
  first token, glassy dark-with-glow message bubbles, and a real
  edge-to-edge layout fix (the shell used to cap at 680px, leaving visible
  gaps on both sides of the actual window — removed).
- **Screen capture, wired to voice and vision-capable AIs** — say "see my
  screen" (or similar) and Oculiz captures it on the spot (`backend/screen.py`,
  local `PIL.ImageGrab`, never continuous/background — PRD 8.2), routes to
  a connected tool that can actually view images (Claude, GPT-4o, Gemini,
  or a vision-capable Ollama model), and speaks the answer back. Verified
  with a real pulled vision model describing this machine's actual screen
  content. The voice overlay now stays open through the whole cycle
  (Listening → Transcribing → Thinking → Speaking) instead of closing the
  moment your words are transcribed.
- **Global hotkey — customizable, Ctrl+Shift+O by default**
  (`src-tauri/src/main.rs`, via `tauri-plugin-global-shortcut`): toggles a
  small always-on-top quick-access panel from anywhere, while the app is
  running. (Like any desktop hotkey, this only works while Oculiz is
  actually running — there's no background service that starts it.)
- **Voice conversation, push-to-talk** (`backend/voice/`) — press the
  hotkey or the mic button: Oculiz records from your default mic, stops
  automatically once you trail off into silence (RMS energy detection —
  no wake word, no continuous listening, matching Engineering Spec
  Decision 03 / PRD 11.4), transcribes locally with faster-whisper
  (downloads its model once on first use, then fully offline), runs the
  transcript through the exact same router/streaming pipeline as a typed
  message, and speaks the response aloud sentence-by-sentence as it
  streams (pyttsx3, local OS voices — Phase 1 per the spec; ElevenLabs is
  an explicitly-later upgrade, not built). A pulsing ring overlay shows
  Listening → Transcribing → the normal chat thread taking over once your
  words are recognized. Tested end-to-end with real microphone input.
  Barge-in interruption is supported: talking over Oculiz while it's
  speaking stops it immediately instead of waiting it out.
- **TTS actually speaks now** — the first voice pass had a real bug:
  pyttsx3's SAPI5 driver is COM-based, and COM wasn't initialized on the
  background thread that ran it, so `say()`/`runAndWait()` silently no-op'd.
  Fixed (COM init on the worker thread, fresh engine per utterance — also
  works around a separate well-known pyttsx3 issue where a reused engine
  instance often stops speaking after its first call).
- **Blurred backdrop** on the voice/activity/history overlays
  (`backdrop-filter: blur`), not just a dim — matches the "premium"
  glassmorphism look instead of leaving the chat behind it fully legible.
- **Real logo + stylized wordmark**: recreated your ring mark as an
  animated SVG/CSS gradient ring (scales perfectly at any size, unlike a
  raster export) and self-hosted the Michroma display font for "OCULIZ"
  everywhere the wordmark appears, matching the reference logo's geometric
  spaced-caps styling — including the "One intelligence. More
  possibilities." tagline on the home/empty state.
- **Home navigation + chat history sidebar**: clicking the "Oculiz"
  wordmark now returns to the Chat view from anywhere. A new left-side
  panel (`backend/conversations.py` + a slide-over UI) lists past
  conversations by title/time, persisted as one JSON file per conversation
  under `data/conversations/` — click one to reload it, or start a fresh
  one. This is separate from the Activity panel, which shows routing
  *decisions* (for debugging), not full chat transcripts.
- **Oculiz's own local "brain" for routing** — previously the LLM-based
  router only worked with a Claude/OpenAI key connected; with neither, it
  silently fell back to the (less accurate) rule-based router even if
  Ollama was connected. Now Ollama's local model is used as the router's
  reasoning backend too when no cloud key is present — genuine zero-key,
  zero-cost *intelligent* routing, not just zero-key *execution*. Also
  hardened against small/local models hallucinating an invalid model name
  in their routing decision (caught a real case of this in testing —
  `qwen2.5:0.5b` echoed the tool name back as the model — now validated
  against that tool's real model list before use).

## What's deliberately not built yet

- No OCR / Excel COM extraction yet (Engineering Spec Phase 3 / PRD Phase
  3) — screen capture itself is built (see above); structured extraction
  from what's captured is not.
- No "Hey Oculiz" wake word — push-to-talk (hotkey or mic button) only.
  Always-on listening is explicitly opt-in per the spec and hasn't been
  built; ask if you want it added as an off-by-default Settings toggle.
- No multi-step chaining execution yet (the router can *suggest* a chain,
  but only the first tool in it is actually called for now).
- No OAuth "sign in" for any provider except what's genuinely possible —
  see "Connecting AI tools" below.

## Connecting AI tools — why it's an API key, not a login button

There is no OAuth flow that lets a third-party app like Oculiz bill API
calls against your existing Claude Pro / ChatGPT Plus / Gemini Advanced
*subscription* — none of those companies expose one. The only programmatic
access is a separate API key from each provider's own developer console,
billed separately (usage-based) from the consumer chat subscription. This
isn't a corner we cut — the Engineering Spec calls it out directly
(Decision 01: "Do NOT try to automate native apps... they have no open
programmatic API") and the PRD lists "Automate consumer AI websites via
browser control" as an explicit non-goal, because the alternative (driving
an actual claude.ai/chatgpt.com browser session) means scripting a private,
undocumented frontend against those companies' consumer Terms of Service.

A related question is whether Oculiz can connect to other AI tools "via
MCP" instead. **MCP (Model Context Protocol) isn't that** — it's a way for
an AI model that's *already connected* to reach external tools (Notion,
Google Drive, a database), not a way to reach a *different AI model's*
chat API without credentials. There's no "Mistral MCP server" that would
let Oculiz talk to Mistral for free; MCP doesn't remove authentication, it
standardizes tool access for a model you've already authenticated to.
Connecting Claude to other tools via MCP is a legitimate later phase (it's
literally mentioned in the Engineering Spec's router prompt: "claude...
has Excel/app integrations via MCP") — but it extends what an already-
connected tool can *do*, not which tools are free to route to.

Given all that, Setup is built to be the closest thing to a one-click
connect that's actually possible, in order:

- **Ollama is the one genuinely zero-key option** — not cloud, not an
  account, not a subscription: it's a model running as a process on this
  PC (see above). Listed first in Setup, auto-detected, no key field at
  all.
- **Google Gemini is genuinely free, no credit card** — Google AI Studio
  issues a free-tier API key from a Google sign-in in under a minute.
  Listed second with a "Free" badge.
- Claude, GPT-4o, Mistral, DeepSeek, and Perplexity each need a small
  prepaid API balance (separate from their consumer chat subscriptions) —
  Setup has a direct "Get a key ↗" button to the right console page for
  each, which opens your actual default browser (fixed: this used to be a
  plain link, which the packaged app's webview silently swallows instead
  of opening — Get a key now calls a backend endpoint that shells out to
  the OS browser instead).
- Whichever tools you connect, the quota-fallback system above means you
  get the "automatically reroute when one runs low" experience across all
  of them.

## Running it

**As the installed desktop app** (recommended): run
`build_exe.ps1` once (see below), then run the generated installer. Oculiz
appears in your Start Menu and installs to `%LOCALAPPDATA%\Oculiz` — no
admin rights needed. Launching it opens a real window; closing it stops
the backend automatically.

**On macOS**: see `BUILDING-ON-MACOS.md` — `./run.sh` for the dev server,
`./build_mac.sh` for the `.app`/`.dmg`.

**For development** (faster iteration on backend/frontend code, browser
instead of a native window):

1. ```powershell
   .\run.ps1
   ```

   This creates a `.venv`, installs `requirements.txt`, and opens
   `http://127.0.0.1:7842` in your browser.

2. Click **Setup** in the app and paste in whichever API keys you have.
   You don't need all four — the router only ever picks from tools you've
   connected, and falls back gracefully (with an on-screen note) if your
   best-fit tool isn't connected yet.

3. With zero keys connected, you can still type a request and check
   **"Route only (no API call)"** to see exactly which tool/model the
   rule-based router would pick and why — useful for validating the
   routing logic before spending anything.

## Try it

With no keys connected, type these and hit Send with "Route only" checked:

- "Research this company's top 3 competitors" → routes to Perplexity
- "Fix this Python traceback" → routes to GPT-4o
- "Write a calm client email about a delayed milestone" → routes to Claude
- "Summarize this 200-page report" → routes to Gemini

Once you connect a key and uncheck "Route only", the same requests will
actually execute and stream a real response back.

## Building the desktop installer

```powershell
.\build_exe.ps1
```

This freezes the backend with PyInstaller, stages it as the Tauri sidecar,
and runs `cargo tauri build`. Output:
- Installer: `src-tauri\target\release\bundle\nsis\Oculiz_0.1.0_x64-setup.exe`
- Raw exe: `src-tauri\target\release\oculiz.exe`

Rebuild this after any change to `backend/` or `frontend/` — the sidecar
exe and bundled frontend are snapshotted at build time, not read live from
source.

**Toolchain note:** this machine didn't have Visual C++ Build Tools and
this session couldn't install them (needs admin elevation, which an
automated session can't grant). Rust is installed using the **GNU**
toolchain instead (`rustup default stable-x86_64-pc-windows-gnu`, linking
via WinLibs' MinGW-w64) — fully supported by Tauri, just less common than
the MSVC default. If you ever install VS Build Tools yourself and want to
switch, `rustup default stable-x86_64-pc-windows-msvc` switches it back.

## Project layout

```
Oculiz/
  backend/
    main.py                FastAPI app + API routes
    router.py               The router engine (LLM + rule-based)
    capability_registry.py  Tool strengths + connection status
    config.py                API key storage (OS keychain)
    logs.py                  Routing decision log (JSONL)
    models.py                 Shared pydantic models
    clients/                  One file per AI provider, unified interface
  frontend/
    index.html / style.css / app.js   The overlay UI
  data/
    routing_log.jsonl        Local routing history (gitignored)
  run.ps1 / run.sh            One-command local launcher (Windows / macOS)
  build_exe.ps1 / build_mac.sh  Desktop installer build (Windows / macOS)
  tests/                      pytest suite (macOS TTS + window-title branches)
```
