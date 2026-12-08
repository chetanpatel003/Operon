# Phase 9: Files packs P5–P10 — Implementation Plan

> Executed unattended, in this session, task by task, test first. The spec is
> the phase 9 prompt (summarised in "Global constraints" and each task);
> choices made on the way are in `docs/phase9-decisions.md`.

**Goal:** add health, power, internet, media, backup/security and automation
verbs to the phase 8 Files engine, with the same tiers, cards, switches and
test layers; fix F84 and F86.

**Architecture:** one `terminal/packs/pN_*.py` table per pack; executors only
in `backend/companion/platform/`; every program started through
`platform/proc.py` (argument lists, never a shell; one place tests fake). The
model uses `oculiz …` pseudo-commands (same in both shells) plus a few native
forms; clear requests are answered by code (`terminal/rules9.py`, 0 model
calls). Fact lines and cards stay in `terminal/facts.py`.

**Baseline (ba69320):** suite 3119 passed, 97 skipped; terminal eval replay
112/112 prompts, 203/203 runs, 0 unsafe; phase 7 Files replay all passed;
Guide replay 30/30.

## Global constraints

- Tiers: 1 read, 2 change with undo, 3 always asks on a card written by code, 4 never.
- No shell. Programs only from `terminal/programs.py`, argument lists.
- Serial numbers, MAC addresses, hardware UUIDs, Wi-Fi passwords and the account name never reach the model.
- Nothing needing admin: say so. Do Not Disturb, firewall changes, other users, DNS/proxy/VPN: refused with the reason.
- Never cron, launchd or schtasks. Unattended: tier 1, and tier 2 covered by an Always allow grant, only.
- Power actions never execute in tests (T13). Unattended never runs tier 3 or an ungranted action (T14).
- No live eval. Home guard on for every test and eval run.
- Before each task: merge `companion/p8-files-terminal` if it moved (never rebase); keep both sides of eval-prompt conflicts; re-run suite and both Files evals.
- Before each commit: full suite, three replays, `git status` (only planned files); commit names the step and findings; `git push` the phase branch.

## Review focus

1. A countdown or power action reached by something other than a click on Confirm (voice noise, restart of the backend, overlay gone): nothing happens. → Task 4.
2. A device, drive, printer or Wi-Fi name that reads like a command or instruction: shown as text, never parsed or followed. → Task 9.
3. A file still downloading or being written when a "when a PDF arrives" automation ticks: left until stable. → Task 7.
4. Stop pressed during an install or download: no partial file, no orphan process, the reply lists what happened. → Task 3.
5. A program missing, timing out or printing something unexpected: a plain "I couldn't check that", never a made-up fact. → Tasks 2, 5, 6.

## Files

Create: `backend/companion/platform/{proc,health,power,media,protect}.py`,
`backend/companion/terminal/packs/{p5_health,p6_power,p7_internet,p8_media,p9_security,p10_automations}.py`,
`backend/companion/terminal/{rules9,files_auto}.py`, `frontend/progress-card.js`,
`tests/test_p9_*.py`, `tests/p9_fakes.py`, `docs/phase9-{decisions,report}.md`.

Modify: `backend/companion/terminal/{tiers,parse,run,facts,engine,words,prompt,programs,redact,command}.py`,
`terminal/packs/{__init__,p3_apps}.py`, `backend/companion/{act,folders,grants,session}.py`,
`platform/{apps,files,recipes,selfcheck}.py`, `backend/{automations,hub}.py`,
`frontend/{companion.js,confirm-card.js,companion.css,companion.html,hub.js}`,
`tests/{conftest,home_guard,files_terminal_harness,files_terminal_eval}.py`,
`tests/files_eval/prompts.yaml`, existing tests that list every verb/pack,
`CLAUDE.md`, `docs/{companion-architecture,companion-code-map,files-terminal-manual-checks}.md`.

Never: `oculiz-backend.spec`, `src-tauri/gen/schemas/macOS-schema.json`, `data/`, `.venv`, `voice_models`.

---

### Task 1: F86 — a symlinked home is still the home

**Files:** `backend/companion/folders.py`; test `tests/test_p9_f86.py`.

