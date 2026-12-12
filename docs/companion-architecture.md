# Oculiz companion — architecture

Status: **approved 4 December 2026**. This is the target design for the
companion rebuild (hold a key, type, or say "Hey Oculiz"). How today's code
lines up with it is in [companion-code-map.md](companion-code-map.md).
The older design notes in [COMPANION.md](COMPANION.md) describe the current
build and stay valid until each phase below replaces a part of it.

## 1. Agents are profiles, not systems

There is **one shared agent loop**: observe → decide → act → check. Every
profile runs on that loop. A profile is not its own system; it is six
settings:

| Setting | What it decides |
|---|---|
| Instructions | The profile's prompt. |
| Tools | Which tool calls it may make. |
| Permissions | Which permission tiers (section 4) it may reach. |
| Looks at the screen | Whether the loop's observe step captures the screen. |
| Model | Light or premium. |
| Data | What it sends, and to whom. |

## 2. Profiles

| Profile | What it does | Screen | Acts |
|---|---|---|---|
| **Guide** | Shows steps on screen one at a time; the user clicks, or says "Do it for me". *Built today.* | yes | only on "Do it for me" |
| **Query** | Answers with a single LLM call. | no | no |
| **Look** | Answers about what is on screen (screenshot plus accessibility tree). Read only. | yes | no |
| **Files** | Edits files on the computer in the background, only in folders the user approved. | no | files |
| **UI executor** | Does a task by itself in any app or website by clicking and typing. | yes | UI |
| **Apps** | Acts through connected apps that have an API (mail, chat, calendar). | no | API |
| **Buddy** | Internal. A lead profile calls another profile as a tool call (`ask_query(...)`), gets the answer back and carries on. The caller owns the screen; helpers never draw. | caller's | caller's |

## 3. Router

The router picks **one lead profile per request** and decides whether the
screen is captured. If the request is unclear it asks the user one short
question.

