# Oculiz companion — code map

How today's companion code lines up with the approved design in
[companion-architecture.md](companion-architecture.md). Code is named by
**file and function** (no line numbers), so this map survives edits. When a
phase moves a function, update its row here.

Snapshot taken on branch `companion/p1-loop` at commit `4f5c9f2`; phase 0
(branch `companion/p0-trace`) added `trace.py` and `snapshot.py`.

## Contents

1. [How a turn flows today](#1-how-a-turn-flows-today)
2. [Module by module](#2-module-by-module)
3. [Where today's code already does what the design describes](#3-where-todays-code-already-does-what-the-design-describes)
4. [Where it conflicts with the design](#4-where-it-conflicts-with-the-design)
5. [OS calls made outside a platform module](#5-os-calls-made-outside-a-platform-module)

---

## 1. How a turn flows today

```
Rust shell (companion.rs / companion_mac.rs)
  keyboard + mouse hook ─▶ run_worker ─▶ Tauri events ("hold", "tap", clicks…)
                                              │
frontend/companion.js  beginTalk / openTypeBox / onWake ─▶ runTurn()
                                              │  POST /api/companion/turn (SSE)
backend/companion/routes.py  turn() ─▶ session.run_turn()
  produce():
    prepare()                window + monitor + cursor (displays.*)
    transcribe()             faster-whisper, if voice
    intent.*                 model switch / bye / teach / skill / retry
    decide "see"             intent.needs_screen, follow-up, guide, look flag
    capture.capture() + _raw_controls() (uia.* → ax.* on macOS)
    brain.resolve()          which tool + model
    prompt.context_block()   per-turn facts + CONTROLS list → user message
    brain.stream()           model answers in the script protocol
    script.ScriptParser      say / ring / target / plan / step / handoff …
    handle()                 events to the overlay; Guide state; handoff to jobs
    speech.LineSpeaker       voice, line_start/line_end timing
  ─▶ SSE events ─▶ companion.js onEvent() draws marks, speaks, waits for click
  user clicks target ─▶ continueGuide() ─▶ next run_turn(continue_guide=True)
  "Do it for me" ─▶ invoke("companion_click") (Rust click_at) ─▶ continueGuide()
```

Model calls go to whichever AI the user connected (`backend/clients/`). The
built-in "Oculiz AI" goes through the Cloudflare worker, which puts Gemini first
when a screenshot is attached.

---

## 2. Module by module

Each entry lists: what it does, its main functions, what calls it, and
**what it becomes** in the new design.

### `backend/companion/session.py`: one companion turn

What it does: runs a turn end to end as an async stream of events for the
overlay. It owns the module-level state `STATE` (`CompanionState`): chat
history (last 6 turns, cleared after 15 minutes idle), the current `Guide`,
the screenshot-permission flags and the model choice per mode.

| Function / class | What it does |
|---|---|
| `run_turn` | The turn. Its inner `produce()` covers transcribe → intent shortcuts → skill step → decide whether to look → capture + controls → pick model → build prompt → stream → `handle()` each script command → speak → save history and activity. |
| `run_turn.produce.handle` | Acts on each parsed command: `say` → line + voice; marks → `_snap` + `mark` event; `target` → Guide state + trail; `plan`/`step`/`wait_for_user`/`done`; `copy` → `_set_clipboard`; `open_url` → `webbrowser.open`; `handoff` → `agents.jobs.start`; `need_screen` → look and ask again. |
| `run_turn.produce.auto_mark` | Rings a control that a spoken line names but the model didn't draw. |
| `prepare` | Records the foreground window, the window under the cursor, the monitor and, optionally, a screenshot when the user starts. |
| `transcribe` | Whisper speech-to-text with an "Oculiz" vocabulary hint. |
| `_raw_controls` | Picks up to 3 windows plus popups (`displays.app_windows`, `popup_windows`), reads their accessibility trees (`uia.elements`), drops window-frame buttons and covered controls, then prioritises the rest by the question. |
| `_controls_for` | Numbers the controls and converts them into screenshot coordinates. |
| `_snap` | Snaps a model's ring/target box onto the real control there (`uia.clickable_at`, `uia.should_snap`). |
| `_control_named_in` | Finds the control a spoken line names. |
| `_skill_fast` | Replaying a taught skill: reads only that app's windows, matches the step's control and skips the screenshot. |
| `_set_clipboard` | Writes the clipboard: Win32 through `ctypes`, macOS through `macos.set_clipboard`. |
| `_focus_window` | Which app window this answer is about, so the overlay can hide its marks elsewhere. |
| `_keep_present_shot`, `_fingerprint` | Present mode: keeps the screenshot in the Library, skipping unchanged screens. |
| `_activity` | Writes the turn's line in the Activity log (`hub.log_activity`). |
| `_friendly_error` | Turns provider errors into plain words. |
| `Guide`, `Prepared`, `CompanionState` | Walkthrough state, start-of-turn context, session state. |

Called by: `routes.turn` (`run_turn`), `routes.listen_start` and
`routes.prepare` (`prepare`), `routes.stop`/`models`/`set_model`/`config_info`
(`STATE`).

**Becomes:** split across the design:

- The skeleton of `run_turn` (observe → decide → act → check) becomes the
  **shared loop**.
- The "should we look" logic becomes part of the **router**.
- `Guide` and the plan/step/target handling become the **Guide profile**.
- `STATE.history`, `Guide.plan`/`current` and `last_trail` become the **task
  context**.
- `_raw_controls`, `_controls_for` and `_snap` become platform-layer calls
  (`windows`, `snapshot`, `element_at`) plus a coordinate helper.
- `_set_clipboard` moves into the **platform layer**.
- `timings` and `_activity` become the **trace**.

### `backend/companion/trace.py`: the turn trace (phase 0)

What it does: one JSON line per companion turn in
`<data dir>/logs/companion-trace.jsonl`, written by a background thread.
Local only (never uploaded, not the Activity log). Prices for providers other
than Oculiz AI are in `backend/companion/prices.json`.

| Function / class | What it does |
|---|---|
| `Trace` | Built by `run_turn`: `set_path` (path → `PROFILE_OF` profile), `set_model`, `attempt_failed`, `step`, `line_control`, `finish`, `submit`. |
| `redact_args` | Script-command arguments without text: lengths, counts, numbers, control ids, URL host. |
| `cost_of`, `price_for`, `prices` | Credits for Oculiz AI; USD from the price table otherwise; `None` when unknown. |
| `write_line`, `flush`, `_Writer` | The writer thread (rotates at 10 MB). |

Called by: `session.run_turn`. **Becomes:** the shared loop's trace (design section 9).

### `backend/companion/snapshot.py`: recorded snapshots (phase 0)

What it does: with `OCULIZ_RECORD_SNAPSHOTS=1`, saves what a looking turn
read (windows, popups, `uia.elements` answers per window, monitor, cursor,
screenshot size) and the model's reply, scrubbed (field values dropped; home
path and user name replaced). `Recorder` is filled by
`session._raw_controls(rec=)`. Used by `tests/companion_replay.py`.

**Becomes:** the recorded snapshots the platform layer's shared test suite
runs on (design section 8).

### `backend/companion/script.py`: the script protocol

What it does: defines the line protocol the model answers in, one call per
line (`say`, `point`, `ring`, `box`, `arrow`, `num`, `underline`, `note`,
`card`, `target`, `wait_for_user`, `step`, `plan`, `next`, `done`, `handoff`,
`copy`, `open_url`, `title`, `need_screen`), and parses it with `ast`. It never
executes anything. Controls can be named by number (`ring(#12, "Export")`).
Prose becomes `say`.

| Function / class | What it does |
|---|---|
| `SIGNATURES`, `MARKS` | The allowed commands and their parameters. |
| `ScriptParser.feed`, `.close`, `._line` | Streaming parser: one `Command` per finished line; multi-line calls are buffered; dropped lines are kept in `.dropped`. |
| `parse_call`, `_jsish_to_py`, `_refs_to_tokens` | Turns one line into `(name, args, kwargs)`, accepting JS-style literals and `#n` references. |
| `build` | Validates and clamps one call into a `Command`, in screenshot coordinates. |
| `_build_ref`, `resolve`, `match_control`, `control_at`, `_spot_fallback` | Resolves `#n`, labels and bare spots to a real control's box. |
| `prose_to_say` | Turns stray prose into speech. |
| `Canvas` | Screenshot size plus the control list used for clamping and resolving. |

Called by: `session.run_turn` (`ScriptParser`, `MARKS`); tested by
`tests/test_companion_script.py`.

**Becomes:** the **Guide profile's** output format (its "tools" are the
drawing and step commands). `handoff`, `copy` and `open_url` become **tool
calls** that go through the trust gate. The protocol idea (parse, never
execute) carries over to every profile's tool-call parsing.

### `backend/companion/ax.py`: macOS accessibility walk

What it does: the macOS counterpart of `uia.py`, with the same functions and
output, built on the Accessibility API through pyobjc. It walks each tree
breadth-first, with a time budget and caps (`MAX_VISITED`, `MAX_DEPTH`), on one
worker thread. Coordinates are global points.

| Function | What it does |
|---|---|
| `elements` | Visible controls of a window (`_collect`, `_walk`, `_item`, `_read`), including the menu bar. |
| `element_at`, `clickable_at` | The element at a point, or its nearest clickable ancestor (`_element_at_point`, `_clickable_ancestor`). |
| `value_at`, `set_value_at` | Reads or sets a field's value (`AXValue`). |
| `trusted`, `warm_up` | Accessibility permission check; pre-warms the pool. |
| `_app`, `_window_for`, `_attr` | Gets an app by pid (from `macos.WINDOW_PID`) and matches its AX window to a CGWindow rectangle. |

Called by: nothing directly. `uia.py` rebinds `warm_up`, `elements`,
`clickable_at`, `element_at`, `value_at` and `set_value_at` to these when
`sys.platform == "darwin"`.

**Becomes:** the macOS implementation of the **platform layer's** `snapshot`,
`element_at` and `perform` (set value). An AX "press" action doesn't exist yet;
escalation needs it.

### `backend/companion/uia.py`: Windows UI Automation (and the dispatch point)

What it does: Windows UI Automation through `comtypes` on one MTA thread. It
returns a compact list of visible controls (name, kind, rectangle, value,
state) and snaps model boxes onto real controls. At the bottom of the module,
on macOS, it swaps its public functions for `ax.py`'s, so callers import
`uia` on both platforms.

| Function | What it does |
|---|---|
| `elements`, `_collect` | Breadth-first walk of a window's tree within a time budget. Grids and tables aren't entered. |
| `element_at`, `clickable_at` (`_element_at`, `_clickable_at`) | The control at a point. |
| `value_at`, `set_value_at` | Reads or sets a field's value (ValuePattern). |
| `prioritise`, `query_words`, `_stem` | Keeps the controls the question names when there are too many (shared, not OS code). |
| `iou`, `should_snap` | Decides whether a model box and a real box agree (shared, not OS code). |
| `timed` | Small timing helper. |

Called by: `session._raw_controls`, `session._skill_fast`, `session._snap`,
`session.run_turn` (`set_value_at` for skill "type" steps), and backend
start-up (`backend/main.py` calls `warm_up`).

**Becomes:** the Windows implementation of **platform** `snapshot`,
`element_at` and `perform`. `prioritise`, `iou` and `should_snap` are not OS
code; they move to a shared helper above the platform layer. The
`if sys.platform == "darwin"` rebinding is replaced by the platform
interface.

### `backend/companion/displays.py` + `backend/companion/macos.py`: windows, monitors, cursor

`displays.py` is Win32 through `ctypes` (monitors, DPI awareness, cursor,
foreground window, window at a point, top windows and popups on a display).
Each public function delegates to `macos.py` when `IS_MAC`. `macos.py` is
pyobjc/Quartz (CGWindowList, display bounds, cursor, Accessibility/Screen Recording checks), plus `pbcopy` and `open` subprocesses. It
maps Mac app names to the Windows process names Oculiz keys things on, and
keeps `WINDOW_PID`, `WINDOW_RECT` and `POPUP_HWNDS` for `ax.py`.

| Function | Platforms |
|---|---|
| `monitors`, `cursor_pos`, `monitor_at`, `enable_dpi_awareness` | `displays` (Win) → `macos.monitors`, `macos.cursor_pos` |
| `foreground_window`, `window_at`, `app_windows`, `popup_windows` | `displays` (Win) → the `macos.*` functions of the same name |
| `macos.set_clipboard` | macOS only |
| `macos.permissions`, `macos.open_settings` | macOS only (Screen Recording / Accessibility / Microphone) |
| `Monitor` | shared data class |

Called by: `session.prepare`, `session._raw_controls`, `session._skill_fast`,
`session.run_turn`, `capture.capture` (DPI), `routes.focus`,
`routes.cursor_monitor`, `routes.permissions`, `routes.open_permission`,
`prompt.app_name`.

**Becomes:** **platform** `windows`, plus monitor/cursor helpers. The
permission checks become a platform "health" call; the clipboard becomes
`input`.

### `backend/companion/capture.py`: screenshot

What it does: grabs one monitor with `PIL.ImageGrab`, scales it so the long
edge is 1280 px, and JPEG-encodes it. `Shot` converts between screenshot and
screen coordinates (`to_shot`, `to_screen`). The overlay hides itself from
capture through the Rust shell (`set_capture_hidden`).

Called by: `session.run_turn`, `session.prepare`, `session._skill_fast`
(`scaled_size`, `Shot`).

**Becomes:** **platform** `capture` (the Rust `set_capture_hidden` half
included). `Shot`'s coordinate mapping is the bridge between screenshot space
and the interface's logical points.

### `backend/companion/intent.py`: word patterns

What it does: regex classifiers on the user's words: `needs_screen`,
`wants_guide`, `is_done`, `is_retry`, `is_yes_look`, `wants_teach`,
`skill_request`, `model_command`.

Called by: `session.run_turn`.

**Becomes:** the cheap first stage of the **router** (lead profile + capture
or not). `needs_screen`/`is_yes_look` map to the router's screen decision, and
`wants_guide` to choosing Guide.

### `backend/companion/prompt.py`: instructions and per-turn context

What it does:

- System prompts: `SYSTEM` (with screen), `SYSTEM_BLIND` (no screen) and
  `SYSTEM_PRESENT`, plus `GUIDE_HINT` and `ROUTE_HINT`.
- Per-turn context: `context_block` (screenshot size, cursor, active app,
  connected apps, the numbered **CONTROLS** list, Guide state) and
  `context_text` (no screen).
- Helpers: `computer_line` (tells the model the OS) and `app_name`.

Called by: `session.run_turn`.

**Becomes:** each profile's **instructions** setting: `SYSTEM` → Guide/Look,
`SYSTEM_BLIND` → Query. `context_block` becomes the code that renders the
observation and the task-context slice into the user message, marked as
data (see conflict C5).

### `backend/companion/brain.py`: model choice and streaming

What it does: picks the connected tool and model (`pick`, `best`, `resolve`,
`choices`, `alternatives`), keeps a cooldown for busy or out-of-quota models
(`note_busy`, `note_ok`, `_load_cooldown`/`_save_cooldown`), and streams with
first-token and gap timeouts (`stream`, `ModelTimeout`). `_fake_stream` is
for dev.

Called by: `session.run_turn`, `routes.models`, `routes.set_model`.

**Becomes:** the profile **model** setting (light/premium → a concrete
tool+model), used by the loop's decide step. Cooldown and fallback stay.

### `backend/companion/speech.py`, `recorder.py`, `wake.py`: voice in and out

- `speech.LineSpeaker` speaks one line at a time and emits
  `line_start`/`line_end`, so marks appear with their line (`say`, `finish`,
  `wait`, `stop`, `_run_streamed`, `_run_system`, `_speak_sapi`).
- `recorder.HoldRecorder` (`shared()`) is the hold-to-talk microphone.
- `wake.WakeListener` listens for "Hey Oculiz" (`match_wake`, `_detect`,
  `_check`) and publishes to `routes.wake_stream`.

Called by: `session.run_turn` (speech, recorder) and `routes` (recorder,
wake, dictation).

**Becomes:** the input/output channels around the loop, shared by all
profiles. They are not profiles themselves.

### `backend/companion/routes.py`: HTTP API for the overlay

What it does: the `/api/companion/*` and `/api/dictation/*` endpoints:
`turn` (SSE over `run_turn`), `listen_start`, `listen_cancel`, `level`,
`prepare`, `stop`, `focus`, `cursor_monitor`, `permissions`,
`open_permission`, `models`, `set_model`, `config_info`, `save_settings`,
`orb_position`, `wake_stream`, `wake_pause`, `overlay_log`,
`dictation_start`, `dictation_stop`.

Called by: `frontend/companion.js`.

**Becomes:** the request entry point into the **router**. The routes stay;
`turn` calls the router instead of `run_turn` directly.

### `backend/skills.py`: taught skills (watch me, replay)

What it does: records a demonstration (`record_start`, `record_click`,
`record_finish`) or keeps a finished walkthrough (`from_walkthrough`). It
replays a skill by matching each step's control by **name and kind**
(`match_control`, `find`) and producing a script (`step_script`,
`done_script`, `fallback_context`).

Called by: `session.run_turn`, `session._skill_fast`, the overlay's teach
flow through the skills routes in `backend/hub.py`.

**Becomes:** a **Guide profile** feature (with replay "Do it for me" as a
small **UI executor**). Its step matching is the first version of
**fingerprints**.

### `backend/agents/jobs.py`: background jobs

What it does: a tool-calling agent loop for long work, each job in its own
folder (`output/`, `tmp/`, `job.json`, `events.jsonl`, `report.md`).

| Function | What it does |
|---|---|
| `start`, `_launch`, `_run`, `_loop` | Creates the job; runs at most 2 at once; the loop runs up to 80 steps or 45 minutes, through OpenAI-style tool calls. |
| `_call_tool` | Dispatches `update_plan`, `run_command`, `write_file`, `read_file`, `list_dir`, `fetch_url`, `web_search`, `ask_user`, `app_find_action`, `app_run_action`, `finish`. |
| `_ask`, `reply` | Pauses with status `needs_you` until the user answers. |
| `_app_find`, `_app_run` | Connected apps through Composio. Asks first when `connected_apps.service.needs_approval(action)`. |
| `_finish`, `_compact` | Writes the result and `report.md`; shortens old tool output. |
| `pick_model`, `_client`, `_web_search` | Model for jobs (OpenRouter preference list, or OpenAI direct). |
| `subscribe`, `broadcast`, `log_event`, `events`, `list_jobs`, `load`, `save`, `recover_after_restart` | Storage and live events (job_started / job_plan / job_needs_you / job_done …). |

Tools and their guards live in `backend/agents/tools.py` (`SCHEMAS`,
`needs_approval`, `run_command`, `write_file`, `resolve`).

Called by: `session.run_turn` (the `handoff` command), the agents routes
(`backend/agents/routes.py`), automations.

**Becomes:** the closest thing today to the **shared loop** with tool calls.
It splits into the **Files** profile (file tools, folder-scoped) and the
**Apps** profile (`app_find_action`/`app_run_action`). `update_plan` and
`events.jsonl` are early forms of the **task context** and **trace**. `_ask`
is the confirmation path the **trust gate** will use.

### `src-tauri/src/companion_mac.rs`: macOS shell (event tap and input injection)

What it does: the macOS companion shell, compiled in place of `companion.rs`
through `#[path = "companion_mac.rs"] mod companion;` in `main.rs`.

| Function | What it does |
|---|---|
| `start` | Builds one overlay per display (`build_window`, `panel_class`, `follow_every_space`), starts the tap thread, worker and cursor tracker. |
| `run_tap_thread`, `on_event`, `on_flags`, `on_key` | A Quartz `CGEventTap`: talk chord hold/tap, double-tap, Esc, and clicks/scrolls while busy. Events tagged `OCULIZ_INJECTED` are ignored. |
| `ask_accessibility` | Accessibility permission prompt. |
| `run_worker`, `emit_all` | Turns hook events into Tauri events for the overlays. |
| `run_cursor_tracker`, `near_region`, `set_clickable` | Cursor polling; overlays are click-through except over their own UI. |
| `click_at`, `post_tagged`, `press_cmd_v`, `paste`, `pb_read`, `pb_write` | **Synthetic input**: a tagged mouse click ("Do it for me") and paste via the clipboard + ⌘V. |
| `frontmost_pid`, `activate_pid`, `remember_frontmost`, `set_focus` | Gives focus back to the user's app after the type box. |
| `set_capture_hidden` | Hides the overlays from screenshots (`set_content_protected`). |
| `read_displays`, `refresh_displays`, `place_on` | Display list and overlay placement. |
| `parse_chord`, `set_talk_chord`, `set_regions`, `set_busy`, `set_teaching`, `set_active`, `ready` | Called from `main.rs` Tauri commands. |

Called by: `main.rs` Tauri commands `companion_click`, `paste_text`,
`companion_regions`, `companion_busy`, `companion_teach`,
`companion_set_active`, `companion_focus`, `companion_capture_hidden`,
`companion_ready` and `set_global_hotkey`, invoked from
`frontend/companion.js`.

**Becomes:** the macOS half of **platform** `input` (stays in Rust, with the
`OCULIZ_INJECTED` tag), `watch` (event tap) and part of `capture`
(hide overlays). The overlay windows stay shell UI.

### `src-tauri/src/companion.rs`: Windows shell (hooks and input injection)

What it does: the Windows equivalent, with the same public API.

| Function | What it does |
|---|---|
| `run_hook_thread`, `keyboard_proc`, `mouse_proc`, `on_key` | Low-level `WH_KEYBOARD_LL`/`WH_MOUSE_LL` hooks, re-installed every 20 s. Injected input carrying `OCULIZ_INJECTED` in `extra_info` is passed through. |
| `click_at`, `inject_key`, `paste`, `with_clipboard`, `clipboard_text`, `set_clipboard_text` | **Synthetic input** through `SendInput`, tagged `OCULIZ_INJECTED`. |
| `set_capture_hidden` | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`. |
| `build_window`, `overlay_ex_style`, `hook_frame`, `overlay_wndproc`, `borderless`, `set_click_through`, `keep_overlays_placed`, `place_on` | Overlay windows. |
| `run_worker`, `run_cursor_tracker`, `read_displays`, `refresh_displays` | Same roles as on macOS. |
| `start`, `parse_chord`, `set_talk_chord`, `set_regions`, `set_busy`, `set_teaching`, `set_active`, `set_focus`, `ready` | Called from `main.rs`. |

Called by: `main.rs` (`#[cfg(windows)] mod companion;`).

**Becomes:** the Windows half of **platform** `input`, `watch` and part of
`capture`.

### `frontend/companion.js`: the overlay

What it does: draws marks (`drawMark`, `revealMark`, `penDraw`), shows the
bubble, plan bar and guide bar (`showGuide`, `showPlan`, `setPlanStep`), and
runs turns (`runTurn`, `onEvent`, `endTurn`). It also covers Guide clicks
(`continueGuide`, the `guideDoit` handler that calls
`invoke("companion_click")`), talk/type/wake (`beginTalk`, `endTalk`,
`openTypeBox`, `onWake`), dictation (`beginDictation`, `endDictation` →
`paste_text`), focus watching (`focusTick` → `/api/companion/focus`), teach
mode (`startTeach`, `endTeach`, `teachClick`), Present mode and the model
picker.

**Becomes:** the overlay renderer for whichever profile owns the screen. In
the design only the lead draws, and actions (the click) move out of the
overlay into the loop's Act step (see conflict C2).

### `worker/src/index.js`: Cloudflare worker (Oculiz AI proxy, with Gemini)

What it does: the Oculiz server, on a Worker + D1. Routing is in `route`.
For the companion, the relevant path is `POST /ai/v1/chat/completions` →
`aiChat`.

| Function / constant | What it does |
|---|---|
| `aiChat` | Builds a model plan: Pro paid models / free OpenRouter / Cloudflare Workers AI / capped paid. When the request has an image (`hasImage`) and today's Gemini budget remains, **Gemini goes first**. A model picked in the app goes ahead of the rest. Retryable statuses fall through to the next model. It charges credits and sets `x-oculiz-model`, `x-oculiz-model-key` and `x-oculiz-credits`. |
| `callGemini` | Gemini's OpenAI-compatible endpoint (`GEMINI_API_KEY`). |
| `callModel`, `callWorkersAI` | OpenRouter; Cloudflare Workers AI (the `AI` binding). |
| `MODEL_ROUTES`, `modelStatus`, `routeKey` | The picker's model line-up and availability (`GET /ai/v1/models`). |
| `identify`, `requireCredits`, `spendCredits`, `chatCost`, `bump`, `usedGlobal` | Account, credits and daily caps. |
| `actionsSearch`, `actionsRun`, `appsList`, `appsConnect` | Connected apps (Composio) for jobs. |

Called by: `backend/clients/oculiz_ai_client.py` (`OculizAIClient.complete`,
which reads `x-oculiz-model-key` into `answered_by`, used by
`brain.stream`/`session.run_turn`) and the Pro client. `cloud/` is a Python
mirror of the same paths.

**Becomes:** the **data** setting's "to whom" for the light model, and a
source of **trace** cost (`x-oculiz-credits`) and real model
(`x-oculiz-model-key`). It also backs the **Apps** profile (Composio). The
proxy itself doesn't change shape.

---

## 3. Where today's code already does what the design describes

| Design element | Today |
|---|---|
| Guide profile | `session.run_turn` + `script` (`plan`, `step`, `target`, `wait_for_user`, `done`) + `companion.js` `continueGuide`: one step at a time, waits for the click, re-looks after it. "Do it for me" exists. Questions mid-step are answered as an aside without losing the step (`aside` in `run_turn`, `asked` in `prompt.context_block`). |
| Query profile (no screen, one call) | Turns where `see` is false use `prompt.SYSTEM_BLIND` and `context_text`, with no screenshot. |
| Look profile | Turns with `see` true and no guiding: screenshot + CONTROLS list (accessibility tree). Present mode is a read-only look with no drawing. |
| Router decides capture | `intent.needs_screen`, a follow-up within 120 s of a look, `look`/`is_yes_look`, plus the model's own `need_screen()` → `look_now` re-ask. |
| Router asks a short question when unclear | Partly: `need_screen` / `pending_look` let Oculiz ask before looking. Nothing asks which profile is meant. |
| Shared task context, 15 min idle | `HISTORY_IDLE_RESET_S = 15 * 60` in `CompanionState.reset_if_idle` clears history and Guide. `Guide.plan`/`current`/`steps` is a plan with step status. |
| Findings as short text, never screenshots | `run_turn` sets `prep.shot = None` after the turn; history stores spoken text only. |
| Profiles that edit files only in approved folders | `agents/tools.resolve(write=True)` refuses writes outside the job folder. |
| Irreversible actions confirm | Jobs: `tools.needs_approval` (destructive shell commands), `connected_apps.service.needs_approval` (app actions), via `jobs._ask`. |
| Find controls by fingerprint, not pixels | Partly: skill replay matches by name + kind (`skills.match_control`). The model can point by control number (`#n`) instead of pixels. `_snap` re-finds the real control under a model box. |
| Synthetic input in Rust, tagged | `click_at`, `inject_key`/`press_cmd_v` and `paste` in both Rust files tag `OCULIZ_INJECTED`, and both hooks ignore their own events. |
| Platform layer with Mac and Windows implementations | Partly: `uia`↔`ax` and `displays`↔`macos` share signatures and output shapes; the Rust shell has one public API selected by `cfg` in `main.rs`. |
| Escalation: hand the step to the user | Skill replay: after 3 misses, `run_turn` emits `wait_for_user` ("do this one yourself and press Done"). |
| Model fallback | `brain.alternatives` + cooldown; the worker's own plan. |
| Trace | `trace.Trace` (phase 0): one local JSON line per turn with path/profile, model, tokens, cost, latency and redacted steps. Also `session.log` (`companion.log`), `hub.log_activity` (the Activity log, separate); job `events.jsonl`. |
| Light vs premium model | Partly: `run_turn` picks `gemini-flash` for guiding and `gemini-flash-lite` for questions on Oculiz AI; `ROUTE_HINT` lets the model suggest a stronger one. |

## 4. Where it conflicts with the design

| # | Conflict | Where |
|---|---|---|
| C1 | **No shared loop.** The companion turn (`session.run_turn`, a streamed script) and jobs (`agents.jobs._loop`, tool calls) are two separate loops with different prompts, model pickers (`brain` vs `jobs.pick_model`) and state. | `session.run_turn`, `jobs._loop` |
| C2 | **"Do it for me" clicks a saved pixel position.** The overlay stores the target's screen rectangle from the last screenshot (`guide.screen`) and clicks its centre through `invoke("companion_click")`. It doesn't find the control again, doesn't pass through the backend, and has no gate. | `companion.js` `guideDoit` handler → `main.rs` `companion_click` → `companion*.rs` `click_at` |
| C3 | **Coordinates are not logical points everywhere.** On Windows, `displays`, `uia` and `capture` use physical pixels (per-monitor DPI aware); on macOS they use points. The overlay converts with `MON.s` (`toPhys`/`toLocal`). | `displays.py`, `capture.Shot`, `companion.js` |
| C4 | **No trust gate or scope.** Companion actions (`copy`, `open_url`, `handoff`, skill auto-type through `uia.set_value_at`, the click) run without a scope check. Jobs check only shell-command patterns and app-action flags, and don't track where an idea came from. | `session.run_turn.handle`, `jobs._call_tool` |
| C5 | **Screen text isn't marked as data.** Control names/values and window titles go into the **user** message (good: never the system prompt), but as plain lines (`CONTROLS: [3] button "…"`) with no data fence. Job tool results (web pages, files) go straight back as tool content. | `prompt.context_block`, `jobs._call_tool` |
| C6 | **Profiles call OS code directly.** `session.py` imports `uia`, `displays` and `capture` and calls them inline; it also has its own Win32 clipboard code. | see section 5 |
| C7 | **Mac/Windows dispatch is spread out.** Some by module rebinding at import (`uia` → `ax`), some by `if IS_MAC` in every function (`displays` → `macos`), some by `sys.platform` inline (`session._set_clipboard`, `speech._speak_sapi`, `prompt.computer_line`), and Rust by `cfg`. There is no single interface or shared test suite. | `uia.py` (bottom), `displays.py`, `session.py` |
| C8 | **Task context is spread out and short-lived.** History is the last 6 chat turns. There's no task record with goal, lead profile, sourced entries, files touched or approvals, and no "last 3 tasks" summaries. Guide state is lost on `STATE.guide = None` in several branches. | `CompanionState`, `Guide` |
| C9 | **Escalation is partial.** There are no retries with different methods (accessibility press doesn't exist; there's no keyboard route), no 20 s step budget, no *I did it / Skip / Stop* choice, no special handling for sign-in/2FA/CAPTCHA/payment dialogs, and no "switch to Guide after 2 handovers". | `run_turn` skill branch, `companion.js` |
| C10 | **Routing is regex plus model self-report**, not one router that picks a lead profile. Present mode is a separate `mode`, not a profile; handoff to jobs is a script command the model chooses. | `intent.py`, `run_turn`, `script` `handoff` |
| C11 | **Traces lacked tokens and cost** (fixed in phase 0). `OculizAIClient` reads `x-oculiz-credits` into `credits_used`, but `brain.stream` only copied `answered_by` and dropped the credits; no client reported tokens; `_activity` has no per-step results. Phase 0 adds `brain.stream(meter=)`, client `usage`, and `trace.py`. | `clients/oculiz_ai_client.py`, `brain.stream`, `session._activity` |
| C12 | **Helpers drawing.** Not a conflict yet (there are no helpers), but `handle()` lets any model stream draw marks. Once Buddy exists, only the lead may emit `mark`/`target`. | `run_turn.handle` |

## 5. OS calls made outside a platform module

For this list, **platform modules today** are `backend/companion/displays.py`,
`macos.py`, `uia.py`, `ax.py`, `capture.py`, and
`src-tauri/src/companion.rs` / `companion_mac.rs`. Each entry below is an OS
API, a shell-out or a platform branch reached from somewhere else.

### Inside the companion

| Where | What | Notes |
|---|---|---|
| `backend/companion/session.py` `_set_clipboard` | Win32 clipboard via `ctypes.windll.user32/kernel32`; macOS branch calls `macos.set_clipboard` | Move to platform `input`. |
| `backend/companion/session.py` `run_turn.produce.handle` (`open_url`) | `webbrowser.open` | Opens the default browser. Platform or a tool, through the gate. |
| `backend/companion/session.py` `run_turn`, `prepare`, `_raw_controls`, `_skill_fast`, `_snap` | Direct calls into `uia.*`, `displays.*`, `capture.capture` | Platform modules called straight from the turn (C6), not through one interface. |
| `backend/companion/session.py` `_focus_window` | Compares with `sys.executable` / `oculiz.exe` process names | Windows-shaped names. |
| `backend/companion/speech.py` `LineSpeaker._speak_sapi` | Windows SAPI via `pyttsx3`/`pythoncom`; macOS `subprocess.run(["say", …])` | Voice output, platform branch inline. |
| `backend/companion/prompt.py` `computer_line`, `app_name` | `sys.platform` branches | Text only, no OS call; the OS name could come from the platform layer. |
| `backend/companion/routes.py` `permissions`, `open_permission` | `sys.platform` checks, then `macos.permissions` / `macos.open_settings` | Goes through `macos.py`, but the branch is in the route. |
| `backend/companion/routes.py` `focus` | `displays.foreground_window` + `sys.executable` | Polled by the overlay (`focusTick`). |
| `backend/companion/recorder.py` `HoldRecorder`, `backend/companion/wake.py` `WakeListener` | `sounddevice` microphone streams | Audio device I/O; not one of the seven operations. |
| `frontend/companion.js` `guideDoit` handler, `endDictation`, `captureHide`, `openTypeBox`/`closeTypeBox` | `invoke("companion_click")`, `invoke("paste_text")`, `invoke("companion_capture_hidden")`, `invoke("companion_focus")` | The overlay drives synthetic input and capture hiding directly (C2). |

### Elsewhere in the backend (outside this rebuild, listed for completeness)

| Where | What |
|---|---|
| `backend/screen.py` `capture_permitted`, `capture_screenshot_b64` | `ctypes` CoreGraphics `CGPreflightScreenCaptureAccess`; `PIL.ImageGrab.grab` |
| `backend/live.py` `_active_window_title`, `LiveSession._capture_loop` / `capture_now` / `context_for_query` | `subprocess` (`lsappinfo`) on macOS, `ctypes.windll.user32` on Windows; `ImageGrab.grab` |
| `backend/voice/tts.py` | `subprocess` `say` on macOS, SAPI via `pyttsx3` on Windows |
| `backend/voice/devices.py` `default_input_name` | `ctypes.windll.winmm` |
| `backend/priority.py` `_set`, `backend/main.py` `_background_priority` | `ctypes.windll.kernel32` process priority |
| `backend/secure_store.py` | Win32 DPAPI via `ctypes.windll.crypt32` |
| `backend/hub.py` `library_open`, `library_reveal` | `subprocess` `explorer` / `open` |
| `backend/agents/routes.py` `open_path` | `os.startfile` on Windows, `subprocess` `open`/`xdg-open` elsewhere |
| `backend/agents/tools.py` `run_command` | `subprocess` PowerShell on Windows, `/bin/bash -lc` elsewhere |