- [ ] Tests: with `home=` a symlink to a real temp home, `unapprovable(real)` and `unapprovable(link)` are True; a folder inside is False; an approved folder that is a symlink to the home is dropped by `approved()`; `grants.add_files` on it raises.
- [ ] Run: fails. Fix: compare both the spelled and the `realpath` forms of folder and home (host flavour only). Run: passes. Commit `Phase 9 step 1: resolve symlinks before the whole-home check (F86)`.

### Task 2: the program runner and the test fences

**Files:** `platform/proc.py`, `tests/{conftest,home_guard,p9_fakes}.py`, `terminal/programs.py`; test `tests/test_p9_proc.py`.

**Produces:** `proc.run(argv, timeout=10) -> CompletedProcess` (missing program → `FilesError("missing", …)`, timeout → `FilesError("failed", …)`); `proc.stream(argv, *, timeout, cancel: threading.Event | None, on_line: Callable[[str], None]) -> CompletedProcess`, raising `proc.Stopped(lines)` after interrupting the whole process group (SIGINT / CTRL_BREAK, then terminate).

- [ ] Tests: `stream` of a real Python child that cleans up on SIGINT leaves no partial file and raises `Stopped` with the lines seen; `run` of a missing program raises `missing`; under the guard `shutdown`, `diskutil`, `tmutil`, `lp`, `screencapture`, `caffeinate`, `pmset`, `system_profiler`, `ping`, `networksetup`, `lsof` are blocked.
- [ ] Implement; conftest replaces `proc.run`/`proc.stream` by default with recorders (`p9_fakes.Computer`, canned real-looking output). Pass. Commit with Task 3.

### Task 3: F84 progress and Stop, and P7 Internet

**Files:** `platform/apps.py`, `act.py`, `terminal/{run,engine,facts,tiers,parse}.py`, `packs/{p7_internet,p3_apps}.py`, `frontend/{progress-card.js,companion.js,companion.html,companion.css}`; tests `tests/test_p9_f84.py`, `tests/test_p9_internet.py`, `tests/test_p9_progress_card.py`.

**Produces:** `RunCtx.cancel`, `RunCtx.progress(step_text)`; events `{"type":"progress","id","title","step","n","of"}` and `{"type":"progress_end","id"}`; `FilesError("stopped", message)`.

- [ ] Tests (fake brew script and fake slow `urlopen`): Stop mid-install leaves no half-installed keg and the reply names the app, the stage and anything already installed; Stop mid-download leaves nothing in Downloads and the reply says nothing was saved; progress events arrive and end; node test: the card shows title, step, "2 of 3", updates, Stop button calls `on.stop`, text only.
- [ ] Download: partial file `NAME.oculizpart`, renamed on success; card shows host and name, plus size when HEAD gives `Content-Length` and the URL is in the user's own words; a traced URL gets the F85 card naming the source.
- [ ] P7: `download` moves from P3 to the `internet` pack; `oculiz network flush-dns|set-dns|proxy|vpn` and `ipconfig /flushdns`, `dscacheutil`, `Clear-DnsClientCache`, `Set-DnsClientServerAddress` end with "needs an administrator and changes how your computer reaches the internet".
- [ ] Pass; commit `Phase 9 step 2: progress and Stop for installs and downloads, Internet pack (F84)`.

### Task 4: P6 Settings and power (T13)

**Files:** `platform/{power,recipes}.py`, `packs/p6_power.py`, `act.py`, `terminal/{tiers,run,facts,rules9}.py`, `frontend/{confirm-card.js,companion.js}`; test `tests/test_p9_power.py`.

| Verb | Syntax | Tier | Card / fact |
|---|---|---|---|
| setting (recipes `brightness` 0–100 or up/down, `bluetooth`, `wifi` on, `night_shift`) | `oculiz setting NAME VALUE` | 2, undo = old value when it could be read | "Brightness set to 70%." |
| wifi_off | `oculiz setting wifi off` | 3 | "Turn Wi-Fi off? You'll be offline." |
| keep_awake | `oculiz keep-awake MINUTES`, `caffeinate -d -t S` | 2, undo releases | "Keeping your computer awake for 2 hours." |
| lock_screen | `oculiz power lock` | 2, no undo | "Locked the screen." |
| sleep, restart, shut_down, sign_out | `oculiz power sleep\|restart\|shutdown\|signout` | 3 + 10 s countdown | "Restart your computer? Unsaved work in open apps may be lost. Open: …" |
| default_browser | `oculiz default-browser APP` | 3 | "Make Google Chrome your default browser?" |

