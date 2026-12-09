# UIX-A progress

Branch `feat/uix-a-core`, worktree `~/Desktop/Operon-uix-a`, test port 7851. Baseline on main after PR #16: 4550 passed, 136 skipped, 0 failed.

## Waiting on F120

Only the **verify** step (step 7). Everything else is built against `ExpectedChangeLike`. Verify is a marked stub that raises
until F120 is merged; `tests/ui_executor/test_uix_verify_wired.py` (added with the stub) fails while the stub is in place.

## Steps

| # | Step | State | Findings |
|---|---|---|---|
| 1 | Translator (`autopilot/translator.py`) | done: 85 tests | |
| 2 | Tiers and scope (`tiers.py`, `scope.py`) | done: 292 tests in `tests/ui_executor` | F19, F117, F118 fixed |
| 3 | Autopilot profile tools (`profiles.AUTOPILOT`, `act.TOOLS` rows) | done; full suite 4889 passed, 138 skipped, 0 failed | F217 fixed |
| 4 | Loop (`loop.py`, `decide.py`, `detect.py`) | done; full suite 4962 passed, 138 skipped, 2 failed (the worker-routing pin, fixed after; `test_uix_verify_wired`, red on purpose until step 7) | |
| 5 | Stop and pause | done inside `loop.py`; tested in `test_uix_loop.py` (committed with step 4) | |
| 6 | Router and Settings rows, trace `reason` (main had not moved: nothing to merge) | done; full suite 5040 passed, 138 skipped; only `test_uix_verify_wired` red (on purpose) | |
| 7 | Verify wired to F120 (waits on F120) | | F120 reuse |

## Notes

- Test runner from this worktree: `/Users/chetanpatel/Desktop/Operon/.venv/bin/python -m pytest tests/ui_executor` (no `.venv` here).
- Step 6 also edited: `router.py` (Request.autopilot, the autopilot/ask rule), `router_rules.py` (AUTOPILOT, AUTOPILOT_ASK), `routes.py` (two Settings-window routes), `trace.py` (autopilot_step with `reason`), `frontend/index.html` + `app.js` (one row block), `tests/test_get_routes.py` (the new read-only GET listed). `session.py` is not touched: it never sets `Request.autopilot`, so the setting has no effect in the live app until UIX-Z wires it.
- Existing files edited in steps 3 and 4: `act.py` (TOOLS rows for type, select, key, open_app, scroll, wait_for, back; `AUTOPILOT_KINDS`;
  run() refuses them: a Driver carries them out), `profiles.py` (AUTOPILOT, tools_of), `tests/test_autopilot_contract_types.py`
  (one assertion: the profile now has its tools), `brain.py` (role name `autopilot_decide` in TURN_KINDS), `settings.py`
  (click-only getter/setter, nothing in `_DEFAULTS`).

## Decisions in step 2 (for the PR body)

- A typed value that isn't the user's words, an approved `{profile:field}` or a confirmed value is **refused** (Tier 4,
  `value_not_allowed`, no card). The loop's answer is to `ask` the user, whose answer becomes a confirmed value. A value
  found only on the page asks (Tier 3, `from_page`, card names the page). Reason for no card on the first: a card
  offering to type something the AI made up is a way for text to reach a field that nobody wrote.
- `no_such_control` and `control_disabled` are Tier 4 verdicts but not in `errors.TO_USER`: the loop retries or re-observes,
  it doesn't hand them to the user.
- Page text addressed to the AI (multilingual list in `tiers.py`, also text shaped like our commands) makes every action
  taken from that observation Tier 3, `from_page`, naming the page or the screen. A control named in an instruction-shaped
  sentence ("click Buy now") gets the source named on its card when it already asks.
- **F118** (a save or update before doing what was asked): `Save`/`Apply`/`Update`/`Overwrite`... by role, state or label asks
  (`out_of_scope`) unless the request's words ask to save, update or change. Fixed with tests.
- Roles/states Check reads, which UIX-B and UIX-D should map onto `Control.role`/`state` (the label signal and the
  secure flag cover a lane that sets none): roles `password, otp, card_number, captcha, permission, security_setting, file,
  download, save, apply, submit, default, destructive`; states `submit, default, destructive, save, security, secure`.
