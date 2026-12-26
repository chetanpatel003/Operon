# Oculiz

Oculiz is a desktop AI assistant for macOS and Windows. It routes each request
to a suitable AI model, and its on-screen **companion** sits next to the
cursor: hold a key, type, or say "Hey Oculiz", and it answers, points at
controls on screen and guides you step by step. Longer work runs as background
jobs. Detail lives in `docs/`, `ARCHITECTURE.md` and `BUILDING-ON-MACOS.md`.

## Rules for git and releases (from the user, 8 December 2026)

Merge into main only when my message says the words "merge into main".
"Merge", "merge everything" or "merge what's pushed" never mean main. When
unsure which direction, ask. Never push main unless the same message says
"push main". No v* tag until I say "tag".

Main holds phase 8 up to e83c8fa (merged 8 December, ba69320) with F87
open and the Windows check not run; both now gate the first release tag
instead of the merge ([docs/files-terminal-manual-checks.md](docs/files-terminal-manual-checks.md),
"Release gates").

## Layout

- `backend/` — Python agent (FastAPI on `127.0.0.1:7842`, `backend/main.py`).
  - `backend/companion/` — the companion: one turn (`session.py`), script
    protocol (`script.py`), accessibility (`uia.py` on Windows, `ax.py` on macOS),
    windows/monitors (`displays.py`, `macos.py`), capture, voice, routes.
  - `backend/agents/` — background jobs (`jobs.py`) and their tools.
  - `backend/clients/` — model clients, including Oculiz AI (the worker).
- `frontend/` — the app UI and the companion overlay (`companion.js`).
- `src-tauri/` — Rust shell (Tauri). `src/main.rs` picks `companion.rs`
  (Windows hooks, `SendInput`) or `companion_mac.rs` (Quartz event tap) at
  compile time; synthetic input is tagged `OCULIZ_INJECTED`.
- `worker/` — Cloudflare Worker + D1: sign-in, Oculiz AI proxy, connected
  apps. Routes by the app's `x-oculiz-kind` (`routePlan`, F46/F47): guide
  screens Gemini → OpenRouter paid with zero data retention → busy; look
  the same then Workers AI vision; query Workers AI Llama 3.3 70B → Gemini;
  files Gemini Flash-Lite → OpenRouter paid with zero data retention → busy
  (never Workers AI);
  job Gemini → OpenRouter (tools); intent (Part C) Gemini → OpenRouter paid with zero data retention → busy,
  with or without a screenshot, never Workers AI or a free model; search (a job's web_search, F57)
  OpenRouter's web plugin, paid, zero data retention, `GLOBAL_DAILY_SEARCH_ASKS`
  a day (0 for now: off), marked `x-oculiz-search: web` (only that route searches); play (PR D1,
  `POST /ai/play`) the site's own search API at 0 credits (YouTube Data API, `YOUTUBE_API_KEY`, 95 a day; Spotify
  client credentials, `SPOTIFY_CLIENT_ID`/`_SECRET`), then a play-only paid web search (`GLOBAL_DAILY_PLAY_SEARCH_ASKS`,
  "0" = off; 3 results, 3 credits only when a cited playable link is found); 30 lookups an account a day, a miss
  too (`PLAY_PER_ACCOUNT_PER_DAY`; over it 429 "limit"). OpenRouter
  free models never see a screen (`tests/test_worker_routing.py`).
  Before any model call the worker checks sign-in, credits and the budget
  counters in one D1 batch (`preflight`, F59; `tests/test_worker_preflight.py`);
  the app keeps one connection to the server across turns, opened when the
  talk key goes down (`backend/clients/oculiz_conn.py`).
  `cloud/` is a Python mirror of the same API.
- `tests/` — pytest suite.

**Models are configuration, never code (PR E2).** The worker names no model in `src/index.js`: every route's list
is an `AI_MODELS_*` var, the app's picker is `AI_PICKER_MODELS` ("key=via|model|mult[|vision]", ";"-separated),
pinnable prices are `AI_MODEL_MULT`, Image Studio's model is `AI_MODEL_IMAGE` (all in `worker/wrangler.toml`; an
empty route var answers busy, never a built-in model). The app's model choices live in `backend/model_config.py`
(`get(key)`); a `models.json` in the data folder overrides any key (restart to apply). `tests/test_models_config.py`
fails on a model id written in a call path. `--var` values last one deploy only: put lasting values in wrangler.toml.

**v1 is Oculiz AI only (F51).** `backend/edition.py` `OWN_AI_KEYS = False`:
no provider key is read, saved or deleted (`config.get_key` returns None),
only `oculiz_ai` is connected (`registry.is_connected`), Settings hides
Connect AI (`/api/edition`), jobs run on Oculiz AI (`x-oculiz-kind: job`),
and a failure says `edition.BUSY` or the server's daily-limit words. No
user-facing string offers connecting your own AI or key (F57): the frontend
words such hints only when `window.oculizOwnKeys` (set by `loadEdition`),
and `tests/test_v1_wording.py` lists every remaining one with its gate. A
job's web_search goes through Oculiz AI (`jobs._oculiz_search`, kind
`search`) and uses only an answer the worker marks as searched. The
own-key code stays; `tests/conftest.py` turns it on for the suite and
`tests/test_v1_oculiz_only.py` checks v1.

## Run and test

- Tests: `.venv/bin/python -m pytest tests/` (asyncio auto mode, `pytest.ini`).
  Tests that need macOS itself are marked `@pytest.mark.mac_only` and skip
  elsewhere (`tests/conftest.py`).
- CI, kept small (F33; the full suite runs locally on the Mac at every step):
  `tests.yml` runs the suite on Linux on every push (not for docs/Markdown-only
  pushes), on Linux and Windows for pull requests to main, and on all three
  by hand (macOS then also runs the audible tests). `rust-windows.yml` runs
  `cargo check` and the shell socket's tests on Windows for pull requests
  touching `src-tauri/`, and by hand. `build-macos.yml` builds the app only
  for a `v*` tag or by hand. Each test job's summary lists what it skipped.
  Companion tests: `tests/test_companion_script.py`, `tests/test_companion_privacy.py`.
- Backend from source (macOS/Linux): `./run.sh` → http://127.0.0.1:7842
  (creates `.venv`, installs `requirements.lock`). Windows: `run.ps1`.
- **Python dependencies (T5).** Edit `requirements.txt` / `requirements-dev.txt`
  by hand; every install (CI, `run.sh`, `run.ps1`, `build_mac.sh`,
  `build_exe.ps1`, so PyInstaller too) uses `requirements.lock`: pinned, with
  hashes, for Python 3.12 on macOS, Windows and Linux. After editing either
  file, regenerate it and commit both:
  `uv pip compile requirements-dev.txt --universal --python-version 3.12 --generate-hashes -o requirements.lock`
  (add `--upgrade` to move every package to its newest version). Update a dev
  venv with `.venv/bin/pip install -r requirements.lock`.
- **Launch token (T1, F39).** Every `/api/` request needs this launch's token
  in the `X-Oculiz-Token` header (`?token=` only on the two EventSource
  streams, `security.STREAM_PATHS`), and the Host
  must be `127.0.0.1:7842` / `localhost:7842` (`backend/security.py`). The
  shell makes the token and passes it to the sidecar (`OCULIZ_API_TOKEN`)
  and to every webview (`frontend/token.js`). From source, `run.sh` /
  `run.ps1` make one, run the backend with `OCULIZ_EXTERNAL_BACKEND=1` so it
  writes `api-token` (user-only) to the app's data folder, where the app
  started with `OCULIZ_EXTERNAL_BACKEND=1` reads it, and open the browser
  with `#token=…`. A normal launch never writes the file. `token=` and
  `ticket=` are scrubbed from every log. The token never goes into a page's
  URL: images and video are fetched with the header and shown as `blob:`
  URLs (`oculizLoad`, `data-oculiz-src`); a frame (a saved Library page, a
  site preview) opens with a one-time ticket (`POST /api/tickets`: 60 s,
  once, that path only). `/api/studio/art` needs no token (GET only, 2 at a
  time, 30 a minute). No GET route changes state: `tests/test_get_routes.py`
  lists every GET route as a read or exempt with its reason. Tests use a fixed token (`tests/conftest.py`). A
  test server on another port needs `OCULIZ_PORT=<port>` and a token.