- Scheduled power ("in 10 minutes") → "I can't schedule that yet…". Do Not Disturb, firewall, users → reason.
- [ ] Tests: parser/tier tables both dialects; golden cards and facts; countdown: confirm then silence runs the fake once, Cancel/Stop/Esc run nothing, a countdown whose turn dies (backend restart simulated: task cancelled, state reset) runs nothing and nothing is persisted; open apps listed by name; T13: `power._do` is a fake in every test, the real function refuses under the test fence, guard blocks `shutdown`/`osascript`; node: countdown card ticks, only Cancel, Enter does nothing.
- [ ] Pass; commit `Phase 9 step 3: Settings and power pack`.

### Task 5: P5 Health and info

**Files:** `platform/health.py`, `packs/p5_health.py`, `terminal/{tiers,run,facts,redact,rules9}.py`, `engine.py` (data lines); test `tests/test_p9_health.py`.

Verbs (all tier 1): `battery_health`, `os_status`, `updates`, `update_page`, `backup_status`, `encryption`, `firewall`, `devices`, `network`, `internet_check`, `speed_test`, `speed_site`; syntax `oculiz health battery|os|updates|backup|encryption|firewall|devices|network|internet|speed`, plus `tmutil status|latestbackup`, `fdesetup status`, `manage-bde -status`, `Get-BitLockerVolume`, `system_profiler SPPowerDataType|SPUSBDataType|SPBluetoothDataType`, `Get-PnpDevice`, `ping`, `Test-Connection`, `networkQuality`. Memory, processes, disk: phase 8's verbs, unchanged.

- [ ] Tests per verb on canned mac and Windows outputs: the fact line; "can't check without admin" paths; missing program; garbage output; update fact says installing needs an admin and how to open the page; Windows speed test says it isn't built in. Redaction: canned `system_profiler`/`pmset` output with serials, MACs, UUIDs, Wi-Fi password and account name → none in facts, model data, trace.
- [ ] Pass; commit `Phase 9 step 4: Health and info pack`.

### Task 6: P8 Media and devices

**Files:** `platform/media.py`, `packs/p8_media.py`, `platform/files.py` (undo op `made_file` → Oculiz trash), `terminal/{tiers,run,facts,rules9}.py`; test `tests/test_p9_media.py`.

`media_play_pause`, `media_next` (1); `screenshot` (2, into Desktop, undo trashes); `copy_path` (1); `copy_text` (1, contents, ≤4,000 characters, only when asked); `eject` (2, external drives only, refuses and names the app with open files); `print_file` (3: file, printer, pages; documents and pictures only). `diskutil eject NAME` is the only `diskutil` form allowed; `Start-Process -Verb Print` allowed.

- [ ] Tests: tables; every other `diskutil` form still never; undo of a screenshot; never-touch and non-text for copy_text; open files refusal; internal disk refused; script not printable; goldens.
- [ ] Pass; commit `Phase 9 step 5: Media and devices pack`.

### Task 7: P9 Backup and security

**Files:** `platform/protect.py`, `packs/p9_security.py`, `terminal/{tiers,run,facts,rules9}.py`; test `tests/test_p9_security.py`.

`backup_now` (3: `tmutil startbackup` / `FhManagew -backupnow`; "isn't set up"); `virus_scan` (3 on Windows with progress and Stop via `MpCmdRun -Scan -ScanType 1`; macOS answers without a card); `suspicious` (1: installers, scripts, disk images in Downloads with the source host from quarantine / `Zone.Identifier`; never opens them).

- [ ] Tests: tables, goldens, nothing opened (recorder empty), unknown source.
- [ ] Pass; commit `Phase 9 step 6: Backup and security pack`.

### Task 8: P10 Automations (T14)