- Sites are compared by registrable domain (`mail.google.com` is `google.com`): coarse on purpose.

## Open points for Chetan (not fixed here)

- The worker doesn't know `x-oculiz-kind: autopilot_decide`: today it falls to the generic text route (free OpenRouter models
  first). It must get its own route (Gemini then paid zero-retention OpenRouter, never free) before any live use. UIX-E's list.
- A model/Decide failure ends the task with state `failed` and an empty reason: there is no `errors` code for it (UIX-0's).
- UIX-D: if the desktop driver types through `act()` with `set_value`, that tool isn't in the autopilot profile (the profile is
  the 12 names you listed).

## Proof the tests bite (once)

- Against `origin/main` alone, all 8 new test files fail to import (no translator, tiers, scope, loop).
- With my branch but the existing-file changes (profiles, router, router_rules, act, settings, trace) put back to main's: 123 tests fail.

## Waiting

Step 7 (verify wired to F120's own check, stub removed, `test_uix_verify_wired` green, merge main, final full suite, app smoke check, PR) starts when Chetan says F120 is merged. No PR until then.

## Chetan's review answers (applied)

- **Failed Decide call:** loop-level reason `decide_failed` (`loop.DECIDE_FAILED`), in the trace `reason` and `TaskResult.reason`,
  with the line "I couldn't reach the AI just now, so I stopped here." It is not in `errors.py`; UIX-Z may promote it to the
  contract. Test: `test_a_failed_decide_call_ends_the_task_with_decide_failed_in_result_and_trace`.
- **Desktop driver tools:** `escalate.run_step` calls `act()` with only two kinds, `click` and `set_value` (press, click, keyboard
  ways, type, select and the key press all go through those two). `set_value` is now in the autopilot profile. Still no terminal,
  file or shell-like tool. Tests: `test_uix_run_step.py` (a click, a type, a select and a key through run_step in the autopilot
  profile; anything else refused).
- **Skips 136 to 138:** the two new skips were mine: `test_a_command_is_refused_for_a_profile_without_it[click/open_url]`
  skipped because Guide already has those two tools. Removed: the test now uses Query, which has neither. No new skips.
- **Existing profiles unchanged:** `test_uix_existing_profiles_unchanged.py` compares every tool's tier and undo text, `act.KINDS`,
  each profile's tools and tiers, Guide's one-action profile and the shortcuts with values read from origin/main.
  (This repo has no separate "Apps" profile: Guide, Look, Query, Files.)

## act.py diff for the PR body (one line of reason per change)

```diff
```
(full diff: `git diff origin/main -- backend/companion/act.py`)

- Seven `Tool` rows (type, select, key, open_app, scroll, wait_for, back): `act()` and the gate look every tool up in `TOOLS` for its
  tier, so the autopilot profile's commands need rows; click, open_url and set_value are shared and unchanged.
- `AUTOPILOT_KINDS` and the `KINDS` filter: `KINDS` ("the actions act() runs") stays exactly as on main, so the existing
  `test_gate_tools` equality and everything that reads `KINDS` are untouched.
- The `run()` branch: a Driver, not the shell or the overlay, carries these out; if one ever reaches `run()` it is refused and
  traced instead of raising `ValueError`.

## For UIX-Z (requirements before any live use)

- **Worker route for `autopilot_decide` (blocking).** The worker (`worker/src/index.js routePlan`) doesn't know
  `x-oculiz-kind: autopilot_decide`; it falls into the generic text branch, whose first choice is free OpenRouter models. That
  branch must not see a page's text. Add a route first (Gemini then paid, zero-data-retention OpenRouter, never free or Workers
  AI), with a `tests/test_worker_routing.py` case. UIX-A did not touch the worker.
- Set `router.Request.autopilot` from `settings.autopilot_enabled()` in `session.py` (nothing sets it today).
- Connect UIX-C's profile switch: `autopilot.switches.connect_profile(profile_data)`.
- Build the real `Host` (cards, plan card, hand-offs, Guide ring, carry-on) and `DidSink` (`terminal/did.add`); `loop.TurnTraceSink`
  already writes the trace.
- Maybe promote `decide_failed` into `errors.py`.