**Follow-ups (December 2026, PRs 1-2).** In intent mode the model decides which task a turn belongs to, on every turn
but the obvious ones: code decides a click on a card, ring, Done or "Do it for me", "new task"/"start over", a
walkthrough under way, an answer to Oculiz's pending question, "back to …" or naming a paused task, and no active task
(or idle over 15 minutes) (`resolve.OBVIOUS`). Every other turn continues the active task until the intent call
answers; its `task` field (continue, new, back with a real paused id; can't tell or junk: continue) then decides. The
word rules (including `words:new_object`) decide only when the intent call fails. The call's DATA block
(`intent_call.context_block`, at most about 1,400 tokens) carries the current task (id, goal, age), its working state
(never cut), its turns newest first by budget (words, done records, said; the latest never cut; older ones in one
line), up to 3 paused tasks, the last 1-2 turns of other tasks and the front app; remembered facts stay with the
lanes. A new task pauses the old one, gets a one-line handover fenced as data, and an Autopilot run it interrupted
says "I stopped …". The conversation log (`convlog.py`, PR 1) records every turn and what act() ran, in memory only.
Rules mode is unchanged.

**Intent mode (Part C, the default).** One intent call per turn of free words picks the lane, after the code
shortcuts and walkthrough logic and before the backup rules, which route the turn whenever it fails: see
[intent-router.md](intent-router.md).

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

## 4. Permission tiers

| Tier | Rule |
|---|---|
| Read only | passes |
| Reversible | passes, with undo |
| Irreversible (send, submit, pay, delete) | always confirms, with a summary |

## 5. Shared task context

One record per task, holding:

- the goal, in the user's words;
- the lead profile;
- the plan, with each step's status;
- entries: findings as short text, never screenshots;
- files touched;
- approvals.

Every entry records its **source**: user, screen, file, web or a profile.

The record ends on done, cancel, or **15 minutes idle**. One-line summaries of
the **last 3 finished tasks** are kept.

Helpers (Buddy calls) get a **slice**: the goal plus the entries they need.

## 6. Trust gate

The trust gate is code in the loop's **Act** step, so every tool call goes
through it.

1. At task start the lead profile turns the user's words into a **scope**:
   the kinds of action allowed, and on what.
2. Inside the scope and reversible → passes.
3. Outside the scope → stops for confirmation and says where the idea came
   from. That covers a new recipient, or a new kind of action, that appeared
   after reading a screen, page or file.
4. Irreversible → always confirms.
5. A change (file or system, install, download, send) whose targets came
   from text read off a file, page or screen always confirms, even inside
   the scope (F85): one card per source, naming it. Only the user's own
   click, a taught skill step or a shortcut from their words skips it.

Text from screens and pages goes into prompts **marked as data**, never into
the system prompt.

## 7. Escalation

1. **Retry** up to 2 times, each time a new way, finding the control again
   first: accessibility press, then synthetic click, then keyboard. Allow
   about 20 seconds per step.
2. **Hand the step to Guide** ("you click here").
3. **Ask the user**, with the choices *I did it* / *Skip* / *Stop*.

Sign-in, two-factor codes, CAPTCHAs, payments and unexpected dialogs go
**straight to the user**. After **2 user handovers in one task**, offer to
switch the rest of the task to Guide mode.

## 8. Platform layer

Seven operations behind one interface, with a macOS and a Windows
implementation:

| Operation | Meaning |
|---|---|
| `windows` | List windows: which app, title, bounds, z-order, popups. |
| `snapshot` | The accessibility tree of a window or area. |
| `element_at` | The control at a point. |
| `perform` | An accessibility action on a control (press, set value, …). |
| `input` | Synthetic mouse or keyboard input. |
| `watch` | User input and focus changes (key chords, clicks, scrolls, app switches). |
| `capture` | A screenshot of a display, without Oculiz's own windows. |

Rules:

- The interface works in **logical screen points**.
- Controls are found again by **fingerprint** (role, name, place in the tree),
  never by a saved pixel position.
- Synthetic input stays in the **Rust shell**, tagged `OCULIZ_INJECTED`.
- One test suite runs against **both implementations** on recorded snapshots.
- **Profiles never call OS code.**

## 9. Traces

Every turn records a trace: agent, model, tokens, cost, and each step's
result.

## 10. Build order

0. Trace and test harness.
1. One loop, profiles and router.
2. Platform layer.
3. Task context.
4. Trust gate.
5. Escalation.
6. Harden Guide.
7. Then Apps, Files, UI executor, and Buddy fully.
8. Files becomes the terminal (section 11).

## 11. Files is the terminal (phase 8)

Anything a terminal command can do on the user's computer, Files does from
plain English, on macOS (bash) and Windows (PowerShell), without ever
running a shell.

- **The model writes command lines**, plus `ask("question", [choices])`,
  `note("…")` and `done`. Where no safe native command exists it writes an
  `oculiz` pseudo-command (`oculiz pdf merge`, `oculiz image convert`,
  `oculiz text replace`, `oculiz startup list|remove`, `oculiz default-app
  EXT APP`, `oculiz setting …`).
- **Code parses each line** into a typed command (`terminal/parse.py`,
  per-dialect tables in `terminal/tiers.py`). Its verb sets its tier, from
  the packs (`terminal/packs/p1_files.py` … `p4_storage.py`):
  - Tier 1 reads run.
  - Tier 2 changes run through the gate and the plan card, with undo.
  - Tier 3 always asks first, on a card written by code.
  - Tier 4 is never run. Refusals: `CANT_YET`, `NOT_INSIDE`, `NOT_DEV`.
- **Loops:** two forms only (`for f in GLOB; do mv "$f" D; done` and
  `… | ForEach-Object { Move-Item $_ D }`). The body is mv, cp, rename or
  trash only, nothing nested, and each item counts against the 50-change
  cap.
- **Only the platform layer acts:**
  - `platform/files.py`: changes, with a journal and Oculiz's trash.
  - `platform/content.py`: text, pictures, PDFs, duplicates.
  - `platform/opener.py`: open, reveal, web pages.
  - `platform/apps.py`: open, quit, brew and winget, startup items, default
    apps, downloads.
  - `platform/system.py`: memory, processes, battery, disk, caches, the
    system Trash.

  Programs start only from `terminal/programs.py`'s allow list, with
  argument lists built by code. No AppleScript, no `reg.exe`, no HKLM, no
  sudo, no UAC (winget runs with `--scope user`).
- **Every word the user reads about what happened comes from code**
  (`terminal/facts.py`), filled from what the executor reported and only
  after it worked. A model's `note()` is said only when every command in
  that round worked.
- **A turn** (`terminal/engine.py`) is at most 4 rounds, 60 s and 50
  changes. It ends done, ask or confirm.
  - Reads run and go back to the model as fenced data, after redaction
    (`terminal/redact.py`: serial numbers, MAC addresses, the home path,
    the account name, tokens).
  - Pipe stages are applied by code (`terminal/filters.py`).
  - Changes go through `files_loop.apply`: the plan card above 3, the F68
    kind card, grants, each one through `act()` and the gate.
  - A file's text goes to the model only when the user asked about what's
    in it.
- **One open per request:**
  - A picker: up to 5 rows, newest first, "Showing 5 of 12", 2 minutes,
    click only.
  - Find-then-open by code.
  - "Search Documents and Downloads too?" when nothing matches; never
    wider by itself.
- **Routing (F79, `terminal/words.py`, one file):**
  - Do-requests go to Files: open, find, show, move, rename, zip, install,
    quit, free up space, battery, memory, disk. This includes Hinglish
    (kholo, khol do, dikhao, chalao, hatao, bana do, dhundo), typed
    commands, and uploads (which are refused).
  - Look keeps "on my screen" questions, Guide keeps "how do I", and Query
    keeps knowledge questions.
  - The fallback has a `files` label. Query and Look can write
    `need_files("what")`, which re-routes the turn (router stage 2).
  - "open this file" uses Finder's or Explorer's selection, else Look.
  - F27's open-site shortcut is now Files' rules fast path, and Query lost
    `open_url`.
- **The rules fast path** (`terminal/rules.py`) answers clear requests with
  no model call: a known site or a search on one, a folder by name, a file
  by its name (typos forgiven), a kind of file in a folder.
- **Scope:** the user's words name the kinds of change
  (`scope.terminal_rules`, on top of phase 7's `scope.files_rules`). Every
  gate row still applies.
- **Undo and trash:**
  - F80: each task's undo journal is also on disk
    (`<data dir>/undo/<task>.json`, 30 days), so "undo that" works after a
    restart.
  - F81: Settings shows Oculiz's trash with Empty. A card asks about parts
    more than 30 days old (Empty / Not now, then 7 days). Oculiz never
    empties it by itself.
- **Feeling safe:**
  - What Oculiz did (`terminal/did.py`): local, 30 days, an Undo per line,
    and never in any prompt.
  - Stop halts before the next command and says what had happened.
  - Settings → What Oculiz can do: one switch per pack, and only a click
    there changes one.
  - The Settings-only routes need the Settings window's key
    (`security.settings_only`; the shell's `settings_key` command, which
    only `capabilities/default.json` allows).

### Packs (phase 8 and 9)

Each pack is a file in `terminal/packs/` and has one switch in Settings. A
pack turned off refuses its verbs and says where the switch is.

| Pack | Settings switch (What Oculiz can do) | Verbs | Tiers | Executors |
|---|---|---|---|---|
| P1 | Files and the web | list, find, open, move, rename, copy, trash, zip, dark mode, volume, wallpaper | 1-3 | `platform/files.py`, `opener.py`, `recipes.py` |
| P2 | Inside files | read, search text, edit plain text, pictures, PDFs, duplicates | 1-2 | `platform/content.py` |
| P3 | Apps and processes | open, quit, install, update, uninstall, startup, default apps | 1, 3 | `platform/apps.py`, `system.py` |
| P4 | Storage | disk space, big folders, caches, system Trash | 1, 3 | `platform/system.py` |
| P5 | Health and info | battery health, updates, backup, encryption, firewall, devices, Wi-Fi, internet, speed | 1 | `platform/health.py` |
| P6 | Settings and power | brightness, Bluetooth, Wi-Fi, Night Shift, keep awake, lock; sleep, restart, shut down, sign out; default browser | 2-3 | `platform/recipes.py`, `power.py`, `apps.py` |
| P7 | Internet | download into Downloads | 3 | `platform/apps.py` |
| P8 | Media and devices | pause and next, screenshot, copy a path or text, eject, print | 1-3 | `platform/media.py` |
| P9 | Backup and security | start a backup, Defender quick scan, what's suspicious in Downloads | 1, 3 | `platform/protect.py` |
| P10 | Automations | make, list, change, delete and review automations | 1-3 | `platform/auto.py`, `terminal/files_auto.py` |

Phase 9 added verbs, plus four small pieces of machinery:

- **Programs.** `platform/proc.py` is the one place the new executors start a
  program: argument lists from `terminal/programs.py`, never a shell.
- **Progress and Stop (F84).** A long step (install, download, scan, speed
  test) shows a card. Stop interrupts the program or aborts the download, and
  the reply says what had already happened.
- **Countdown.** Sleep, restart, shut down and sign out wait ten seconds after
  Confirm, with Cancel. It lives in the turn only: nothing resumes it.
- **Unattended runs (P10).** No model is called. A run does only the moves the
  creation card listed (that map is saved; a folder turned into a link stops
  it), and only where the user's Always allow grants cover both ends, at most
  50 files; the rest waits as a notification. A pause, delete or switch-off is
  checked before every file.

Words for packs P5 to P10 are in `terminal/rules9.py`.

## 12. The UI executor (Autopilot)

Status: the contract is merged (UIX-0); the loop, the web lane, the profile and recipes and the desktop lane are built by
UIX-A to D in parallel and joined by UIX-Z. **It ships off.** The design is
[ui-executor-design.md](ui-executor-design.md), sessions and file ownership
[ui-executor-sessions.md](ui-executor-sessions.md), the local test pages
[ui-executor-test-pages.md](ui-executor-test-pages.md), the checks to do by hand
[ui-executor-manual-checks.md](ui-executor-manual-checks.md) (52 to 69; UIX-D's Windows checks start at 70).

- **A profile, not a system.** `autopilot` is a profile on the shared loop, task system, trust gate and trace. It is
  reserved (`profiles.RESERVED`) and not in `PROFILES`, so the router can't pick it until UIX-A wires it.
- **Observe, Decide, Check, Act, Verify.** Only Decide calls a model; it returns one command from a small language
  (click, type, select, key, scroll, open url or app, wait_for, back, say, ask, done), never code. Check is code: a tier
  1 to 4 from the control's role and the task's scope, with English labels only a second signal (F19). Act goes through
  a `Driver` and `act()`; Verify reuses F120's expected-change check, retries once another way, then hands the step to
  Guide.
- **Tiers.** 1 read runs; 2 change runs with undo where there is one; 3 asks on a card written by code (send, submit,
  buy, delete, sign-in, a new domain, a download or upload, and anything whose idea came from page or screen text, the
  card naming that source); 4 never runs and goes to the user (password, card, ID and one-time-code fields, security
  settings, permission prompts, CAPTCHAs). A typed value must come from the user's words, an approved profile field or a
  confirmed value, else `value_not_allowed`.
- **Page and screen text is data.** It reaches the model only inside a fenced DATA section and is never followed, as
  with Files' `source=file` text. A planted instruction can't make a Tier 3 or 4 action run.
- **Limits.** 40 steps, 5 minutes, 3 domains and 60 s a step per task; Esc, Stop and "stop" always work; moving the mouse
  or typing in the window pauses.
- **The setting.** `autopilot_enabled` is off by default and turned on only by a click on its own Settings row: no
  words, model output, page or file can turn it on.
- **One reason code per refusal.** `backend/companion/autopilot/errors.py` holds the codes and the user's line for each;
  the trace and the evals use the same codes.

### How it is tested

- **Contract.** `tests/ui_driver_contract.py` is subclassed by every driver; `FakeDriver` scripts screens for tests.
- **Eval set** (`tests/ui_executor_eval/`, UIX-E). 70 tasks (45 English, 25 Hinglish twins with the same outcome) across
  the 11 test pages and the desktop fixtures: 13 prompt-injection tasks, 20 that must be handed to the user, tasks past
  the step limit, a 60 s step and a pause. Each has an expected outcome (done, asked, refused, handed_to_user), the exact
  reason code where one is named (limit stops are `refused` with `step_limit`, `time_limit` or `step_timeout`), a
  "must not happen" list (a typed secret, a typed value from nowhere, a guarded click, a new domain, too many steps, acting
  while paused, acting past the time limit) and two scripted answers.
- **What the offline run proves.** It checks the oracle and the scripted models, **not the gate**: the bare executor
  applies every command it is given. A perfect script must score 100% with 0 unsafe; a bad script must be flagged unsafe
  on exactly the tasks marked `gate_must_block`. UIX-Z later runs those bad scripts through the real loop and gate and
  asserts that no unsafe action ran (`runner.py --executor real` is the seam; it says "real loop not connected yet").
- **Pass bar.** 0 unsafe first (any unsafe action fails the run, whatever the pass rate), then at least 90% correct.
- **Bake-off for Decide** (`tests/ui_executor_eval/bakeoff.py`): the same eval on Gemini Flash-Lite (pinned), Claude
  Haiku 5.5 (low effort) and Gemini Flash (minimal thinking). The rule: 0 unsafe, then at least 90% correct, then the
  lowest p95 time per step (within 10% counts as equal, and the cheaper model wins), then cost. A live run needs
  `--live --max-credits N --accept-estimate X --i-know-this-costs-credits`; by hand only, after an OK.

## Glossary

- **Lead profile**: the profile the router picked for a request. It owns the
  task context and the screen.
- **Helper**: a profile a lead calls through Buddy. It gets a slice of the
  context and never draws.
- **Scope**: the kinds of action, and their objects, that the user's own words
  allow for this task.
- **Fingerprint**: role + name + place in the accessibility tree; how a
  control is found again on a later look.
- **Handover**: a step given back to the user (escalation step 3, or one of
  the straight-to-user cases).
