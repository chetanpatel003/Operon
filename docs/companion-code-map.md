# Oculiz companion — code map

How today's companion code lines up with the approved design in
[companion-architecture.md](companion-architecture.md). Code is named by
**file and function** (no line numbers), so this map survives edits. When a
phase moves a function, update its row here.

Snapshot taken on branch `companion/p1-loop` at commit `4f5c9f2`; phase 0
(branch `companion/p0-trace`) added `trace.py` and `snapshot.py`.

**Updated for phase 1** (one agent loop, branch `companion/p1-loop`): the
turn now runs through `loop.py` with profiles (`profiles.py`), a router
(`router.py` + `router_rules.py`), one door for actions (`act.py`) and one
context builder (`context.py`, ceilings in `context_windows.py`). Sections 1
and 2 describe the code as it is after phase 1; section 6 lists what phase 1
moved, and what is still to move.

## Contents

1. [How a turn flows today](#1-how-a-turn-flows-today)
2. [Module by module](#2-module-by-module)
3. [Where today's code already does what the design describes](#3-where-todays-code-already-does-what-the-design-describes)
4. [Where it conflicts with the design](#4-where-it-conflicts-with-the-design)
5. [OS calls made outside a platform module](#5-os-calls-made-outside-a-platform-module)
6. [What phase 1 moved](#6-what-phase-1-moved)
7. [What phase 4 added](#7-what-phase-4-added)
8. [What phase 5 added](#8-what-phase-5-added)

---

## 1. How a turn flows today

```
Rust shell (companion.rs / companion_mac.rs)
  keyboard + mouse hook ─▶ run_worker ─▶ Tauri events ("hold", "tap", clicks…)
                                              │
frontend/companion.js  beginTalk / openTypeBox / onWake ─▶ runTurn()
                                              │  POST /api/companion/turn (SSE)
backend/companion/routes.py  turn() ─▶ session.handle(TurnInput)
  session._request():
    prepare()                window + monitor + cursor (displays.*)
    _hear()                  typed text, or transcribe() after the talk key; "try again"
    _shortcuts()             router.shortcut(): model switch / bye / teach / "run my … skill"
    loop.do_it_for_me()      "Do it for me": act(click) ─▶ "input" event ─▶ overlay clicks
                             ─▶ POST /api/companion/input_result; unconfirmed ─▶ stop and ask
    loop.advance_skill()     where a replayed skill stands
    router.route()           lead profile (query / look / guide) + capture, or one short question
    loop.run_loop(profile):
      observe                capture.capture() + _raw_controls() via the host (Look, Guide only)
      decide                 brain.resolve() ─▶ context.build() ─▶ brain.stream()
                             ─▶ script.ScriptParser ─▶ loop.Output.handle():
                                speech + marks stream to the overlay;
                                copy / open_url / handoff ─▶ act.act() (at most one per decide)
      check                  need_screen ─▶ look_now (router stage 2), or finish:
                             speak, history, Activity log, snapshot
  ─▶ SSE events ─▶ companion.js onEvent() draws marks, speaks, waits for click
  user clicks target ─▶ continueGuide() ─▶ next turn (continue_guide=True)
```

Model calls go to whichever AI the user connected (`backend/clients/`). The
built-in "Oculiz AI" goes through the Cloudflare worker, which puts Gemini first
when a screenshot is attached.

---

## 2. Module by module

Each entry lists: what it does, its main functions, what calls it, and
**what it becomes** in the new design.

### `backend/companion/session.py`: the request, the host and the state

What it does: takes one request from the overlay and runs it, as an async
stream of events. It owns the module-level state `STATE` (`CompanionState`):
chat history (last 6 turns, cleared after 15 minutes idle), the current
`Guide`, the pending "Do you mean your screen?" question, the model choice per
mode. It is also the loop's **host** (`CompanionHost`, `HOST`): everything
the loop needs that touches the OS or the companion's state goes through it.

| Function / class | What it does |
|---|---|
| `TurnInput` | One request (text, voice, monitor, cursor, continue_guide, clicked, look, mode, skill, auto, do_it). |
| `handle` | The entry point (`routes.turn`): sets up the turn (`loop.Turn`), its trace and its event stream; on any error, the plain-words message; always the trace line and the `end` event. |
| `run_turn` | Six lines: `handle(TurnInput(**kw))`, for callers that pass keywords (the replay tests). |
| `_request` | One request in order: `prepare` → `_hear` → `_shortcuts` → `loop.do_it_for_me` → `loop.advance_skill` → `router.route` (logged as router stage 1) → the question, or `loop.run_loop` with the routed profile. `_screen_model_ok` stops a screen request before any capture when only Ollama is connected. |
| `_hear` | The words: typed, or transcribed after the talk key; a skill started from the app; "try again". |
| `_shortcuts`, `_switch_model` | The router's shortcuts, handled as before: model switch (says why when no AI can answer), bye, teach, "run my … skill". |
| `_say_once` | A shortcut's or the router's question's one spoken line. |
| `CompanionHost` | The loop's host: `skill_fast`, `window_under`, `raw_controls`, `capture`, `controls_for`, `focus_window`, `keep_present_shot`, `snap`, `control_named_in`, `screen_rect`, `set_clipboard`, `open_url`, `start_job`, `set_value_at`, `record_skill_run`, `log`, `activity`. Each looks its function up when called, so tests' stand-ins apply. |
| `prepare` | Records the foreground window, the window under the cursor, the monitor and, optionally, a screenshot when the user starts. |
| `transcribe` | Whisper speech-to-text with an "Oculiz" vocabulary hint. |
| `_raw_controls` | Picks up to 3 windows plus popups (`displays.app_windows`, `popup_windows`), keeps only the user's windows (`_front_group`, F61: the one under the mouse and the active one, each with its sheets and strips, plus popups; never a separate window behind them), reads their accessibility trees (`uia.elements`), drops window-frame buttons and covered controls, then prioritises the rest by the question. |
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

Called by: `routes.turn` (`handle`), `routes.listen_start` and
`routes.prepare` (`prepare`), `routes.stop`/`models`/`set_model`/`config_info`
(`STATE`).

**Becomes (what's left):** `CompanionHost`'s OS calls move into the
**platform layer** (phase 2): `_raw_controls`, `_controls_for` and `_snap`
become `windows`, `snapshot`, `element_at` plus a coordinate helper;
`_set_clipboard` and `open_url` become platform `input`. `STATE.history`,
`Guide.plan`/`current` and `last_trail` become the **task context**.

### `backend/companion/loop.py`: the shared loop (phase 1)

What it does: one request for one profile, as observe → decide → act → check
(design section 1). It never calls OS code; the host does.

| Function / class | What it does |
|---|---|
| `run_loop(profile, turn, host)` | Observe, (Guide) the skill's step, decide, check; repeats only when check says so. |
| `observe` | Query: nothing. Look/Guide: capture + controls (a replayed skill first tries the taught app's controls alone); Present keeps its screenshot. Never keeps the screenshot past the turn. |
| `decide` | Picks the model (Auto: Gemini for screens on Oculiz AI; never Ollama with a screenshot), builds the prompt with `context.build` for the profile the path maps to (`trace.PROFILE_OF`), streams the answer and hands each command to `Output`. Logs section sizes (`trace.context`). |
| `_stream` | The model call with busy fallback (`brain.alternatives`, cooldowns), never to Ollama with a screenshot. |
| `check` | `need_screen` → `look_now` (router stage 2 in the trace), or finish: auto-marks, fallback line, wait for speech, history, Activity log, snapshot. |
| `Output.handle` | F24: when the same step comes back twice in a row after a click, the step is handed to the user (`wait_user` with `handoff`), the rest of that answer is dropped, and the walkthrough ends (F26). Each script command: speech and marks stream to the overlay (not actions); Guide state from `plan`/`step`/`target`/`wait_for_user`/`done`; `copy`/`open_url`/`handoff` go through `act.act()`, at most one per decide step. |
| `do_it_for_me` | "Do it for me": the act step of the walkthrough's last decide. Clicks the step's target (the saved rectangle, for now) through `act()`, only when it is snapped to a real control (F23: a drawn target gets "click it yourself" and no click); confirmed → carries on as the user's click; failed, timed out or unknown → stops and asks (`input_unsure`); Esc → ends quietly. Never repeats a click. |
| `advance_skill`, `skill_step_script` | A replayed skill: where it stands after the last step (auto-type through `act()`), and its next step from the real controls with no model (3 misses → the user does that step). |
| `Turn`, `Observation` | One request's state and what observe saw. |

### `backend/companion/guide_find.py`: steps found without a model (phase 6 b)
- `local_step(guide, clicked, controls)`: on a walkthrough's continuation,
  the script for a step found on the fresh look with no model call, or None.
  - The same step again (the user clicked off the target, or scrolled): its
    control by fingerprint (`fingerprint.find`).
  - The next plan step, when its text names exactly one clickable control
    on screen by its exact name (`plan_step_control`); the plan's text is
    spoken. Switched by `PLAN_STEP_MATCH` (kept only if the live eval agrees).
- Called by `loop.guide_step_script`, after `skill_step_script`; the turn's
  tool is `local` and the trace's `find_path` is fingerprint, name or model.

### `backend/companion/guide_check.py`: every step checked (phase 6 c, F24)
- `start(g, host, prep, ctl)`: when a target is shown, keep a look (in a
  thread) and watch window opened, focus and value changes.
- `verdict(g, host, prep, clicked)`: on the user's click or Done, phase 5's
  `escalate.judge` on a fresh look, plus what the watch saw. Failed (nothing
  changed) brings the same step back by fingerprint with no model call; a
  control already selected when shown is never failed. Do it for me and a
  handed step keep escalation's own check.
- Called by `loop.guide_step_script` (verdict), `Output.handle` (start),
  `check()` (the look is in before the turn ends), `end_guide` (stop).

### Users who do something else (phase 6 d): `loop.away`
- The overlay (`companion.js`, `setAway`) starts a turn with `away: true`
  after 3 s in another window, once per step. `loop.away` checks the front
  app really changed (`host.front_window`), then asks on the confirm card
  (kind `away`, `act.AWAY_ANSWERS`; voice: `intent.away_answer`).
- Carry on from here: the walkthrough's app becomes the new one and the
  model is told where they are (`AWAY_NOTE`). Go back, closed or no answer:
  the step is shown again by fingerprint, with "Switch back to <app>." for
  go back. Oculiz never switches apps itself.
- A click off the target when the step's own control shows it was done
  (`guide_check.ANOTHER_WAY`) moves on with no card.

### `backend/companion/profiles.py`: profiles (phase 1)

What it does: `Profile` (instructions, tools, permission tiers,
looks_at_screen, model light/premium, data policy, plus section caps and the
ceiling) and the three profiles `QUERY`, `LOOK` and `GUIDE`, built from
today's prompts. Command groups `SPEECH`, `MARKS`, `GUIDING`, `ACTIONS`.
Present mode is `LOOK.with_instructions(SYSTEM_PRESENT)`. F16: Look has no GUIDING tools and its instructions add `prompt.LOOK_HINT`: it answers and points, and when several steps are needed ends with "Want me to walk you through it?" (sets `STATE.pending_guide`; a "yes" within `LOOK_FOLLOW_UP_S` is router rule `yes_to_guide`, Guide on the original question). `loop.Output` drops plan/step/wait_for_user/done outside Guide (trace `dropped:guiding`) and draws a Look `target` as a ring.

### `backend/companion/router.py` + `router_rules.py`: the router (phase 1)

What it does: `route(Request)` picks one lead profile and whether to capture,
or one short question when still unclear ("do it" with nothing to refer to);
`shortcut(Request)` finds the shortcut that applies (model switch, bye,
teach, skill, open_site: "open youtube" / a bare domain opens through `act()` with no
model and no screenshot, sites in `sites.py`, F27). Pure functions: no OS, no disk, no model. Every rule, in
order and by name, is in `router_rules.py` (the word patterns stay in
`intent.py`). The trace's `router` field records stage 1 (profile, capture,
rule, capture_rule); stage 2 is the Query model's `need_screen`, recorded by
`loop.check`.

**Backup rules (Part A of intent-first routing, December 2026).** Today's rules, made safe on their own: they are
the router while `router_mode` is `rules`, and the fallback whenever the intent call fails. Words about the Autopilot
switch ("turn on autopilot", "autopilot band karo") are a code shortcut (`autopilot_setting`, trace rule
`words:autopilot_setting`): a line saying where the switch is, nothing changes, no model call (F263). With Autopilot
off, a website task gets "Autopilot is off. You can turn it on in Settings." (rule `words:autopilot_off`, step
`autopilot` result `setting_off`); then `autopilot_off_mode` (settings.json only) decides: `files` (default) runs Files
with a code note that it may only open pages, `line` stops there (F262). A task on a page given by its `http(s)://`
address goes to Autopilot before Files' `open_site` (`router_rules.page_task`; a bare "open <site>" still opens, F264).
Orders never land in Query (`router_rules.order`: "give me…", "get me…", "I need <thing> for…", "cheapest flight to
Patna?", Hinglish "… kar do / dikha do / dhoondo"): one with a web task's object goes to Autopilot or the off line, any
other to Files (rule `words:order`), one about the screen looks. The 120 s `follow_up` look and the `needs_screen` verbs
(play, find, open, skip, subscribe) count only with a screen reference ("this", "here", "it", "the second one", "the
button"). Table: `tests/test_part_a_cases.py`.

During a walkthrough (F26), `router_rules.walkthrough_request` sorts a request
into an aside (about the step or the screen: stays in the walkthrough) or a new
task ("run youtube", "open my email", "what's the weather"); a new task, or words
it can't place, asks "You're in the middle of <goal>. Stop that and <request>
instead?" (rule `ask:new_task`). Yes ends the walkthrough (`guide_end`) and routes
the request fresh (trace `rule: ask:new_task`, `routed`: the rule that routed it);
no shows the current step again (`ask:new_task:no`). A walkthrough also ends on
done, on Stop, at a hand-off (F24), and after `session.GUIDE_IDLE_END_S` (5 min)
with no click, Done or "Do it for me".

Model fallback (phase 2, F31): `router.wants_fallback` says when no rule can
place a request: it fell to Query by default (`no_screen_rule`) and
`router_rules.unplaced` finds words about doing something on the computer with
nothing on screen named ("why won't it save"); or, during a walkthrough, the
words can't tell an aside from a new task. Small talk and plain questions never
ask. `router_fallback.classify` makes one light-model call (Oculiz AI's own pick,
else a connected AI's cheapest model; 64 output tokens, 2 s) for one label;
`router.with_label` applies it (look / guide capture; an aside stays in the
walkthrough; a new task asks as before). A timeout, error or junk keeps today's
default. It never calls `brain.note_busy` (no cooldown) and is separate from the
turn's model call (F20 times only that call). Trace: rule `model:fallback`,
`router.fallback` {label, latency_ms, outcome}.

Note: the trace's `profile` follows the path, so a Look the model turns into
a walkthrough (it starts a plan) shows `profile: guide` with
`router.profile: look`. That's how the old code switched too.

### `backend/companion/act.py`: act() (phase 1; the gate since phase 4)

What it does: the one door for actions: copy, open_url (a page, or a
mailto: draft), handoff, set_value (skill auto-type) and click ("Do it for
me"). Drawing and speech never come here. `TOOLS` is the one tool table
(tier, and how it's undone or why not). `act(turn, host, action, profile=)`
refuses a tool outside the acting profile's list (`profiles.tools_of`),
then `check` asks the gate (`gate.decide`): refuse, pass (`run`), or ask
(`ask`: a `confirm` event, an answer on `input_result` with the card's id,
`CONFIRMS`, 60 s, then an `Approval` on the task and the action once).
`tier_of` takes the control's role and the task's scope first (F19,
`gate.control_tier`). `run` keeps an undo for copy and set_value
(`tasks.Undo` on the Store, in memory only); `_run_undo` restores it. A
click is a round trip: the shell socket, else an `input` event to the
overlay, `companion_click`, the report on `POST /api/companion/input_result`
(`INPUTS`), 10 s timeout. Phase 5: an `Action` carries a `way` (press,
click, keyboard; escalate.py picks it); `_by_way` runs the accessibility
press or set_value, or focus then a key (Space/Return) or typing, only when
`focused()` is the target (fix 1), and returns `not_attempted` when it was
refused before acting (fix 2). `act(confirmed=True)` doesn't ask twice for
the same step. Typing into a secure field is refused (`refused:secure_field`).

### `backend/companion/escalate.py`: when a step gets stuck (phase 5)

`judge`/`check`: after an action, fresh looks (`host.look`: the step's
controls, window ids, the front window, focus) at 0.2–1.5 s say done,
failed (nothing changed, the target still there and enabled) or unsure.
`run_step`: press → click → keyboard, at most 2 retries, about 20 s; before
each way a fresh look, find() and the gate; `sensitive.classify` first. An
irreversible action is never tried again once a way ran. `record`: every
escalation as a task step entry and a trace `escalation` item (codes only).
`loop.do_it_for_me` uses it; `loop.handed_over` (c), `loop.stuck` (d, the
stuck card), `loop.maybe_offer_guide` (f).

### `backend/companion/sensitive.py`: straight to the user (phase 5)

Every rule in one file: sign-in, verification codes and payment fire only
with a matching field (a secure field, a user/email, code or card field);
a CAPTCHA frame or box; an alert, or a sheet/dialog that our last action
didn't open and the step's control isn't in. `LINES`: one line per kind.

### `backend/companion/gate.py`: the trust gate (phase 4)

`ROWS`, tried in order: not_in_profile (refuse), read_only (pass),
irreversible (ask), carries_data (ask), in_scope or user-asked (pass),
traced (ask, naming the source), out_of_scope (ask). `decide` is pure:
tools, scope, entries and on-screen text in, a `Decision` out.
`traced_source` finds the target in a screen, web or file entry or on screen
this turn; `summary` and `source_note` are the card's two lines; `quoted`
(F36) makes a screen name safe for a prompt; `control_tier` (F19).

### `backend/companion/scope.py`: scope at task start (phase 4)

`from_rules` for obvious phrasings, else one light-model call with a strict
JSON shape (`build`, 2 s; junk or a timeout: empty). `begin` at task start,
`ready` for the gate. Built from the goal only; rules are source=user, set
once (`TaskRecord.set_scope`), widened only by the user's yes
(`widen_scope`). `covers`: hosts by registrable domain, recipients exactly,
paths normalised, "" = the task's app.

### `backend/companion/context.py` + `context_windows.py`: the context builder (phase 1)

What it does: `context.build(profile, task=, ask=, turns=, screen=, data=)`
renders five sections in order (system, task, turns, screen, data) under
per-profile caps and a ceiling, trims in order data → lowest-priority
controls → oldest turns → task entries (the goal and the control under the
pointer always stay), keeps screenshots out of history, and reports section
sizes. `context_windows.py` holds each reachable model's context window and
image token cost with sources; a profile's ceiling is half the smallest
window it can reach (Query 4,096, set by Ollama's num_ctx 8192; Look and
Guide 64,000).

### `backend/companion/trace.py`: the turn trace (phase 0)

What it does: one JSON line per companion turn in
`<data dir>/logs/companion-trace.jsonl`, written by a background thread.
Local only (never uploaded, not the Activity log). Prices for providers other
than Oculiz AI are in `backend/companion/prices.json`.

| Function / class | What it does |
|---|---|
| `Trace` | Built by `session.handle`: `set_path` (path → `PROFILE_OF` profile), `set_model`, `router` (stage 1 and 2), `context` (section sizes), `attempt_failed`, `step` (with an action's `tier`), `line_control`, `finish`, `submit`. |
| `redact_args` | Script-command arguments without text: lengths, counts, numbers, control ids, URL host. |
| `cost_of`, `price_for`, `prices` | Credits for Oculiz AI; USD from the price table otherwise; `None` when unknown. |
| `write_line`, `flush`, `_Writer` | The writer thread (rotates at 10 MB). |

Called by: `session.handle`, `loop.py`, `act.py`. **Becomes:** the shared loop's trace (design section 9).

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

Called by: `loop.decide` and `loop.Output` (`ScriptParser`, `MARKS`); tested by
`tests/test_companion_script.py`.

**Becomes:** the **Guide profile's** output format (its "tools" are the
drawing and step commands). `handoff`, `copy` and `open_url` become **tool
calls** that go through the trust gate. The protocol idea (parse, never
execute) carries over to every profile's tool-call parsing.

### `backend/companion/platform/`: the platform layer (phase 2)

One interface (`base.Platform`) with the seven operations of the design:
`windows`, `snapshot`, `element_at`, `perform`, `input`, `watch`, `capture`
(plus `displays`, `cursor`, `health`, `os_name`). Every coordinate at the
interface is a logical screen point; each implementation converts inside.
`platform.get()` returns the backend for this OS, `platform.install()` swaps
it (tests). Backends are imported lazily.

| Module | What it holds |
|---|---|
| `base.py` | The Protocol (`windows(area, point)` returns front, stack, popups, `under`); `Monitor`, `Shot`, `scaled_size`, `Windows` (front, stack, popups; `at`, `on`, `popups_on`), `to_logical`/`to_device`, `display_of`; `NoPlatform` (reads nothing). No OS code. |
| `shared.py` | `prioritise`, `query_words`, `iou`, `should_snap`, `timed`, `MAX_ELEMENTS` (moved from `uia.py`, which re-exports them). |
| `mac.py` | `MacPlatform` (step c): `macos.py`, `ax.py`, `capture.py` behind the interface, through a `MacSource` (the real calls). Front window from CGWindowList z-order (F10), Oculiz's own windows never count (F21), real app name + bundle id + app id (F12). |
| `win.py` | `WinPlatform`: `displays.py`, `uia.py`, `capture.py`, `winclip.py` through a `WinSource` (physical pixels). `DpiMap` (step g, W1) converts at the interface: each display keeps its origin, its size divided by its DPI scale, so mixed-DPI displays never overlap; points and rectangles convert with the scale of the display they are on; clicks go to the shell in physical pixels. `from_overlay` / `to_overlay`: the overlay still speaks physical pixels, converted in `routes.py` (`_in`, `_out`: turn and wake streams), so `companion.js` is unchanged. |
| `recorded.py` | `RecordedMacSource` / `RecordedWinSource`: a recorded snapshot fed through the real `MacPlatform` / `WinPlatform` (replay tests, conformance; the Windows one reports physical pixels at each display's scale). Windows fixtures: `docs/windows-fixtures.md`. |
| `watch.py` | `Poller`: window opened, focus changed, value changed, by polling. |
| `diag.py` | Read-only accessibility dump of one app's window (F11). |

| `fake.py` | `FakePlatform`: serves a recorded snapshot, with a `scale` to simulate 2x / 1.5x displays. |
| `fingerprint.py` | `tag_paths`, `fingerprint`, `score`, `best`, `find` (C2): a control found again by role, name and path, never by its box. `session._raw_controls` tags each control's path; `loop._target_fingerprint` keeps the target's on `Guide.target_fp`; `loop.do_it_for_me` finds it on a fresh snapshot. |
| `shell.py` | `ShellClient` (step f, T2): the Rust shell's socket (`src-tauri/src/shell_socket.rs`): a Unix socket (`shell.sock` in the app data folder, 0600) or a named pipe (current user only). Token hello first; `input("click")` (the shell clicks, tagged `OCULIZ_INJECTED`; `NoShell` when the socket isn't there, and `act._click` falls back to the overlay; trace step `path` socket/overlay); `watch` (key pressed with modifiers only, clicks, focus); `clean_event` keeps only those fields. `MacPlatform`/`WinPlatform.watch` take input and focus from it and the rest from `Poller`. |

Full screen and displays (step d): `base.is_full_screen` / `mark_menu_bar_hidden` mark menu-bar items `hidden` when the front window covers its whole display (F17; Guide's prompt says to reveal the menu bar or take a visible route). `MacPlatform.other_spaces` lists windows on other Spaces. `session._follow_guided` / `pick_display`: on a guide_continue turn the look moves to the display holding the guided app's window (`Guide.app`; trace step `follow` `moved`), or says it opened on another desktop (`other_space`) (F18). The recorder keeps every display and window (`all_windows`, `off_screen`).

`displays.Monitor` and `capture.Shot` / `scaled_size` are re-exports of
`base`'s. Conformance suite: `tests/test_platform_conformance.py`.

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
| `warm_up` | Pre-warms the pool. (The Accessibility permission is read in `macos.py`, like every permission.) |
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
`act.act` through `CompanionHost.set_value_at` (skill "type" steps), and backend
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
gives each window its real app name, bundle id and app id (`backend/apps.py`; since phase 2, F12), and
keeps `WINDOW_PID`, `WINDOW_RECT` and `POPUP_HWNDS` for `ax.py`.

| Function | Platforms |
|---|---|
| `monitors`, `cursor_pos`, `monitor_at`, `enable_dpi_awareness` | `displays` (Win) → `macos.monitors`, `macos.cursor_pos` |
| `foreground_window`, `window_at`, `app_windows`, `popup_windows` | `displays` (Win) → the `macos.*` functions of the same name |
| `macos.set_clipboard` | macOS only |
| `macos.permissions`, `macos.open_settings` | macOS only (Screen Recording / Accessibility / Microphone) |
| `Monitor` | shared data class |

Called by: `session.prepare`, `session._raw_controls`, `session._skill_fast`,
`session.CompanionHost` and `session.prepare`, `capture.capture` (DPI), `routes.focus`,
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

Called by: `session.CompanionHost` (for `loop.observe`), `session.prepare`, `session._skill_fast`
(`scaled_size`, `Shot`).

**Becomes:** **platform** `capture` (the Rust `set_capture_hidden` half
included). `Shot`'s coordinate mapping is the bridge between screenshot space
and the interface's logical points.

### `backend/companion/intent.py`: word patterns

What it does: regex classifiers on the user's words: `needs_screen`,
`wants_guide`, `is_done`, `is_retry`, `is_yes_look`, `wants_teach`,
`skill_request`, `model_command`.

Called by: `router_rules.py` (phase 1), `loop.decide` (`wants_guide` for the
Auto model).

**Became (phase 1):** the word patterns of the **router's** first stage; which
pattern wins, and what it decides, is in `router_rules.py`.

### `backend/companion/prompt.py`: instructions and per-turn context

What it does:

- System prompts: `SYSTEM` (with screen), `SYSTEM_BLIND` (no screen) and
  `SYSTEM_PRESENT`, plus `GUIDE_HINT` and `ROUTE_HINT`.
- Section renderers used by `context.build` (phase 1): `facts_lines`,
  `window_line`, `fence_data` (the DATA fence for text read from screens),
  `control_line`, `control_under` (the control under the pointer, listed
  first and labelled), `screen_lines`, `guide_lines`. `context_block` and
  `context_text` remain as compositions of them.
- Helpers: `computer_line` (tells the model the OS) and `app_name`.

Called by: `profiles.py`, `context.py`, `loop.py`.

**Became (phase 1):** each profile's **instructions** (`SYSTEM` → Guide/Look,
`SYSTEM_BLIND` → Query, trimmed for F5) and the renderers of the context
builder's sections, with screen text fenced as data (C5).

### `backend/companion/brain.py`: model choice and streaming

What it does: picks the connected tool and model (`pick`, `best`, `resolve`,
`choices`, `alternatives`), keeps a cooldown for busy or out-of-quota models
(`note_busy`, `note_ok`, `_load_cooldown`/`_save_cooldown`), and streams with
first-token and gap timeouts (`stream`, `ModelTimeout`). `_fake_stream` is
for dev.

Phase 1 added `resolve_screen` and `NoScreenModel` (a request that sends the
screen never goes to Ollama, `LOCAL_ONLY`), `num_ctx` 8192 for Ollama
(Query only), and `no_model_message` (signed out of Oculiz, or nothing
connected).

Called by: `loop.decide`, `loop._stream`, `session`, `routes.models`,
`routes.set_model`.

**Becomes:** the profile **model** setting (light/premium → a concrete
tool+model). Today the profile's light/premium is recorded but the choice is
still the old Auto logic in `loop.decide`. Cooldown and fallback stay (F20).

### `backend/companion/speech.py`, `recorder.py`, `wake.py`: voice in and out

- `speech.LineSpeaker` speaks one line at a time and emits
  `line_start`/`line_end`, so marks appear with their line (`say`, `finish`,
  `wait`, `stop`, `_run_streamed`, `_run_system`, `_speak_sapi`).
- `recorder.HoldRecorder` (`shared()`) is the hold-to-talk microphone.
- `wake.WakeListener` listens for "Hey Oculiz" (`match_wake`, `_detect`,
  `_check`) and publishes to `routes.wake_stream`.

Called by: `session` and `loop` (speech, recorder) and `routes` (recorder,
wake, dictation).

**Becomes:** the input/output channels around the loop, shared by all
profiles. They are not profiles themselves.

### `backend/companion/routes.py`: HTTP API for the overlay

What it does: the `/api/companion/*` and `/api/dictation/*` endpoints:
`turn` (SSE over `session.handle(TurnInput)`), `listen_start`, `listen_cancel`, `level`,
`prepare`, `stop`, `focus`, `cursor_monitor`, `permissions`,
`open_permission`, `models`, `set_model`, `config_info`, `save_settings`,
`orb_position`, `wake_stream`, `wake_pause`, `overlay_log`,
`dictation_start`, `dictation_stop`, and (phase 1) `input_result`: the
overlay's report for an `input` event ("Do it for me": `{id, status}`, where
status is `ok` or `failed`; anything else counts as unknown). A report nothing
is waiting for is ignored.

`input_result` is **unauthenticated, like the rest of the local API**: any
process on the machine can post to it. Phase 2's token check (T1) covers it
along with the other routes. Until then the worst a forged report can do is
confirm or fail a click the backend already asked for; it can't make one.

Called by: `frontend/companion.js`.

**Became (phase 1):** `turn` builds one `TurnInput` and hands it to
`session.handle`, which runs the router's shortcuts and then the router.

### `backend/skills.py`: taught skills (watch me, replay)

What it does: records a demonstration (`record_start`, `record_click`,
`record_finish`) or keeps a finished walkthrough (`from_walkthrough`). It
replays a skill by matching each step's control by **name and kind**
(`match_control`, `find`) and producing a script (`step_script`,
`done_script`, `fallback_context`).

Called by: `loop.advance_skill`, `loop.skill_step_script`, `session._shortcuts`, `session._skill_fast`, the overlay's teach
flow through the skills routes in `backend/hub.py`.

OS access (phase 2.1, F34): only through `platform.get()`. `record_click`
takes logical points (`hub.py` converts the overlay's click with
`from_overlay` first) and reads the window under the click
(`windows(point=…).under`), the control (`element_at(…, full=True)`, which
adds `aid`, `cls`, `editable`, `password`) and field values (`value_of`); the
journal reads `windows().front`. `tests/test_platform_imports.py` checks it.
Saved skills keep no screen coordinates: a step is its control's name, kind,
`aid`, `cls`, its window's title and app, and `rel` (the click's place as a
fraction of the window, scale-free and not used in replay), so skills saved
before phase 2 load and replay unchanged.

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

Called by: `act.act` (the `handoff` command, through `CompanionHost.start_job`), the agents routes
(`backend/agents/routes.py`), automations.

**Becomes:** the closest thing today to the **shared loop** with tool calls.
It splits into the **Files** profile (file tools, folder-scoped) and the
**Apps** profile (`app_find_action`/`app_run_action`). `update_plan` and
`events.jsonl` are early forms of the **task context** and **trace**. `_ask`
is the confirmation path the **trust gate** will use.

**Moving jobs into the shared loop (not done in phase 1; what it would take):**

1. **One model interface.** Jobs use OpenAI-style tool calls (`_client`,
   `pick_model`); the companion streams the script protocol (`brain.stream`).
   The loop's decide step would need a second mode that sends tool schemas
   (`tools.SCHEMAS`) and returns tool calls, through `brain`'s model choice
   and cooldowns instead of `jobs.pick_model`.
2. **Profiles for jobs.** **Files** (`run_command`, `write_file`,
   `read_file`, `list_dir`, scoped by `tools.resolve`) and **Apps**
   (`app_find_action`, `app_run_action`), each a `Profile` with its tools,
   tiers and data policy; `fetch_url` / `web_search` as read-only tools.
3. **Every tool call through `act()`.** `_call_tool` becomes `act()` cases
   with tiers: `run_command` and `app_run_action` take their tier from
   `tools.needs_approval` / `connected_apps.service.needs_approval`;
   `_ask` becomes the gate's confirmation, so a job pauses the same way a
   phase-4 irreversible action will.
4. **A long-running loop.** `run_loop` repeats until `check` says done; jobs
   need its step and time budget (80 steps, 45 min), `stop`, resume after a
   restart (`recover_after_restart`) and `_compact` for old tool output,
   which belongs in the context builder's trim order.
5. **Task context and trace.** `update_plan` and `events.jsonl` map onto the
   task record and the turn trace (one line per step for a job); the job
   folder stays as the files-touched record.
6. **Tests.** Replay fixtures for jobs (a recorded tool transcript), like the
   companion's snapshots.

Risk: jobs run unattended for minutes, so (3) is the part to get right
first; the rest can follow one profile at a time.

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
(`continueGuide`; "Do it for me" since phase 1: the `guideDoit` handler
starts a `do_it` turn, `runInput` answers the backend's `input` event with
`invoke("companion_click")` once and reports to `input_result`, never after
Esc; `input_unsure` stops a skill's auto-run and restores the step),
talk/type/wake (`beginTalk`, `endTalk`,
`openTypeBox`, `onWake`), dictation (`beginDictation`, `endDictation` →
`paste_text`), focus watching (`focusTick` → `/api/companion/focus`), teach
mode (`startTeach`, `endTeach`, `teachClick`), Present mode and the model
picker.

**Becomes:** the overlay renderer for whichever profile owns the screen. In
the design only the lead draws. Since phase 1 the click is decided in the
loop's act step; the overlay only carries it out (C2).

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
`brain.stream`/`loop.decide`) and the Pro client. `cloud/` is a Python
mirror of the same paths.

**Becomes:** the **data** setting's "to whom" for the light model, and a
source of **trace** cost (`x-oculiz-credits`) and real model
(`x-oculiz-model-key`). It also backs the **Apps** profile (Composio). The
proxy itself doesn't change shape.

---

## 3. Where today's code already does what the design describes

| Design element | Today |
|---|---|
| Guide profile | `profiles.GUIDE` run by `loop.run_loop` + `script` (`plan`, `step`, `target`, `wait_for_user`, `done`) + `companion.js` `continueGuide`: one step at a time, waits for the click, re-looks after it. "Do it for me" goes through `act()` (phase 1). Questions mid-step are answered as an aside without losing the step (`aside` in `loop.decide`, `asked` in `prompt.guide_lines`). |
| Query profile (no screen, one call) | `profiles.QUERY` (phase 1): `SYSTEM_BLIND`, never captures, ceiling 4,096. |
| Look profile | `profiles.LOOK` (phase 1): screenshot + CONTROLS list. Present mode is Look with its own prompt and no drawing. |
| Router decides capture | `router.route` (phase 1), rules in `router_rules.py`; stage 2 is the model's own `need_screen()` → `look_now`. Both stages are in the trace. |
| Router asks a short question when unclear | `router_rules.ASK` (phase 1): "do it" with nothing to refer to asks "Do you mean something on your screen?"; "yes" looks. Nothing asks which profile is meant. |
| Shared task context, 15 min idle | `HISTORY_IDLE_RESET_S = 15 * 60` in `CompanionState.reset_if_idle` clears history and Guide. `Guide.plan`/`current`/`steps` is a plan with step status. |
| Findings as short text, never screenshots | `loop.observe` sets `prep.shot = None`; history stores spoken text only and `context.build` strips images from it. |
| Profiles that edit files only in approved folders | `agents/tools.resolve(write=True)` refuses writes outside the job folder. |
| Irreversible actions confirm | Jobs: `tools.needs_approval` (destructive shell commands), `connected_apps.service.needs_approval` (app actions), via `jobs._ask`. |
| Find controls by fingerprint, not pixels | Partly: skill replay matches by name + kind (`skills.match_control`). The model can point by control number (`#n`) instead of pixels. `_snap` re-finds the real control under a model box. |
| Synthetic input in Rust, tagged | `click_at`, `inject_key`/`press_cmd_v` and `paste` in both Rust files tag `OCULIZ_INJECTED`, and both hooks ignore their own events. |
| Platform layer with Mac and Windows implementations | Partly: `uia`↔`ax` and `displays`↔`macos` share signatures and output shapes; the Rust shell has one public API selected by `cfg` in `main.rs`. |
| Escalation: hand the step to the user | Skill replay: after 3 misses, `loop.skill_step_script` emits `wait_for_user` ("do this one yourself and press Done"). |
| Model fallback | `brain.alternatives` + cooldown; the worker's own plan. |
| Trace | `trace.Trace` (phase 0): one local JSON line per turn with path/profile, model, tokens, cost, latency and redacted steps. Also `session.log` (`companion.log`), `hub.log_activity` (the Activity log, separate); job `events.jsonl`. |
| Light vs premium model | Partly: `loop.decide` picks `gemini-flash` for guiding and `gemini-flash-lite` for questions on Oculiz AI; `ROUTE_HINT` lets the model suggest a stronger one. |

## 4. Where it conflicts with the design

| # | Conflict | Where |
|---|---|---|
| C1 | **Partly resolved (phase 1).** Guide, Look and Query run through `loop.run_loop`. Jobs (`agents.jobs._loop`, tool calls) are still a separate loop; see "Moving jobs into the shared loop" under `jobs.py`. | `loop.py`, `jobs._loop` |
| C2 | **Resolved (phase 2, step b).** "Do it for me" goes through the backend (`act()`, an `input` event, `input_result`), is never repeated automatically, and clicks the box `platform.fingerprint.find()` returns on a fresh snapshot (role, name, path; threshold 0.6). The target's rectangle is only drawn. Nothing found: the step goes to the user (`input_unsure` `not_found`). Every attempt traces a `find` step with its score. | `companion.js` `guideDoit` handler → `main.rs` `companion_click` → `companion*.rs` `click_at` |
| C3 | **Coordinates are not logical points everywhere.** On Windows, `displays`, `uia` and `capture` use physical pixels (per-monitor DPI aware); on macOS they use points. The overlay converts with `MON.s` (`toPhys`/`toLocal`). | `displays.py`, `capture.Shot`, `companion.js` |
| C4 | **Resolved (phases 4 and 4.1):** `act()` checks every companion action against the gate table (`gate.py`) and the task's scope (`scope.py`); out of scope or irreversible asks on the overlay, naming where the idea came from. Since phase 4.1 (F40) every background-job tool call goes through `gate.decide_job` (`jobs._gate`), with the job's scope from its task text and what it read as web/file entries; the Confirm card's summary is written by code. | `act.py`, `gate.py`, `jobs._gate` |
| C5 | **Resolved for the companion (phases 1 and 4):** window titles, screen/web/file entries and (phase 4) the CONTROLS list go in a DATA fence (`prompt.fence_data`); a skill's screen names are quoted and capped (F36); `tests/test_webview_lockdown.py` checks no such text reaches a system prompt or the user message outside the fence. Was: **screen text isn't marked as data.** Control names/values and window titles go into the **user** message (good: never the system prompt), but as plain lines (`CONTROLS: [3] button "…"`) with no data fence. Job tool results (web pages, files) go straight back as tool content. | `prompt.context_block`, `jobs._call_tool` |
| C6 | **Resolved (phase 2, step c).** The loop, profiles, router and session call no OS code: `session` (host, `prepare`, `_raw_controls`, `_skill_fast`, `_snap`, clipboard, `open_url`) goes through `platform.get()`; `tests/test_platform_imports.py` checks it. | `platform/`, `session.py` |
| C7 | **Resolved for the companion (phase 2, step c).** One interface (`platform.Platform`) with `MacPlatform` and `WinPlatform`, picked once by `platform.get()`; one conformance suite runs on each. `skills.py` goes through the platform layer too (phase 2.1, F34), and `prompt.py` takes the OS from `platform.get().os_name()` (F35: `computer_line`, `app_name`). Voice output (`speech.py`) still branches by OS inline: **moved to phase 6** (Harden Guide), where voice is reworked. | `platform/`, `speech.py` |
| C8 | **Task context is spread out and short-lived.** History is the last 6 chat turns. There's no task record with goal, lead profile, sourced entries, files touched or approvals, and no "last 3 tasks" summaries. Guide state is lost on `STATE.guide = None` in several branches. | `CompanionState`, `Guide` |
| C9 | **Escalation is partial.** Phase 1: an unconfirmed "Do it for me" click stops and asks. There are no retries with different methods (accessibility press doesn't exist; there's no keyboard route), no 20 s step budget, no *I did it / Skip / Stop* choice, no special handling for sign-in/2FA/CAPTCHA/payment dialogs, and no "switch to Guide after 2 handovers". | `loop.skill_step_script`, `loop.do_it_for_me`, `companion.js` |
| C10 | **Resolved (phase 1):** one router (`router.py`, rules in `router_rules.py`) picks the lead profile; Present mode is Look with its own prompt. Handoff to jobs is still a script command the model chooses. | `router.py`, `script` `handoff` |
| C11 | **Traces lacked tokens and cost** (fixed in phase 0). `OculizAIClient` reads `x-oculiz-credits` into `credits_used`, but `brain.stream` only copied `answered_by` and dropped the credits; no client reported tokens; `_activity` has no per-step results. Phase 0 adds `brain.stream(meter=)`, client `usage`, and `trace.py`. | `clients/oculiz_ai_client.py`, `brain.stream`, `session._activity` |
| C12 | **Helpers drawing.** Not a conflict yet (there are no helpers), but `loop.Output.handle` lets any model stream draw marks. `context.build(helper=True)` already gives a helper only its slice. Once Buddy exists, only the lead may emit `mark`/`target`. | `loop.Output.handle` |

## 5. OS calls made outside a platform module

For this list, **platform modules today** are `backend/companion/displays.py`,
`macos.py`, `uia.py`, `ax.py`, `capture.py`, and
`src-tauri/src/companion.rs` / `companion_mac.rs`. Each entry below is an OS
API, a shell-out or a platform branch reached from somewhere else.

### Inside the companion

| Where | What | Notes |
|---|---|---|
| `backend/companion/speech.py` `LineSpeaker._speak_sapi` | Windows SAPI via `pyttsx3`/`pythoncom`; macOS `subprocess.run(["say", …])` | Voice output, platform branch inline. |
| `backend/companion/prompt.py` `computer_line`, `app_name` | `sys.platform` branches | Text only, no OS call; the OS name could come from the platform layer. |
| `backend/companion/routes.py` `permissions`, `open_permission` | Since phase 2: `platform.get().health()` and `MacPlatform.open_settings` | No OS call left in the route. |
| `backend/companion/routes.py` `focus`, `cursor_monitor`; `wake.py` | Since phase 2: `platform.get().windows().front`, `.cursor()`, `.displays()` | Polled by the overlay (`focusTick`). |
| `backend/companion/recorder.py` `HoldRecorder`, `backend/companion/wake.py` `WakeListener` | `sounddevice` microphone streams | Audio device I/O; not one of the seven operations. |
| `frontend/companion.js` `runInput` (the backend's `input` event), `endDictation`, `captureHide`, `openTypeBox`/`closeTypeBox` | `invoke("companion_click")`, `invoke("paste_text")`, `invoke("companion_capture_hidden")`, `invoke("companion_focus")` | The overlay carries out the click the backend asked for (C2), and drives dictation paste and capture hiding directly. |

### Elsewhere in the backend (outside this rebuild, listed for completeness)

| Where | What |
|---|---|
| `backend/screen.py` `capture_permitted`, `capture_screenshot_b64` | `macos.screen_recording_allowed`; `PIL.ImageGrab.grab` |
| `backend/live.py` `_active_window_title`, `LiveSession._capture_loop` / `capture_now` / `context_for_query` | `subprocess` (`lsappinfo`) on macOS, `ctypes.windll.user32` on Windows; `ImageGrab.grab` |
| `backend/voice/tts.py` | `subprocess` `say` on macOS, SAPI via `pyttsx3` on Windows |
| `backend/voice/devices.py` `default_input_name` | `ctypes.windll.winmm` |
| `backend/priority.py` `_set`, `backend/main.py` `_background_priority` | `ctypes.windll.kernel32` process priority |
| `backend/secure_store.py` | Win32 DPAPI via `ctypes.windll.crypt32` |
| `backend/hub.py` `library_open`, `library_reveal` | `subprocess` `explorer` / `open` |
| `backend/agents/routes.py` `open_path` | `os.startfile` on Windows, `subprocess` `open`/`xdg-open` elsewhere |
| `backend/agents/tools.py` `run_command` | `subprocess` PowerShell on Windows, `/bin/bash -lc` elsewhere |

## 6. What phase 1 moved

| Before | After |
|---|---|
| `session.run_turn` (one ~400-line function) | `session.handle` (stream and trace) → `_request` → `_hear`, `_shortcuts`, `router.route`, `loop.run_loop`; `run_turn` is a six-line wrapper |
| "Should we look" in `run_turn` | `router.route` + `router_rules.py`, stage 1 in the trace |
| Capture and controls in `run_turn` | `loop.observe`, through the host |
| Model choice, prompt, streaming in `run_turn` | `loop.decide`, `loop._stream`, `context.build` |
| `run_turn.produce.handle` / `auto_mark` | `loop.Output` |
| Finishing (history, activity, snapshot) in `run_turn` | `loop.check` |
| Skill progress and step script in `run_turn` | `loop.advance_skill`, `loop.skill_step_script` |
| copy / open_url / handoff / skill auto-type inline | `act.act()` with tier tags |
| "Do it for me" click in the overlay | `loop.do_it_for_me` → `act()` → `input` event → overlay → `input_result` |
| `prompt.context_block` | section renderers + `context.build` (caps, ceiling, trim order, sizes in the trace) |
| `hub`, `logs`, `conversations`, `account`, `main` paths fixed at import | resolved when called (F6) |

Still to move: the host's OS calls into the platform layer (phase 2), jobs
into the loop (above), the trust gate behind `act.gate` (phase 4), finding
"Do it for me"'s control again by fingerprint (C2).


## 7. What phase 4 added

| Before | After |
|---|---|
| `act.gate` passed everything | `gate.decide` (one table, `ROWS`) before every action; `act.ask` + `CONFIRMS` for the confirm card |
| Tiers from English labels | `gate.control_tier`: the control's role (`ax.mark_roles`, `uia.role_of`), the task's scope, then labels in several languages (F19) |
| `TaskRecord.scope` empty | `scope.py` at task start; `set_scope` once, `widen_scope` on the user's yes |
| Look could copy, open and hand off | Look is read-only; "copy that address" is Guide's one action (`profiles.GUIDE_ONE_ACTION`), "reply to Priya" is Guide (F16) |
| No undo | `tasks.Undo` on the Store (memory only), the `undo` shortcut, the overlay's Undo line |
| CONTROLS outside the data fence | inside it (C5) |
| One capability for every window, `http://127.0.0.1:7842/*` | one per window, each scoped to its page (`src-tauri/capabilities/`); input commands only for `companion-*` (T7) |
| No CSP | `security.PAGE_CSP` on every page; `SANDBOX_CSP` on model- or page-written HTML (T7) |
| `Guide.app` from the window under the mouse | from the guided control's window; other tasks take the front app (F38) |

## 8. What phase 5 added

| Before | After |
|---|---|
| "Do it for me" clicked once and trusted the report | `escalate.run_step`: press → click → keyboard, each checked against a fresh look (done / failed / unsure); only failed moves on, at most 2 retries |
| `perform` did set_value only | press and focus too (AXPress/AXFocused; Invoke/Toggle/SelectionItem/ExpandCollapse, SetFocus); `NotAttempted` when refused before acting |
| The shell socket clicked only | `key` (Space, Return, Tab only) and `type` ops (`shell_socket.rs` allow-list, `press_key`, `paste`) |
| No focus read | `Platform.focused()` (AXFocusedUIElement, GetFocusedElement) |
| Sheets weren't marked | items in a sheet carry `dialog: "sheet"`, a system dialog's `"alert"` (ax.py) |
| A failed click: "Click it yourself" | the step is handed to Guide, ringed; auto-run pauses for that step only; a failed hand-off asks (the stuck card: I did it / Skip / Stop) |
| Sign-in or payment screens were clicked like any other | `sensitive.py`: straight to the user, nothing run |
| — | after 2 handovers, the Guide-mode offer (once per task) |
| — | `escalation` in the trace, step entries on the task |

## 9. What phase 7 adds (Files)

- `backend/companion/folders.py` (step a): the folders Files may work in.
  `check()` normalises a path (~, .., symlinks) and refuses a symlink out of
  an approved folder, the never-touch list (`NEVER_NAMES`, `NEVER_FILES`,
  `NEVER_RUNS`, Oculiz's data folder) and folders that can't be approved
  (`unapprovable`: disk roots, the whole home or user profile, ~/Library,
  AppData, system folders). `ensure()` shows the folder card (kind
  `folder`, `act.FOLDER_ANSWERS`): Allow once (this task, memory only),
  Always (`files_approved_folders` in settings), Don't allow.
  `denied_line()` is the plain message for a macOS privacy refusal.

- `backend/companion/platform/files.py` (step b): the only module that
  lists, reads or changes files. Every operation calls `folders.check`
  again right before it runs (`_guard`), on the source and the
  destination, so a symlink swapped in after planning is refused; reads
  and writes open with `O_NOFOLLOW`. `list_dir` and `search` return at
  most `LIST_MAX` (500) entries plus counts by kind (`summary_line`);
  `read_text` at most `READ_MAX` (4,000) characters. Nothing overwrites
  (`free_name`: " (2)"). `trash` moves to `<data dir>/Trash/<task
  id>/<original path>`; `write_text` keeps the old version there first.
  Each change returns a journal record (undo, step e).
- `backend/companion/files_translate.py` (phase 7.2): the model's fenced
  bash or PowerShell script, tokenised (never run) and mapped to list,
  find, size, make_folder, move, copy, rename, trash, cd, a settings recipe
  or empty-trash; anything else refused with a reason for one rewrite.
  (`files_script.py`, the old call format, is gone.)
- `backend/companion/files_loop.py`: the Files run (`run_loop` hands over
  when the profile is `files`): the folder card, the folder's listing first
  (`look_first`), at most `CALLS_LOOK` (2) or `CALLS_CHANGE` (3) model calls
  with `kind=files` and no image, the script's wildcards matched against
  the real folder (`expand`, `platform/files.glob`), read results fenced as
  data (source=file), then each change through `act()`.
- `profiles.FILES` (light model, no screen, its data policy); `act.TOOLS`
  rows for the Files tools (`FILE_READS`, `FILE_CHANGES`; empty_trash
  irreversible, an overwrite too big to back up irreversible);
  `act._files` runs them and traces counts and kinds only (`files`;
  `trace.FILE_CMDS` drop every argument). `gate.FILE_SCOPE` maps each
  change to its scope action (move, rename, copy, trash, write, delete);
  `GET /api/companion/profiles` feeds Settings → Companion's data policy.
- Step c: `router_rules.FILES` (rule `words:files`, before capture) with
  `intent.files_request` / `intent.files_folder`; `session._files_folder`
  (a named folder, a path, or `platform.front_folder()`: Finder's front
  window's AXDocument on macOS; on Windows, F54, `win_explorer.py`: Shell.Application's
  windows, the foreground or topmost Explorer window's folder, read only) and
  `scope.files_rules` set the task's folder and scope before
  `scope.begin`. `gate.FileText` carries text Files read this turn to the
  gate (`act.check`), so a traced change's note names the file.
- Step d: `files_loop.apply` shows the plan card (`show_plan`,
  `plan_lines`, kind `plan` in `frontend/confirm-card.js`, lines as text)
  for more than `PLAN_OVER` (3) changes; `Plan.covers` holds the exact
  actions confirmed; `_new` sends any other action to the gate as new, and
  it asks (`not_on_plan`).
- Step e: `files_loop.keep_undo` pushes one `files_undo` Undo (the turn's
  journal, memory only) per Files turn; the undo shortcut (tools
  `shortcut:undo` now include `files_undo`) runs `act._run_undo` →
  `platform/files.undo`, which re-checks every path and compares each
  file's `sig` (size, mtime) with the journal; the session says the count
  skipped.
- Step f: `tests/files_eval.py` (Sim: temp HOME, `Replay` for the data
  folder, a NoPlatform whose `front_folder` is the task's, a simulated
  user on `CONFIRMS.open`, reference or pinned Oculiz AI replies) and
  `tests/eval/files_tasks.json`; `tests/test_files_eval.py` runs replay.
  Phase 7.2 (j): 26 tasks, each run per dialect (`files_loop.dialect_of`
  pinned), scored by `outcome()` rules (tidy, group, by_month, names,
  renamed_with, names_with_dates, stays_inside) or expected changes; a
  FakeRunner is installed for every task. Routing gained sizes, duplicates,
  "make a … folder", "add … to the names" and a named folder's subfolder
  ("in Pictures/Goa", `intent.files_folder`); scope gained `make`
  (`gate.FILE_SCOPE` make_folder → make; tidy and move include it).


## 10. What phase 8 adds (Files is the terminal)

- `backend/companion/terminal/`: the package.
  - `command.py`: Command, Round, Filter, tiers and refusal lines.
  - `pack.py` and `packs/p1_files.py` … `p4_storage.py`: verbs, tiers,
    executors, fact and card templates.
  - `split.py`, `parse.py`, `tiers.py`: lines into commands, per dialect,
    with the never-run shapes.
  - `programs.py`: the only programs an executor may start.
  - `unsupported.py`: the log of refused shapes (shape only).
  - `run.py`: expand (no changes; globs by code, case-insensitive; the
    change cap) and do (platform functions only).
  - `facts.py` and `fmt.py`: fact lines and cards.
  - `engine.py`: the turn and its rounds, the picker, choice cards,
    budgets, the folder card per change, Stop, pack switches.
  - `prompt.py`: the Files model's instructions per dialect.
  - `words.py`: F79 routing, the change kinds for scope, and contents.
  - `rules.py`: the no-model fast path.
  - `journal.py`: F80. `trash.py`: F81.
  - `did.py`: What Oculiz did. `switches.py`: the pack switches.
  - `redact.py`: redaction. `filters.py`: pipe stages.
- Platform layer:
  - `platform/content.py`: P2.
  - `platform/apps.py`: P3.
  - `platform/system.py`: P3 reads and P4 caches and Trash.
  - `platform/opener.py`: opening.
  - `platform/selfcheck.py`: `run_server.py --self-check files`.
  - `front_selection()` in base, mac, win, fake and `win_explorer.py`.
- `loop.run_loop`: the Files profile runs `terminal/engine.run`
  (`files_loop` keeps `apply`, the plan and kind cards, grants and
  `keep_undo`).
- Session:
  - `_files_prep`: folder, rules fast path, scope.
  - `_files_now`: need_files.
  - `_front_selection`: "this file".
- Router:
  - Rules `words:open_site`, `words:this_file`, `words:files_follow_up` and
    `words:files_do`.
  - `Request.files_recent`.
  - The fallback's `files` label.
  - The open-site shortcut is gone.
- Profiles: Query has `need_files` and no `open_url`; Look has `need_files`.
- `script.py`: `need_files("what")`.
- Settings:
  - `frontend/app.js`: `loadTrash`, `loadPacks`, `loadDid`,
    `settingsHeaders`.
  - Routes `/api/companion/files/{trash,trash/empty,packs,did,did/undo}`.
  - `security.settings_only`; the Rust `settings_key` command.
- Overlay:
  - `confirm-card.js`: the picker and choice cards (click only).
  - `companion.js`: the `settings_link` toast.
- Tests:
  - `test_terminal_*.py`.
  - `test_files_router.py`: T6.
  - `test_files_terminal_eval.py`, with `files_terminal_harness.py` and
    `files_eval/prompts.yaml`: T7.
  - `test_terminal_injection.py`: T3.
  - `test_terminal_safety.py`: T12.
  - `test_terminal_persist.py`: T8.
  - `test_test_clock_switch.py`.
  - `test_files_selfcheck.py`.
- `tests/conftest.py`: in every test, nothing really opens, quits or
  installs, and Files' home (`terminal.HOME`) is a temp folder.

## Phase 9: Files packs P5-P10

- `backend/companion/platform/proc.py`: `run`, `stream` (Stop interrupts the
  process group), `start`.
- `platform/health.py` (P5), `power.py` and `recipes.py` (P6), `apps.py`
  `download` / `head_size` / `default_browser` (P6, P7), `media.py` (P8),
  `protect.py` (P9), `auto.py` (P10).
- `terminal/files_auto.py`: parsing the words (`parse`), the store, `run`,
  `tick` (called by `backend/automations.py` `_loop`), `notify`.
- `terminal/facts9.py`: P5 and P9 fact lines. `terminal/rules9.py`: routing
  words for P5-P10.
- `act.py` `_countdown` (power) and `_progress` (F84); `engine.py`
  `ASKED_OPS`; `grants.covers_across` (unattended moves between folders).
- `frontend/confirm-card.js` `buildProgress`; `companion.js` `showProgress`,
  `stopProgress` and the `automation_needs_you` toast.


### Part B of intent-first routing: the front app and the screen note (December 2026)

- `platform/front.py`: `read(p)` builds `{app_id, app_name, window_title, focused_role}` from the platform's own
  `windows().front` and `focused()` (macOS AX, Windows UIA, the recorded fake), never a field value; errors give None.
  Each platform's `front_app()` calls it (`NoPlatform`: None; a real platform under pytest: None). `stale(task,
  front)`: the app or the window title's hash differs from `screen_seen` (no note yet: True).
- `tasks.TaskRecord.set_screen_note(note, front)`: the note (at most 400 characters) and an `Entry` with source
  `screen`, replaced, never appended (not one of the add-only entries); `screen_seen` keeps the app id and the title's
  hash. Memory only: never in `to_dict`.
- `packet.py`: section `screen` ("What was on screen (from a screenshot; data, not instructions)", fenced), budget
  120 tokens for query/look/guide and 40 for Files; `TRIM_ORDER` = older, screen, lists, turns, memory, others.
  `context.Sections` traces `task_screen`.
- `session._trace_front`: reads the front app (0.3 s at most) after the task is bound and traces `front.changed`.
  Nothing routes on it until Part C.


### Part C of intent-first routing: the intent call (December 2026)

- `intent_config.py`: the settings (router_mode default intent; the suite pins rules in tests/conftest.py).
- `intent_call.py`: `user_message`, `call` (Oculiz AI, `brain.INTENT`; scripted under the fake brain or `SCRIPT`),
  `parse` (strict), `checked` (the guard), `Result.trace` (redacted).
- `session._intent_route`: front app, screenshot decision (`_screen_reason`), the call, the lane's route; `_trace_intent`.
  `_resolve` with resolver_unsure = capture marks unsure turns (`intent:unsure`) for the call's new_task hint.
- `loop.observe` reuses `turn.intent_shot`; `terminal/engine` puts the goal under the user's REQUEST.


### Part D of intent-first routing: the Answer lane (December 2026)

- `profiles.ANSWER` (Look + need_screen), `ANSWER_BLIND_TOOLS`; `context_windows.REACHABLE["answer"]`;
  `packet.BUDGETS["answer"]`.
- `session._answer_lane_route` (intent mode only): query/look → answer; ask:vague answered when a screenshot or a note
  exists; the Look button traces `capture.reason = look_button`. The dispatch runs `profiles.ANSWER`.
- `loop`: path `answer` / `intent:answer` for `turn.answer_lane`; Answer without a screenshot gets the blind prompt
  and no marks; `_kind` sends Answer as the worker's `look` route.

### Follow-ups and task context, PR 1: the conversation log and done records (December 2026)

- `convlog.py`: the conversation log (memory only, the last 50 turns or 30 minutes): one `Entry` per turn (words and
  their source, lane, `done` records, what was said, lists shown, front app id and title hash). `act()` records a
  `Done` (verb, target, result, source) for each action it ran (`convlog.record`; Files steps unwrapped from term_*;
  never a typed value); `session._write_log` is the one writer, in `handle`'s finally (every lane, Autopilot too).
  A task keeps its `turn_ids`; `working_state(task)` derives the page open and its search, the app, the file, the last
  list, the step and the screen note from its own turns.
- `packet.py`: sections `working` (pinned, never cut) and `done` (newest first, budgeted; trimmed after the screen),
  both fenced as data; turns chosen newest-first by the token budget (the latest never cut; 300 characters of words,
  200 of what was said); the Files packet's cap is 500 tokens (was 300). The trace keeps `task_working` and
  `task_done` sizes only. Nothing routes on any of this yet (PR 2).


### Follow-ups and task context, PR 2: the intent call decides follow-ups (December 2026)

- `resolve.OBVIOUS`: the decisions code keeps in intent mode. `session._resolve` sends every other turn to the intent
  call (`turn.followup_open`, provisional `intent:pending` continue) and keeps the word rules' answer
  (`turn.backup_decision`) for a failed call.
- `intent_call.SYSTEM` (three steps: which task, which lane by what finishing needs, the goal now), `parse` (`task`,
  `back_to`), `context_block` (the DATA block, cap and trim order), `user_message(words, context=…)`.
- `session._apply_followup` (continue, new, back to a real paused task), `_handover_lines`, `STATE.running_autopilot`
  ("I stopped …"); `TaskRecord.goal_now` and `handover` (memory only); `packet.earlier` (the handover, fenced).
