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
| 3 | Autopilot profile tools | next | F217 |
| 4 | Loop | | |
| 5 | Stop and pause | | |
| 6 | Router and Settings rows (merge main first: F120 edits routes.py) | | |
| 7 | Verify wired to F120 (waits on F120) | | F120 reuse |

## Notes

- Test runner from this worktree: `/Users/chetanpatel/Desktop/Operon/.venv/bin/python -m pytest tests/ui_executor` (no `.venv` here).
- Existing files edited: none yet.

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