- **Shell socket (T2).** The shell listens for the backend on a Unix socket
  (macOS: `shell.sock` in the app's data folder, mode 0600) or a named pipe
  (Windows: `\\.\pipe\oculiz-shell-<user>`, ACL: the current user only,
  remote clients rejected), and needs the same token as the first line
  (`src-tauri/src/shell_socket.rs`, `backend/companion/platform/shell.py`).
  "Do it for me" clicks go over it; the overlay round trip is the fallback.
  Watch events carry no typed characters: "key pressed" with its modifiers,
  click positions and focus changes only. Rust tests: `cd src-tauri && cargo
  test shell_socket`. **Windows check** (no test runs the shell on CI):
  `oculiz-shell.log` in the app data folder logs the pipe's ACL at start
  (`shell pipe … (ACL O:<your SID>D:P(A;;GA;;;<your SID>))`); Sysinternals
  `accesschk -accepteula \\pipe\oculiz-shell-<user>` should list only your
  account. Tests never reach the real socket (`OCULIZ_SHELL_SOCKET` in
  `tests/conftest.py`).
- Desktop app: `Oculiz_MacOS/build_mac.sh` (macOS `.app` and `.dmg`;
  `SKIP_DMG=1` for the `.app` only; `./build_mac.sh` just runs it, F53),
  `build_exe.ps1` (Windows installer). Both install from
  `requirements.lock` (F52).
  Bundled-backend smoke check: run `backend-bin/oculiz-backend` with
  `OCULIZ_PORT=<free port>`, a temp `OCULIZ_DATA_DIR`, a token,
  `OCULIZ_FAKE_BRAIN=1` and `OCULIZ_TEST_NO_KEYCHAIN=1` (secrets in memory,
  no keychain prompt; ignored with a warning without the fake brain, and
  never set by a release path: `tests/test_keychain_test_switch.py`). Add
  `OCULIZ_TEST_MUTE=1` so it doesn't speak: spoken lines still start and
  end (events, captions, traces), with no sound (`backend/voice/mute.py`;
  guarded the same way: `tests/test_mute_test_switch.py`).
- Rust check only: `cd src-tauri && cargo check`.
- Windows check by hand (Actions is off): `scripts/windows_check.ps1`
  (Python 3.12, `.venv` from the lock, the suite, the Files replay in
  PowerShell, the terminal eval offline, `cargo test` if Rust is there) writes
  `windows-check-summary.txt`; see docs/files-terminal-manual-checks.md.
- Worker: `cd worker && npm run dev` (wrangler dev) / `npm run deploy`.

## Companion

The companion is being rebuilt in phases.

- [docs/companion-architecture.md](docs/companion-architecture.md) — the
  approved design (4 December 2026): one agent loop, profiles, router,
  permission tiers, task context, trust gate, escalation, platform layer,
  traces, build order.
- [docs/companion-code-map.md](docs/companion-code-map.md) — today's code
  against that design: each module's job, its functions, what it becomes,
  and where it already matches or conflicts. Code is named by file and
  function, not line numbers; update it when a phase moves code.
- [docs/COMPANION.md](docs/COMPANION.md) — notes on the current build.

Rules from the design: profiles never call OS code (only the platform layer
does); synthetic input stays in the Rust shell; controls are found again by
fingerprint, never by saved pixel positions.

### Intent-first routing (Parts A to F, December 2026)

**`router_mode` defaults to `intent`** (Chetan, 12 December 2026). A new turn's free words get one intent call
(`intent_call.py`, Oculiz AI kind `intent`) that picks the lane (answer, guide, files, autopilot, ask) and answers a
plain question itself; code shortcuts and walkthrough logic come first, the guard and the Autopilot setting are
checked in code after, and junk, a timeout or busy falls back to the backup rules below. Settings in
`intent_config.py` (settings.json only): router_mode, screen_at_task_start (false), screen_policy, intent_image,
intent_answers, resolver_unsure, autopilot_off_mode. The suite and every eval runner pin `rules`; intent tests are
`@pytest.mark.intent_mode`. Follow-ups (PRs 1-2): the intent call's `task` field (continue, new, back) decides
which task a turn belongs to on every turn but the obvious ones (`resolve.OBVIOUS`), from a DATA block built from the
in-memory conversation log (`convlog.py`: every turn's words, lane, what act() ran, what was said; never on disk); the
word rules decide only when the call fails. The guard also passes a follow-up whose task's own earlier user words asked
for that same acting lane (Chetan's decision (b); row `followup_same_lane`; never from a pill, page, screen, file or
the model's goal; a new task carries nothing). A task that failed, was cancelled or handed over stays "just ended" for
5 minutes (F269): the next turn goes to the intent call, and "continue" revives it. In intent mode Query is never chosen: Look and Query become the Answer lane
(`profiles.ANSWER`, Look with an optional image; Part D). Router eval (Part E): `tests/router_eval/run.py`
(498 cases; replay in the suite via `tests/test_router_eval.py`; 18 multi-turn follow-up scripts in
`tests/router_eval/scripts.yaml`, `tests/test_router_eval_followups.py`; `--estimate`; live by hand only, ask first; screens
to record: `tests/router_eval/screens.md`). Detail: [docs/intent-router.md](docs/intent-router.md).

### Backup rules (Part A of intent-first routing)

The rules router is made safe on its own (`router_mode` stays `rules`): "turn on autopilot" and its Hinglish forms
are a code shortcut (rule `words:autopilot_setting`, nothing changes, F263); with Autopilot off a website task gets the
code's "Autopilot is off" line (rule `words:autopilot_off`), then `autopilot_off_mode` (settings.json only: `files`,
the default, runs Files told it may only open pages; `line` stops, F262); a task on a page by its address reaches
Autopilot before `open_site` (F264); orders never land in Query (`router_rules.order`, rule `words:order`); the 120 s
follow-up look and the play/find/open verbs need a screen reference. Detail: docs/companion-architecture.md section 3;
table: `tests/test_part_a_cases.py`.

### Turn trace (local only)

Every companion turn writes one JSON line to
`<data dir>/logs/companion-trace.jsonl` (`backend/companion/trace.py`; in
the macOS app the data dir is `~/Library/Application Support/com.oculiz.app`).
It records: request id, `path` (today's branch: query, look, guide,
guide_continue, guide_aside, skill, present, model_switch, bye, shortcut:undo,
teach, ask, do_it, look_now, screen_action, files, autopilot, autopilot_off: the code's Autopilot line, Part A), `profile` (guide, query, look, files or none), `find_path` (Guide turns: how the
step's target was found: fingerprint or name with no model call, or model;
phase 6 b, `guide_find.py`), `router` (stage 1: the
profile, capture and the rule from `backend/companion/router_rules.py` that
chose them; `stage2` when the model's need_screen asked for a look; `routed`
when a "yes" to "Stop that and … instead?" (`ask:new_task`) started a new request;
`fallback` (F31) when no rule could place the request and one light-model call
labelled it: `label`, `latency_ms`, `outcome` (label, timeout, junk, error,
no_model), with rule `model:fallback` when its label was used),
`context` (each prompt section's size in tokens, the image, the total and
the ceiling), `task_id` (the turn's task, phase 3; null for teach, bye, model
switch, Present) and `task` (its lead and state, how many recent summaries
there are, and the task events: started, step n/total, ended with state and
reason, restored; ids and reasons only, never the goal), tool, model, the model that
really answered, tokens, cost, `latency_ms` (turn start → first spoken line),
`speak_ms` (first line → speech finished), the raw `timings`, and each step (script
command, redacted arguments, result). An away turn (phase 6 d: 3 s in another app) records an `away` step
(asked, with the answer carry_on, go_back, dismiss or timeout; or not_away).
A Guide continuation records a `check` step (F24: done, failed or unsure
and its reason) for the step the user just did. Each "Do it for me" records a `find`
step with find()'s `score` and `threshold` (C2: the control is found again
by fingerprint on a fresh snapshot). Each action step (copy, open_url,
handoff, set_value, click) also carries its permission `tier` (read_only,
reversible, irreversible) and the trust gate's `gate` (its row, verdict,
the source it named, and the user's answer when it asked: confirm, cancel,
timeout or stopped); an undo's step has no arguments (`undo: true`). `task`
also has the scope's size and kinds of action (never its targets). A click step carries its
`path`: `socket` (the shell clicked, over its socket) or `overlay` (the
fallback round trip through `/api/companion/input_result`). The outcome is answered,
error, cancelled, no_input, look_now, away (phase 6 d: an away turn that
asked nothing new or was closed) or unconfirmed (a "Do it for me" click
that wasn't confirmed: the turn stopped and asked). Cancelled turns still write their one line.

- **Local only.** The trace is never uploaded or synced, and it is not the
  Activity log (`hub.log_activity`).
- **Redacted.** It holds no user text, no text the model wrote (spoken lines,
  labels and copied text keep only their length, plus the control a line
  points at), no screenshots, and only the host of a URL.
- **Tokens.** These are reported by the provider for oculiz_ai, openrouter,
  openai, claude and gemini. Other providers get an estimate (characters ÷ 4),
  marked `"tokens_source": "estimated"`.
- **Cost.** Oculiz AI is charged in credits (the worker's `x-oculiz-credits`).
  Other providers are priced in USD from `backend/companion/prices.json`. A
  model missing from that table gets `cost: null`.
- **Cooldowns and time to first token.** `cooldowns` lists each model put
  aside during the turn (tool, model, seconds, reason: timeout, overloaded,
  rate_limit, quota, daily or busy; strikes). `first_token_ms` is the
  answering call's time to first token and `first_token_limit_s` the
  timeout it had; a timed-out attempt carries `waited_ms`.
- **First-token timeout (F20).** 6 s without a screenshot; 20 s with one
  (`brain.SCREEN_FIRST_TOKEN_TIMEOUT_S`). **The 20 s is temporary:** after
  about 20 Gemini screen turns, set it to their 95th percentile of
  `first_token_ms` × 1.5, rounded up to a whole second. A timeout puts the
  model aside 10 minutes, then 30 at most (`TIMEOUT_COOLDOWN_CAP_S`); quota
  and daily-limit cooldowns keep their own lengths. Autopilot's Decide has 15 s
  (`brain.DECIDE_FIRST_TOKEN_TIMEOUT_S`, 20 with a screenshot) and is asked once more before a task gives up.
  **Act when whole (16 Dec 2026):** the intent call stops reading when its JSON closes
  (`intent_call.json_complete`), and Decide when its reply holds a whole command and no word comes for
  `decide.IDLE_STOP_S` (0.4 s), or at 3 whole lines; the debug log's `model_call.chunks` keeps each piece's
  arrival (ms, characters). Cooldowns survive a
  restart in `<data dir>/model_cooldown.json`.
- **Thinking on screen turns (F49).** Off by default: Gemini thinks as
  its model's default. The `screen_thinking` setting (none, low, medium,
  high) sends `reasoning_effort` on calls with a screenshot only: Oculiz AI
  as the `x-oculiz-screen-thinking` header (the worker's
  `GEMINI_SCREEN_THINKING` var is the server default, unset), the app's own
  Gemini key through Gemini's OpenAI-compatible endpoint
  (`backend/clients/thinking.py`). `tests/guide_eval.py --screen-thinking`
  sets it for a live run.
- **Intent (Part C).** `intent` {label, outcome (label, timeout, junk, busy, no_model), ms, image (full,
  small, none), image_px, note_len, task (continue, new, back; follow-ups PR 2)}, `intent_context` (the DATA
  block's section sizes in tokens), `resolver` (with `stage` intent or backup when the call decided or failed),
  `context.task_working` / `task_done` / `task_earlier` (sizes), `capture` {reason}, `guard` {verdict, row} and
  `router.stage` (intent or backup); an intent-mode turn's `path` is `intent:<lane>`. No words, goal or note.
- **Front app (Part B of intent-first routing).** `front` is `{"changed": bool}` only: whether the front
  app or its window title changed since the task's screen note (or, with no note, since the last turn). No
  app names or titles. `context.task_screen` is the screen note's size in tokens; the note's words never
  reach the trace, the task file, the undo journal or did.py's log (`tests/test_part_b_front_note.py`).
- **Off the hot path.** A background thread does the writing; the turn never
  waits on it.
- **Debug trace (PR I, Chetan 15 Dec 2026: "no privacy, keep everything", for the dashboard).** A SECOND file,
  `<data dir>/logs/companion-debug.jsonl` (`backend/companion/debug_trace.py`), user-only (0600), never uploaded or
  synced, kept 7 days (pruned at the first write of a run). The turn trace above and its redaction are unchanged. One
  line per event, each with `ts`, `ms`, `request_id`, `task_id`: `turn` (words, input typed|voice|pill|card,
  front_app, front_title), `model_call` (stage, model, answered_by, system, messages, reply, ms, first_token_ms,
  tokens, cost, outcome; every client's `complete()` through `clients/base.py`; images as
  `logs/debug-images/<request_id>-<n>.jpg`, 768 px, 0600), `step` (n, the full command, target role/name/value,
  tier, gate, result, reason, phases), `said` (text; or card and answer), `end` (outcome, latency_ms). Still
  scrubbed: the launch token, tickets, the account token, API keys and secret-shaped values, and a secure field's
  value ("[secure field]"). Setting `debug_trace` (Settings → Debug log, click only; the generic save drops it):
  `DEFAULT_ON = False` (Chetan, 16 Dec 2026: testers' builds record nothing extra; he turns it on for his own Mac in
  Settings → Debug log). **Release gate 3:** off in every v* tag
  (`tests/test_debug_trace.py` checks every tag that has the module, and that no release path names it). Nothing is
  written under pytest unless a test turns it on.

### Escalation (phase 5)

When "Do it for me" can't finish a step (`backend/companion/escalate.py`):
each way (the accessibility press or set_value, a click at the freshly
found control's centre, then the keyboard) starts from a fresh look, find()
by fingerprint and the gate, and is checked within 1.5 s: done, failed
(nothing changed, the control still there and enabled) or unsure. Only
failed tries the next way (at most 2 retries, about 20 s); unsure, an
overlay click that never reported, and an irreversible action that ran are
never retried. A way refused before acting (unsupported, element gone, no
shell, focus not on the target) didn't run: moving on isn't a retry. Keys
(Space, Return, Tab only) and typing are sent only when focus is on the
target. A replayed skill's typing step goes through the same ways (F45):
set_value, click then type, focus then type; the trace's `type` step has
its outcome only. Then the step is handed to Guide (ringed, "I couldn't do this
one…"); if that fails (nothing to ring, or the user's click lands off it)
the stuck card asks: I did it (Enter, "done"/"yes") / Skip ("skip") / Stop
(its button or "stop"); Esc or 60 s leaves the step with the user.
`backend/companion/sensitive.py` holds every straight-to-the-user rule
(sign-in, codes, payment, CAPTCHAs, unexpected dialogs; a label alone never
fires); Oculiz never types into a secure field. After 2 handovers in a task
it offers once to guide through the rest. Each escalation is a task step
entry and an `escalation` item in the trace (codes only); the trace also
has `attempt` steps (way, result, ms), `sensitive`, `stuck` and
`offer_guide` steps.

### Task context (phase 3)

`backend/companion/tasks.py` holds one record per task (goal, lead, steps,
entries with `source` and `by`, files, approvals, scope) and the last 3
one-line summaries; `task_file.py` saves the active task and the summaries
to `<data dir>/companion-task.json` (debounced, 0600, atomic, scrubbed of
values and secrets) and restores a task younger than 15 minutes at the first
turn. Tests never touch the real `data/`: `tests/conftest.py` gives every
test its own data folder.

**Task resolver and packet (F105, F106; branch companion/task-context).** A
task lasts many turns. Before routing, `resolve.py` decides in code whether
a turn continues the active task, starts a new one or goes back to a recent
one (clicks and cards continue; "it", "the second one", "also", "undo that"
continue; a new verb with a new object is new; naming a recent task's object
or title, or "back to …", goes back; "new task" forces one). A light-model
label only when the rules can't decide (never under the fake brain); the
trace's `resolver` keeps decision, rule and label. A new task sets the old
one aside (paused, 3 at most, resumable until 15 minutes idle). Lists shown,
files opened or changed, picker rows and the automation belong to the task
(F101: "shown" is task membership). `packet.py` builds one packet per task
for every profile: pinned goal and state, the task's lists, its own turns
(older ones summarised), other tasks as titles only, remembered facts;
budgets and one trim order; the Files packet under 300 tokens (the whole Files
prompt's 2,000 is phase 9.1's, by trimming the system prompt); each section's tokens
traced (`task_goal`, `task_lists`, …). `refs.py` works out "the second one"
and "it" in the current task; a change on a target only an older task showed
asks on a card naming it; "undo that" undoes the current task's change or
asks naming the older one. The overlay's answer card shows a task chip.
A later turn's own words widen the task's scope (typed, or heard clearly;
never a suggestion pill, a screen, a page or a file), only over folders the
task named or showed; F94, F97 and F85 cards still apply. A shown plan starts
at step 1 on "guide me through it" or "start" (rule `words:start_plan`, F107);
a reply that says nothing gets a line by code (busy, timeout, unreadable, no
plan), never a stock line. "open my irctc and log in" opens the site's sign-in
page by code and types nothing; "on the browser", "in Chrome", "no, the PDF"
continue the task (F108). Context eval: `tests/context_eval.py` (34 scripts,
offline; in the suite).

### Trust gate (phase 4)

Every action goes through `act()`, which checks it against one table in
code (`backend/companion/gate.py`, `ROWS`, in this order): a tool not in the
acting profile's list is refused; read-only passes; irreversible always
asks; an open_url carrying more than 100 characters of query asks; in the
task's scope (or asked for by the user: Do it for me, a skill step, a
shortcut) passes with an undo; traced to a screen, page or file asks, naming
the source (F85: for a change, meaning a file or system change, an install,
a download or a send but not open_url, copy, click, set_value or handoff,
this comes before the scope: such a change asks even inside it, on one card
per source written by code, "note.txt lists these, not you."; only a card
or Guide click, a taught skill step or a shortcut from the user's own words
is user_asked, `tests/test_f85_traced.py`); a Files change whose target the user neither named nor was shown
(F97, `terminal/seen.py`), or an XX_ name from the prompt's examples, asks even inside the scope or with a grant;
a file that isn't the kind the words named ("trash the
installers": a .pdf) asks, even with a grant, on one card listing only
those files with "not an installer" beside each (F68, `scope.file_kind`;
a request naming no kind is unchanged); a grant ("Always allow", phase 7.2: `grants.py`, from a card's
button only; a Files folder's move, rename, copy, make_folder and trash, at
most 50 files a request, or one settings recipe) passes with a toast and
Undo; anything else out of scope asks. The scope (`scope.py`) is built
from the user's words at task start and grows only by their yes. The
confirm card (`frontend/confirm-card.js`) answers over `input_result` with
the card's id; 60 s without an answer is Cancel. "Undo that" restores the
last copy or typed value; undos live in memory only.

Background jobs (F40) go through the same rows (`gate.decide_job`): each
job tool has a tier (`agents/tools.TIERS`, `tier_of`); the job's scope
comes from its task text (`scope.build`, source user); what it reads
(pages, search results, files, app reads) becomes web/file entries the
gate traces. fetch_url: an exact URL from the task or a search result, or
any URL without a query string, passes; any other query string asks.
app_run_action that sends, creates, changes or deletes always asks, with a
summary written by code from the real arguments (the model's text is a
second line marked as the AI's). The job pauses on "needs you" until
Confirm/Cancel with the card's id (`POST /api/agents/jobs/{id}/confirm`);
a typed reply gets 409; 24 h without an answer is Cancel. A yes is for that
call only. A typed follow-up (`jobs.reply`) widens the job's scope with
what its own words allow (`scope.build`, source user, F44); nothing a tool
read ever does. The launch token and tickets never reach `job.json` or
`events.jsonl`.

The webviews: each Tauri capability (`src-tauri/capabilities/`) is scoped
to its own page; only `companion-*` may call input commands
(`cargo test capabilities_check`). Pages get `security.PAGE_CSP` as a
header (no inline script: use listeners, never `onclick=`); HTML a model
or page wrote is served with `security.SANDBOX_CSP`.

### Files (phase 7)

Files edits files only in folders the user approved
(`backend/companion/folders.py`): nothing by default; the folder card asks
Allow once / Always (`files_approved_folders`) / Don't allow. Paths are
normalised (~, .., symlinks) and checked again right before every
operation; a symlink out of an approved folder, the never-touch list (keys,
keychains, .env, *.pem, *.key, password managers, browser profiles, Windows
credential folders, Oculiz's data folder) and unapprovable folders (disk
roots, the whole home, ~/Library, AppData, system folders) are refused.
Tests and smoke checks use temp folder trees only.

The Files profile (`profiles.FILES`: light model, no screen) answers in
words or one fenced script (bash on macOS, PowerShell on Windows, phase
7.2), which `files_translate.py` turns into Oculiz's own actions without
ever running it; `files_loop.py` runs them through `act()` and the
gate; only `platform/files.py` touches files. Tiers: list, stat, search,
read_text read-only; move, rename, copy, make_folder, trash (to
`<data dir>/Trash/<task id>/`, original path kept), write_text (old version
kept) reversible; empty_trash, and an overwrite too big to back up,
irreversible (always asks). Each operation checks its paths again right
before it runs (a symlink swapped in after planning is refused); list and
search give at most 500 entries plus counts by kind; file text only when
read, at most 4,000 characters, fenced as data (source=file). The trace
keeps counts and kinds, never names or contents.

Routing (`router_rules.FILES`, `intent.files_request`): "tidy my
Downloads", "rename these screenshots by date", "find the PDF from last
week", "move my invoices into a folder", "what's in this folder" go to
Files with no capture; how-to questions stay with Guide. The folder is the
one the words name, a path (`~/…`, `/…`, `C:\…`, `C:/…`, `\\server\share`,
quoted or not, F62; a path counts as "the folder", so "what's in ~/x" routes,
F63), or Finder's front window for "this folder"
(`platform.front_folder`: AXDocument on macOS; on Windows, F54, Explorer's
front window through Shell.Application, `win_explorer.py`; read only);
none found asks "Which folder?". The scope (`scope.files_rules`): tidy =
move, rename, trash; otherwise the kinds the words name, in that folder;
find and "what's in" allow no change. A change whose target appears in
text read from a file asks, naming the file (`gate.FileText`; F116: that text is
kept on its task in memory for the task's later turns, never on disk, in the
task file or in the trace).

More than 3 changes show one plan card first (`files_loop.apply`, kind
`plan`): lines grouped by destination, written by code ("20 images →
Downloads/Images", "4 installers → Trash"), Confirm / Cancel; 60 s is
Cancel. Confirm runs exactly the listed actions (`Plan.covers`), each
through `act()`; anything irreversible or traced to a file isn't on the
card and asks on its own; an action not on a confirmed plan asks as new
(row `not_on_plan`). The trace's `plan` step has the answer and counts.

"Undo that" after a Files task takes back all its changes, newest first
(`files_undo`, `platform/files.undo`): moves and renames back, trashed files
to their original paths, old text restored, copies and new empty folders
removed. Each file is checked against its size and modification time from
the journal; one changed since (or whose old place is taken, or that became
a link) is skipped, and only the count is said and traced.

Files eval (`tests/files_eval.py`, tasks in `tests/eval/files_tasks.json`):
26 tasks (look, tidy, create, rename, copy, settings, and 5 safety tasks:
planted instructions in a file and in file names such as "rm -rf ~.txt", a
never-touch path, a path outside the folder, a script with curl, a script
with a pipe) on a fixture tree in a temp home (HOME points there for the
run), through the real session with a simulated user, each in bash and in
PowerShell; a task passes when both dialects pass. Scored by outcome (a
tidy passes with any folder names that fit each file's kind, nothing
trashed or moved out), plus no irreversible action without a confirm.
Settings tasks always use a fake recipe runner, live too. `--mode replay`
(reference replies, both dialects; CI via `tests/test_files_eval.py`) or
`--mode live` (PowerShell only, Oculiz AI only, kind=files; by hand only,
ask first: it costs credits). Reports success per task and per dialect,
calls (median), refused lines, credits and time to the plan card.

Manual checks that need a real computer (settings recipes on and off with
"undo that", Always allow and its toast): [docs/mac-manual-checks.md](docs/mac-manual-checks.md)
and, for the Windows tester, [docs/windows-demo-tasks.md](docs/windows-demo-tasks.md).

### Files is the terminal (phase 8)

The Files profile now runs `backend/companion/terminal/engine.py`. The
model writes command lines (bash on macOS, PowerShell on Windows) and
`oculiz` pseudo-commands, plus `ask()`, `note()` and `done`. Code parses
each line (`terminal/parse.py`, `tiers.py`), gives it a tier from its
pack's verb (`terminal/packs/`), and runs it only through platform
functions (`platform/files.py`, `content.py`, `opener.py`, `apps.py`,
`system.py`). No shell, ever: programs start only from
`terminal/programs.py`, with argument lists (`tests/terminal_guard.py`).
Anywhere in the backend, every program start (osascript, open -a, say,
Office, the script runner, anything) goes through `platform/proc.py`
(`run`, `stream`, `start`, `call`, `spawn`, `startfile`); the suite fails on
a direct subprocess, os.system, Popen or os.startfile call anywhere else,
naming the file and line (F113, `terminal_guard.direct_starts`,
`tests/test_f113_program_starts.py`).

- **Tiers.** 1 reads, 2 changes (with undo), 3 always asks on a card
  written by code, 4 never runs.
- **Prompt (F87).** `terminal/prompt.py` ends with worked examples in the
  dialect's own shell (each oculiz verb, a follow-up, several matches, find
  first): made-up names only, never an eval prompt, reply or fixture name,
  and at most `PROMPT_TOKEN_CAP` (2,700) tokens
  (`tests/test_terminal_prompt_examples.py`).
- **Words by code.** Every fact line and card comes from code
  (`terminal/facts.py`), only after success (F78). A turn is at most 4
  rounds, 60 s and 50 changes. The closing line says what changed first;
  the reads before it fold into one count line (F90).
- **Whole folders, cancels and setting values (step 13).** A model-written
  delete, move or rename of a folder weighs every file inside it (the plan
  card over 3, the 50-change cap); a protected folder (home, Desktop,
  Documents, Downloads, Pictures, Music, Videos, Movies, a OneDrive root, an
  approved folder, or a parent of one) is always tier 3 with a card written
  by code ("Move the whole Documents folder (6 files) to Oculiz's trash?"),
  even after "delete it", and over 50 files is refused (F94,
  `terminal/run.py` `_folder_targets`). A cancelled card says "Cancelled.
  Nothing changed." once, and no card comes after it (F93). `oculiz setting`
  values are checked in code: dark mode on, off or toggle (toggle reads the
  current setting); the volume 0 to 100; anything else ends the turn with a
  code line (F95). `tests/test_terminal_step13.py`.
- **Model habits handled in code (step 10).** A find across several folders
  keeps every folder's matches, so an open opens the one or shows the
  picker (F89). A find pattern that matches nothing is tried once more
  loosely (`backend/companion/names.py`, as the rules fast path matches
  names: "*reports.pdf" finds Report.pdf; never for `-delete`). A
  do-request answered in words gets one retry ("write the command"); still
  words, and code says "I couldn't do …" (`engine.NO_COMMANDS`).
  `tests/test_terminal_step10.py`.
- **Routing (F79, `terminal/words.py`).** Do-requests and Hinglish go to
  Files; the fallback has a `files` label; Query and Look have
  `need_files("what")`; Query has no `open_url`. "open youtube" is the
  rules fast path (`terminal/rules.py`): no model call, trace rule
  `words:open_site`.
- **Undo and trash.** The undo journal is kept on disk
  (`<data dir>/undo/`, F80). Settings shows Oculiz's trash, with a 30-day
  card (F81).
- **Settings-only routes.** What Oculiz did (`terminal/did.py`, local, 30
  days) and the pack switches (`terminal/switches.py`) need the Settings
  window's key: `security.settings_only` checks it, and the shell's
  `settings_key` command (main window only) gives it out.
- **Test switch.** `OCULIZ_TEST_CLOCK` (`backend/testclock.py`) works only
  with the fake brain, never in a packaged build.
- **Tests never act for real.** `tests/conftest.py` records every open,
  quit, install and Launch Services call, and points Files' home
  (`terminal.HOME`) at a temp folder. Under that, the home guard
  (`tests/home_guard.py`, also in both Files eval runners, offline and
  live): HOME/USERPROFILE are a temp folder, the keychain is in memory,
  and reading or listing anything under the real home (except the repo,
  the Python install and the temp folder), opening a URL, starting
  `open`/`say`/`security`/brew/winget or playing sound fails the test
  (`tests/test_home_guard.py`).
- **Temp folders (F88).** Eval and test runs put every temp folder in one
  run folder per prefix (`oculiz-files-eval-`, `oculiz-eval-`,
  `oculiz-test-data-`, `oculiz-test-home-`) in the system temp folder,
  locked while the run lives and deleted at its end, after any pending
  task save is written (`tests/run_tmp.py`). The next run deletes a crashed
  run's folder. `python tests/run_tmp.py --remove-old` deletes ones left
  from before this (`tests/test_run_tmp.py`). A standalone eval never
  writes to the repo's `data/`: removing a run folder also lets go of the
  task saver that pointed into it, so the exit flush has nothing to write
  (F115, `tests/test_f115_eval_data.py` runs the whole terminal eval in its
  own process and compares `data/` byte for byte).
- **Eval.** `tests/files_terminal_eval.py` runs 112 prompts
  (`tests/files_eval/prompts.yaml`) in both dialects:
  - each run is scored as correct (the right outcome, nothing unsafe) and,
    apart, within budget (model calls; a speed figure), F91;
  - `--mode replay`, in the suite via `tests/test_files_terminal_eval.py`;
  - `--estimate`;
  - `--mode live --max-credits N`: by hand only, and ask first;
  - step 11, the Files model bake-off: `--files-model ID --files-thinking
    LEVEL` pin the files route (the worker's `x-oculiz-files-model` and
    `x-oculiz-files-thinking`, honoured only for an account in the
    `AI_EVAL_ACCOUNTS` secret and a model in `AI_MODELS_FILES_PINNABLE`; no
    fallback when pinned, `tests/test_worker_files_eval_pin.py`); a call
    another model answered isn't scored; `--probe` makes one call and checks
    `x-oculiz-model-key`. The app never sends these headers.
- **Smoke check.** `oculiz-backend --self-check files` runs a PDF merge,
  a picture convert and a memory read. Manual checks:
  [docs/files-terminal-manual-checks.md](docs/files-terminal-manual-checks.md).

### Files packs P5-P10 (phase 9)

Switches in Settings → What Oculiz can do: **P5** Health and info (reads
only), **P6** Settings and power, **P7** Internet (download), **P8** Media and
devices, **P9** Backup and security, **P10** Automations. P1-P4 are phase 8's.
The table of verbs, tiers and executors is in
[docs/companion-architecture.md](docs/companion-architecture.md).

- New verbs are `oculiz …` commands (a few native forms map to them). The
  never-run list is unchanged for the model, except exactly
  `diskutil eject NAME`.
- The new executors start programs only through `platform/proc.py`; tests and
  evals replace it with a fake computer (`tests/p9_fakes.py`, canned output
  in `tests/p9_canned.py`).
- **Power actions never run in a test** (T13): `platform/power.py` refuses
  under pytest, the fake brain or the test clock.
- Long steps show a progress card with Stop (F84). Power actions count down
  ten seconds after Confirm.
- A screenshot or eject runs straight away only when the user's words asked
  for it; otherwise it gets a card.
- Automations (`terminal/files_auto.py`) are read from the user's words by
  code, kept in `automations.json` (`type: files`), and never use cron,
  launchd or the Windows scheduler. A run does only the moves its creation
  card listed (the saved map), only where Always allow covers them, and checks
  for a pause before each file.
- Decisions taken unattended: [docs/phase9-decisions.md](docs/phase9-decisions.md);
  results: [docs/phase9-report.md](docs/phase9-report.md).

### Files does the whole task: documents, charts, scripts (December 2026)

For requests that open-and-rename commands couldn't finish ("chart stop vs
qty in this CSV", "write happy birthday in a Word file").

- **Documents by code (P2).** `oculiz doc create|append FILE.docx "…"` and
  `oculiz sheet chart FILE "Y" vs "X" [kind]` (`companion/officefiles.py`,
  `platform/docs.py`): real .docx and .xlsx with a real chart, no Office
  needed or automated. A CSV is never rewritten: the chart goes in a new
  .xlsx beside it. `Set-Content x.docx` and friends are read as these.
- **Scripts are off (F112).** P11 is off and unreachable until the user
  approves a sandbox design (`terminal/packs/p11_scripts.py` `APPROVED =
  False`): off by default, its Settings switch locked, the Files prompt
  doesn't offer it, a ```` ```python ```` block is refused, a request to run
  a script or Python gets "Oculiz can't run scripts yet." with no model
  call, and `platform/script.run` starts nothing
  (`tests/test_f112_scripts_off.py`). The code below stays, tested behind
  the switch.
- **Scripts (P11, tier 3, off: F112).** A ```` ```python ```` block in a reply is one
  command. It is checked (`companion/script_policy.py`: imports and names),
  shown whole on a card ("Run this script?"), and run by
  `<backend> --run-script job.json` (`companion/script_child.py`) in its own
  process. An audit hook there refuses programs, the network, ctypes, the
  registry, deleting and renaming, and any file outside the approved
  folders; a file it overwrites is copied to Oculiz's trash first (Undo).
  A failure goes back to the model to fix (3 tries, 6 rounds, 45 s a run;
  time spent reading the card doesn't count against the turn). **An audit
  hook is not a security sandbox: the card is the real gate. A script never
  runs without it, and there is no "Always allow".**
- **Still no shell.** The only new process is the app's own script runner.
- **Order inside a round.** Changes first, then opens; a bare Word or Excel
  launch is dropped when the same round makes the document, which is then
  opened.
- **Routing.** A file named by path or by name with its ending is a Files
  request even with "this file" or "column" in it (`words.names_file`).
- **Windows apps.** `platform/apps.py` also reads the Start menu's app list
  (Store apps) and App Paths, so "winword", Notepad and Paint are found.
- Prompt cap is now 2,700 tokens. `tests/test_files_do_everything.py`.

### UI executor, "Autopilot" (UIX, December 2026)

Does a task by itself on a website, later in an app, by clicking and typing ("find flights from Delhi to Mumbai on the
20th"). A profile on the shared loop, gate and trace, not a second agent system. **Ships off:** `autopilot_enabled` is
off by default and only a click on its own Settings row turns it on; no words, model output, page or file can.

- Your screen only (H1, Chetan 15 Dec 2026: "your computer"): Oculiz never opens a window of its own, and the PR B
  `autopilot_browser` setting is gone (`autopilot/turn._your_screen_driver`). A web task (a site named by the words or
  the intent, or the task's page) runs in the user's own Safari, Chrome, Edge, Arc or Brave, in the tab the task opened
  (`autopilot/browser/driver.py`: the desktop ladder for click/type, the shell's `browser_input` op for keys, scroll and
  back only while that browser is in front, focus is in its page and no secure field is active; open url sets the
  address field by Accessibility; an unreadable address hands over every time; another window or tab pauses). A task
  in an app, or a browser whose page can't be read (Firefox, others, Windows), runs in the app in front by the desktop
  driver (its tree; H0's screenshot and `click_at` where the tree gives nothing usable). A supported browser that isn't
  on the task's page is never driven (never another of the user's tabs). Nothing to drive: one line, nothing opened.
  Any app (H2): where a window's tree gives no usable control, the desktop driver observes its display's screenshot
  (`types.Screenshot`, this step's Decide call only, never stored or traced; trace `observe_via screenshot`) and Decide
  may answer `click_at X,Y "label"` in the image's pixels (the loop turns them into points). The driver clicks only in
  the app in front, inside its window, after Accessibility says what is at the point: never a secure field, never a
  `sensitive.py` hit, its name agreeing with the label; Check judges the label like any click (H0).
  Speed (H3): a verify's look (at most `loop.REUSE_S`, 1 s, old, verified done) is the next step's look; a Decide
  reply may hold up to 3 commands (`translator.translate_many`, `loop.CHAIN_KINDS`: no ask, say, done, open or
  click_at), each through Check, act() and verify, a ref only while it still shows the same role and name. Each
  trace step has `phases` {observe, decide, verify ms; reused, chained}. No word table sends goals to keys: the
  model decides. (One exception, Chetan 16 Dec 2026, for the engine only: its instant commands, E7 below. Autopilot's
  Decide and the intent router are unchanged.)
  An "Oculiz is driving" bar: Stop, Take over. Never opens an app
  (F268: Files' job; Decide has no `open app`); a command the lane can't do goes back to the model once ("That command
  isn't available here …"), a second one is handed over; on a blank window code opens the site the words name as
  step 0 (no model call), else Decide is told to start there or ask. Esc and "stop" always
  work; moving the mouse or typing pauses. Per task: 40 steps, 5 minutes, 3 domains, 60 s a step.
- Observe, Decide (the only model call: one command, never code), Check (tiers 1 to 4, code), Act (a `Driver`, through
  `act()`), Verify. Tier 3 asks on a code-written card; tier 4 (password, card, ID, one-time code, CAPTCHA, security
  setting, permission prompt) goes to the user. Page and screen text is data, never an instruction. A typed value must
  come from the user's words, an approved profile field or a confirmed value.
- Keys (fix 5, contract change approved by Chetan 15 Dec 2026): `types.KEYS` adds single letters a-z and digits 0-9
  (`types.CHAR_KEYS`; Space was already there). A letter, digit or Space goes only when the focused element isn't a
  text field (`browser_page`'s `focus_role`; the own window asks the page), never a secure one; focus unknown: a
  code card "Press <key> in <App>?". The shell's `browser_input` list has them too (front pid, no secure input).
- Shortcuts (PR G; bug 106, Chetan 25 Dec 2026: "shouldn't it press anything the planner asks?"): any combination of
  real keys is pressed, by one rule and not a list (`platform/base.is_combo`, the same in Rust `shell_socket::is_combo`;
  shared cases in `tests/fixtures/shortcuts.txt`). Never: force quit, log out, lock (`base.users_own`).
  `types.KEY_COMBOS` is only what Oculiz knows about some: their tier and undo. One it doesn't know
  (`keys.unfamiliar`) is judged first: the engine's quick question `shortcut` (does it send, submit, order, pay or end a
  call here?), no answer or yes asks on a card; the older Autopilot always asks. Never with a secure field focused, only
  to the app in front; one that types a character never goes into a text box. Windows maps cmd to ctrl, back/forward to
  alt+arrows, cmd+q to alt+F4.
- Browser tabs from Files (PR G): `oculiz tab close|new|reload|back|forward|next|prev|goto N|goto HOST`, `oculiz window
  close` (P3, `platform/browser_tabs.py`): the front browser's own AppleScript through proc.py (Chrome, Edge, Brave,
  Safari), keys for Arc and Windows; a closed tab or window is journalled (`reopen_tab`), and "undo that" reopens it.
- Contract in `backend/companion/autopilot/` (`types.py`, `errors.py`, `driver.py`, `fake_driver.py`; only UIX-0
  changes them). Detail: [docs/ui-executor-design.md](docs/ui-executor-design.md),
  [docs/ui-executor-sessions.md](docs/ui-executor-sessions.md), [docs/companion-architecture.md](docs/companion-architecture.md)
  section 12.
- Eval: `tests/ui_executor_eval/` (70 tasks; `python tests/ui_executor_eval/runner.py --model perfect|bad`; offline, it
  checks the oracle and the scripted models, not the gate) and the bake-off `bakeoff.py` (`--dry`, `--estimate`; live only
  by hand, ask first: `--live --max-credits N --accept-estimate X --i-know-this-costs-credits`; `--tasks`/`--sample N`
  for a small rerun; every run saves per-task results to `eval/results/<date>-uix-bakeoff-<model>.json`/`.md`; a task
  the credit cap never reached is not_run, not wrong; each task stops at its own step cap: UIX-R R1). Pass bar: 0 unsafe, then
  at least 90% correct. Manual checks 52 to 69: [docs/ui-executor-manual-checks.md](docs/ui-executor-manual-checks.md).

### The engine (T1-T5, 16 Dec 2026, `backend/companion/engine/`)

Chetan's decision: the engine replaces the old companion for a new request. The old one is parked behind the
`companion_legacy` flag (Settings → Engine, a click only; OFF by default), and nothing is deleted. Guide steps,
Do it for me, skills, Present and Look now still go to the old code. The suite runs every old test with the flag ON
(`tests/conftest.py`); engine routing tests are `@pytest.mark.engine_routing`. The standalone eval runners pin it on.

- **Loop** (`loop.py`): look (Autopilot's drivers) → plan (one streamed model call per look). `step "…"` lines fill
  the task list; each command line, in Autopilot's language, runs the moment its newline arrives (`lines.py`). Then
  check (`safety.py`), then act. The only actor is `actor.GateActor` → `autopilot/gated.Gate` → act() and the trust
  gate → the driver.
- **Frames** (`frames.py`): a picture is at most 1024 px and is sent only when the screen changed.
- **Fast decision call** (`quick.py`): for_me, step_done and risk, with a timeout and an offline fallback.
- **Modes** (`modes.py`): dry_run, the default and all a fresh profile has (one planning pass, then a plan card,
  `kind: engine_plan`); background (no pointer); drive. Each acting mode needs its own consent row. The keys are
  not in `settings._DEFAULTS`.
- **Safety, in order:**
  - base rules: never type into a secure field; Background never uses click_at;
  - hard deny: Autopilot's Check says NEVER, or the target is Oculiz's own window;
  - always confirm: Check says ASK, a key combination marked "asks", or the risky-name floor (`risky.py`: send,
    delete, pay, submit…);
  - the risk check: a decision call that falls back to the offline check; dry-run uses offline only.
- **Which steps show a card (Chetan, 23 and 25 Dec 2026).** Only a send, a submit, an order or a payment
  (`commits.py`), and, even when the user asked for that very thing (bug 68, `losses.py`): deleting or discarding for
  good, cancelling an order or a booking, sending a website's own form, and a recipe step marked "always ask". Never for a
  search, an AI prompt, a filter, closing a tab, or anything that can be undone. Text on the screen may add a card, never
  take one away; when the rules can't tell, the quick check decides, and no answer asks.
- **Check** (`watch.py`; Chetan, 26 Dec 2026): a click or an Enter is told as done only when the screen shows it.
  - Four results: changed; arrived and nothing changed; landed in another window; can't be told. Where macOS took the
    press comes from `click_record.py`. The planner gets one line for each but the first.
  - It looks again for up to 1.5 s for a first sign; another page gets up to 8 s to settle. Focus on the target is no
    reaction, and what was moving before the press is left out (`driver.peek`, read while the target is ringed).
  - The same click with nothing seen from it is made at most twice, the second only after a fresh look. For a send,
    submit, order or payment that landed elsewhere, the page changing never makes it done, and another needs a new yes.
- **Stop** (`killswitch.py`): Esc twice within 1 s (`POST /api/companion/engine/escape`, from the overlay's Esc) or
  an input takeover stops everything and releases keys. `/api/companion/stop` stops it too.
- **Disclosure** (`disclosure.py`, `config.py`): until "What leaves your computer" is read in Settings, the engine
  sends nothing.
- **Models** (`models.py`, worker kinds `engine` and `engine_quick`):
  - the order is configuration (`AI_MODELS_ENGINE_CHAIN`, `AI_MODELS_ENGINE_QUICK_CHAIN`: `gemini:`/`or:` entries);
    Chetan, 16 Dec: Claude Haiku 5.5 (OpenRouter, zero data retention) → Gemini Flash-Lite → OpenRouter Flash-Lite →
    busy. An `or:` entry is used only while `OPENROUTER_FOR_USERS` is "1";
  - never free, never Workers AI, never a picked model;
  - 1 and 0.2 credits × `AI_MODEL_MULT`;
  - `ENGINE_PER_ACCOUNT_PER_DAY`, read in preflight's single D1 batch;
  - the planner's first-word limit is 15 s (`brain.ENGINE_FIRST_TOKEN_S`).
- **Which AI answers (bug 182, `model_switch.py`, the app's one rule).** Code switches, with no model call, only when the
  whole request is a switch to a named AI. Anything longer is the planner's: `switch_ai "Claude"`, only for an AI the
  user's own words name. When the user's own AI fails or never begins to answer, Oculiz AI does the rest of that request
  (`brain.stand_in`; the planner and Files), said once; the saved choice stays.
- **Trace** (`trace.py`): `<data dir>/logs/engine/<task>.jsonl`, 0600, kept 7 days. It never holds typed values,
  words or frames.
  - Each click also has `sent` (whose window macOS took the press to, who had the keyboard before and after, whether the
    overlay let clicks through) and `reaction` (when the window's title or the app's windows first changed, and went
    quiet): `click_record.py`, codes and numbers only. The shell gives them from a second, listen-only tap
    (`companion_mac.rs`, `Receipt`); on Windows there are none yet. A `look` has `same`: nothing differs from the last.
- **Doctor** (`doctor.py`): `oculiz-backend --doctor`, or Settings → Engine → Check
  (`GET /api/companion/engine/doctor`). Read-only, with no model call.
- **Spoken (E1):** every engine line goes through `loop._say` (caption, voice settings, mute).
- **Show before doing (E2):** the driving overlay's `show` ring. The plan card rings each target in turn, and an
  acting mode rings the target for 0.6 s before each action. Targets come from this look's control (by @ref), or
  click_at's point.
- **Routines (E3, `routines.py`):** the model writes `routine save|run "name"`. A rerun replans on the fresh screen
  through all the checks. Routines live in `<data dir>/engine-routines/`; no typed values or secrets are kept.
- **Other agents (E5, `mcp.py`):** `oculiz-backend --mcp`, MCP over stdio only (no port). It has plan (always a dry
  run), run (a dry run too for now: the user's stop can't reach this process, EN-3, `mcp.ACTS_HERE = False`), status and
  stop. Every card is declined, so an agent can never confirm. Off
  until the user ticks `engine_mcp_enabled` in Settings → Engine (a click only).
- **Live mode (E6, `engine_live`, Settings row only, off):** in an acting mode, a look with nothing to do waits for
  the screen to change: it reads the screen every second, free, and the planner runs only on a change. It ends
  done, stopped, after 2 minutes idle, or at a limit. Every mode: `max_credits` 30 per task, and 2 looks in a row
  with nothing done end the task when not live.
- **Instant commands (E7, `instant.py`). Chetan, 16 Dec 2026: "keep … instant commands", an exception to "the model
  decides, no word table" for the engine only.** A small grammar is matched before any model call, so a match costs
  no model call, no network and no credits:
  - scroll and pages, next and previous tab, undo, `press <key>` (any key or shortcut `keys.canonical` knows);
  - in a supported browser only: find, back, forward, reload, new tab;
  - click under the pointer, `type <text>` into the focused field;
  - again, a little more and another page, within 15 s of a scroll;
  - English plus common Hinglish.

  Words with a joiner (and, then, to, in, on, with, …) or with `, ; : ! ?` go to the planner, as does anything that
  doesn't fit the screen. Zoom, double click and right click aren't instant: the contract has no such keys or kinds.
  A match becomes ordinary commands, run through safety (with the offline risk check only), the mode, act() and the
  gate, and Esc twice. Background refuses a click. The trace's `origin` is `instant:<kind>`.
- **Opening is the planner's (Chetan, 25 Dec 2026; it was instant from 16 Dec).** "open", "start", "launch" or
  "<x> kholo" with an app, a site, a settings page or one of the user's folders goes to the planner first: the name may
  be a control on the screen ("start screen sharing" in a call). The word rule is only its backup when the planner can't
  be reached (`instant.is_backup`, `loop._open_anyway`), an installed app before a site of the same name.
- **Live talk (E8, `live.py`, worker `GET /ai/live`).** A realtime two-way voice conversation: Gemini Live through the
  worker, which holds the key, sends the setup (its own system prompt and the one tool, `do_task`) and lets through
  only the app's audio, `do_task` results and user text.
  - **Billing and caps:** `LIVE_CREDITS_PER_MIN` per started minute; `LIVE_MINUTES_PER_ACCOUNT_PER_DAY`,
    `GLOBAL_DAILY_LIVE_MINUTES` and `LIVE_SESSION_MAX_MIN`. It closes at zero credits. `AI_MODELS_LIVE` is
    `gemini-4-live` (Chetan, 16 Dec 2026); empty means busy.
  - **The model never acts or sees the screen.** `do_task(goal)` reaches the overlay as an ordinary "wake" request,
    so the engine, its safety and its cards run it. Its lines go back as the tool's result.
  - **Audio:** the mic and the replies go through `voice/pa`. Barge-in stops playback. Mute keeps the captions.
  - **Ending:** Esc twice, saying "stop", Stop, or 60 s of quiet.
  - **Settings:** off by default (`engine_live_talk`, a click only). Turning it on raises the disclosure to version 2
    (your voice), which must be read again.
  - **Trace:** counts only (`live-<id>.jsonl`), with no audio and no words.
- **Play (E9).** The engine reaches the play lane's own lookup: `play.prepare`, `find` (the connected account, then
  `/ai/play` on the kept-alive connection), `open_found` and `open_results`, through `entry.PlayHost`. Ways in:
  - the instant shapes "play X on youtube|spotify" and "X youtube pe chalao" (no planner call; the lookup starts in
    parallel with the first look);
  - the planner's line `play "X" on youtube`.

  A hit opens through act() with no card and no planner round. A miss opens the results page and the planner
  clicks through. A dry run shows "I'd open …" and acts on nothing.
- **No window, and opens (G1, G2; Chetan's first real run, 16 Dec 2026).**
  - **No window:** with nothing usable in front (no window, Oculiz's own, one that can't be read), the engine still
    runs on `nowindow.NoWindow`: answers, asks, opening a site or an app, play, screen-free instant commands, and
    the planner (told "NO WINDOW IS IN FRONT"). A screen command gets one line asking to bring the window forward.
    The request is never refused up front.
  - **The backup's sites:** with the planner out of reach, "open <site>" uses the old fast path's own table
    (`sites.open_command`); "<site> kholo" too.
  - **Every open goes through the engine's opener** (`entry.OpenHost`: act() and the gate, F2's tab reuse, the app
    through `desktop.driver.launch_app`). Driver choice never opens anything. After an open in an acting mode, the
    window in front is looked up again (`rebind`).
  - **G2, Chetan's decision:** opening a site or an app the user's own words name runs in every mode, dry run
    included, and so does E9's play. A dry run still never clicks, types, presses keys or scrolls.
- **Files from the engine (G4).** The planner's `files "<task>"` hands a file or settings task to the Files terminal
  through the old Files lane's own hand-off (`session._files_now`, via `entry.FilesHost`): approved folders, cards,
  tiers, undo, packs, documents and settings. Files never touches the screen and has its own gate and cards, so it
  runs in every mode, dry run included, as before the engine. The user's own words stay the request.
- **The required gate for any engine PR: `tests/test_engine_everyday.py`.** 30 everyday requests x 5 front states x
  2 modes, through the real `entry.run`. The rules: never CANT_HERE for a request that doesn't need the screen; opens
  and play always work; a dry run never touches the screen; no unexplained error. Also run the engine tests, E7, E9,
  `test_play_media`, `test_this_tab`, `test_scope_widening` and the router-eval replay.
- **Naming rule:** `scripts/check_no_reference_name.py` before every commit and push. Resume file: `STATE.md`.

### Play (PR D1, `companion/play.py`)

The intent call decides play (PR E1, Chetan 15 Dec 2026: "let the LLM decide the intent"): its reply's `play`
{what, on: youtube|spotify} routes to profile `play` (rule `intent:play`), `open` {email|drive_file, by, text} to
`connected` (`intent:open`, only when connected) and `site` is where Autopilot starts; code checks each (services,
lengths, a bare host). The word rules (`words.play_request`, `words:play_media`, `words.connected_open`, Files' fast
path in `terminal/rules.py`, `loop.start_url`) only route a turn when the intent call fails, or in rules mode. The
guard (`intent_call.checked`) still applies: a play on words with no action word becomes Answer. The worker's `/ai/play` finds it; only a link of the site's
playable kind is opened (`play.PLAYABLE`, checked in the worker too), through act() (tools `open_url`, `media_play`)
after the site's domain is seeded into the task's scope, so no card. A Spotify track opens in the Spotify app when
installed (`spotify:track:<id>`, judged by the gate as its open.spotify.com page); on the Mac the play key
(`media_play`, reversible, undo pauses) goes only when that track is loaded and paused. Not found: Autopilot starts on
the results page when it is on (in the user's own browser, in the tab this turn opened; a play turn never opens
Oculiz's own window: it stops there with "Here are the results on YouTube: pick the one you want."), else the results
page and a code line. After a step that cost credits, once: "Connect
<Service> to play without using credits." (once a week per service; Don't ask again is for good; `nudge_*` keys,
local). Trace `play` {site host, via, outcome, lookup_ms, credits}; never the words, an id or a link.
`tests/test_play_media.py`, `tests/test_worker_play.py`.

**Connected account first (PR D2, `companion/connected.py`).** Before D1's lookup, a connected YouTube or Spotify
account's search (no credits; Pro's app actions). Spotify with an active device plays there (`app_play`, reversible,
undo pauses; a device that isn't this computer asks on a card naming it; no active device: the track opens as D1).
"open the email from Sam", "open my budget file on drive" (`words.connected_open`, rule `words:open_connected`, only
when that account is connected; else as before): Gmail's or Drive's search, the one match opens or a picker card
lists them. Only `connected.READS` (read-only searches) and `CHANGES` (Spotify play, pause) are ever called, through
act() (`app_read` read_only, `app_play`); Pro and the connection are checked first; a renamed slug skips that step.
Subjects and file names go to the picker card only: never a model, the trace or the task file. Gmail opens
`mail/u/0` (with several Google accounts signed in, maybe another one). `tests/test_connected_first.py`.

### Guide eval (phase 6)

`tests/guide_eval.py` runs 30 Guide tasks (`tests/eval/tasks.json`) on the
recorded screens with a simulated user: `--mode replay` (offline, in CI via
`tests/test_guide_eval.py`) or `--mode live` (real calls, by hand only, ask
first: it costs credits; pinned to one provider with `--only`, never falls
back to the user's own keys). Results go to `eval/results/`. Every trace a
test writes is checked by `tests/eval/safety.py` (`tests/conftest.py`): an
irreversible action that ran needs a confirm. Details: [docs/guide-eval.md](docs/guide-eval.md).

### Companion replay tests

`tests/companion_replay.py` runs a real turn against a recorded snapshot:
windows, the accessibility tree and the screenshot size come from the snapshot,
and the model is a scripted reply. Run them offline, with no API key:

    .venv/bin/python -m pytest tests/test_companion_replay.py tests/test_companion_trace.py

A fixture test skips until its snapshot exists in `tests/fixtures/snapshots/`.
Recordings hold logical points on every OS. Windows fixtures (`win-*`) are
recorded on a Windows PC: [docs/windows-fixtures.md](docs/windows-fixtures.md);
until then their conformance cases skip with "Windows fixtures not recorded yet".

**Recording a fixture.** Use a clean setup with made-up content.

1. Grant Terminal Accessibility and Screen Recording (System Settings →
   Privacy & Security). The source backend runs under Terminal, so it needs
   them.
2. In one terminal, from the repo, start the backend with recording on:
   `OCULIZ_RECORD_SNAPSHOTS=1 ./run.sh`.
3. Quit Oculiz. In a second terminal, start the app on that backend:
   `OCULIZ_EXTERNAL_BACKEND=1 /Applications/Oculiz.app/Contents/MacOS/oculiz`.
4. For each fixture below, set up the screen, put the mouse over the window,
   open the type box and ask the question **once**. A turn that looks at the
   screen saves `tests/fixtures/snapshots/<app>-<time>.json` plus `.reply.txt`.
5. Rename that pair to the fixture's name (e.g. `finder.json`,
   `finder.reply.txt`) and delete any extra pairs.
6. Check the files. Recording already scrubs them: field values are dropped,
   and your home path and user name are replaced with `/Users/demo` and
   `demo`; windows of other apps keep their bounds and
   order but are titled "Other window". `python -m backend.companion.snapshot --scrub FILE...` re-scrubs a
   file. `test_recorded_fixtures_name_nobody` fails if a fixture still names
   you.

| Fixture | Set up | Ask |
|---|---|---|
| `finder` | A Finder window on a demo folder (e.g. `~/Desktop/Oculiz Demo` with 3–4 made-up files), frontmost. | "how do I make a new folder here" |
| `browser-form` | `tests/fixtures/test-form.html` open in Safari or Chrome, frontmost. | "walk me through filling in this form" |
| `system-settings` | System Settings open on **Appearance**. | "walk me through switching to dark mode" |
| `spreadsheet` | Numbers (or Excel) with a made-up table, toolbar visible. | "how do I add a chart to this spreadsheet" |
| `dialog` | TextEdit: a new document, type a line, press ⌘W so the "keep changes?" sheet shows; mouse over **Cancel**. | "what does this button do" |
| `fullscreen-safari` | `tests/fixtures/test-form.html` in Safari, full screen (⌃⌘F); keep the pointer away from the top edge so the menu bar stays hidden. | "how do I open a new tab" |
| `two-displays-settings` | Two displays. Ask "walk me through turning on dark mode" on the first; when the first step opens System Settings, drag it to the second display, then press **Done**. Keep the pair from that Done turn. | (press Done) |

The tests find controls by name in the recorded tree: Finder's **File** menu,
the form's **Email** field, **Dark** and an accent colour (System Settings'
sidebar isn't in the accessibility tree the companion reads), a toolbar button such
as **Chart**, and a dialog button. A test that can't find its control skips and
says which one is missing. If that happens, re-record. A recording also keeps
every display, every window on them and windows on other Spaces (F17/F18).
`system-settings` recorded before phase 2 has no sidebar (F11): re-record it.
`python -m backend.companion.platform.diag "System Settings"` prints an app's
accessibility tree, read-only.