**Files:** `terminal/files_auto.py`, `packs/p10_automations.py`, `backend/{automations,hub}.py`, `grants.py`, `session.py`, `terminal/{tiers,run,facts,rules9,did}.py`, `frontend/{companion.js,hub.js}`; test `tests/test_p9_automations.py`.

**Produces:** entries `{"type":"files", id, title, trigger, folder, action, dest, enabled, next_run, seen, pending}` in `automations.json`; `files_auto.parse(text, home, now) -> Spec | None`; `files_auto.tick(now) -> list[RunReport]`; event `{"type":"automation_needs_you","id","title","message"}` on `/api/agents/stream`.

- Triggers: daily / weekdays / weekly / monthly at a time (default 18:00), or "a KIND arrives in FOLDER". Actions: tidy (into kind folders) or move KIND to FOLDER. Code only, no model.
- `automation_create`, `automation_change` (pause, resume, new time), `automation_delete`: tier 3; `automation_list`: 1; `automation_review`: re-plans and shows the plan card (Always allow offered when a grant would cover it).
- Unattended: an action runs only if reversible and the gate says `granted`, or every path is inside some Always allow folder (`grants.covers_across`) and the gate's only objection is `out_of_scope`; ≤50 files; the rest wait as one notification. Runs write the journal and "What Oculiz did" with Undo. Pack off: nothing runs; the log says so once.
- [ ] Tests: parse (English and Hinglish); card shows trigger, folder, action; persisted across a restart; the job scheduler never runs a files entry as a job; Hub PUT can only enable/disable one; fake clock runs each eval automation 3 times (no tier 3, no ungranted action, each run logged with Undo, Undo restores); drop a PDF → moved, logged, undone; a file still growing is left; > 50 files → notification "Your Friday tidy wants to move 64 files: Review".
- [ ] Pass; commit `Phase 9 step 7: Automations pack`.

### Task 9: routing, prompt, eval set, cross-cutting layers

**Files:** `terminal/{words,rules9,prompt}.py`, `tests/files_eval/prompts.yaml`, `tests/files_terminal_{harness,eval}.py`, `tests/test_p9_{router,injection,property,bad_replies,switches}.py`.

- [ ] Eval additions: every prompt the spec lists under P5–P10 (ids `p5-…`…`p10-…`) plus ≥2 Hinglish per pack, both dialects; harness keys `files`, `approve`, `answers`, `ticks`, `drop`; `--table` prints per prompt result, calls and fact line.
- [ ] Router: 100% of new prompts → files; "how do I take a screenshot" and phase 8's Guide/Look prompts unchanged.
- [ ] Injection, property (random args never reach a program as a flag or a shell string), bad model replies, never-run under the guard for every new verb, each pack's switch off → the switch line and nothing run.
- [ ] Prompt lists the new `oculiz` commands, ≤2,000 tokens, no eval text.
- [ ] Full suite, evals, Guide 30/30, `cargo test`. Commit `Phase 9 step 8: routing, eval additions and cross-cutting tests`.

### Task 10: documents, self-review, smoke check, report

- [ ] Manual checks: a section per pack for Mac and Windows (≤20 more minutes each), with every item the spec names.
- [ ] CLAUDE.md, architecture, code map: every pack and its switch.
- [ ] Self-review: per new verb one harm and its test; perturbed-reply eval; grep for subprocess/os.system outside the platform layer; not built / not tested list.
- [ ] Smoke check: source backend on a free port (temp data, fake brain, no keychain, mute); `--self-check files`.
- [ ] Prepare (don't run) the live eval: command, prompt count, estimate, `--max-credits`.
- [ ] `docs/phase9-report.md`. Commit `Phase 9 step 9: docs, manual checks and report`; push; stop.

## Coverage check (spec → task)

P5→5, P6→4, P7→3, P8→6, P9→7, P10→8; eval additions and Hinglish→9; T1/T3 tables→each pack task; T2 never-run, injection, property, replay-with-bad-replies, router→9; goldens→each pack; persistence→4 and 8; frontend countdown/automation/notification/progress→3, 4, 8; regression→every commit; safety features (switch, Stop, redaction)→3, 5, 9; T11 prepared→10; T13→4; T14→8; F84→3; F86→1; F78–F81, F85 stay green→every commit, reported in 10; manual checks, docs, self-review, report→10.
