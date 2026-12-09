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
