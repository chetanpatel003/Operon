# UIX-A progress

Branch `feat/uix-a-core`, worktree `~/Desktop/Operon-uix-a`, test port 7851. Baseline on main after PR #16: 4550 passed, 136 skipped, 0 failed.

## Waiting on F120

Only the **verify** step (step 7). Everything else is built against `ExpectedChangeLike`. Verify is a marked stub that raises
until F120 is merged; `tests/ui_executor/test_uix_verify_wired.py` (added with the stub) fails while the stub is in place.

## Steps

| # | Step | State | Findings |
|---|---|---|---|
| 1 | Translator (`autopilot/translator.py`) | done: 85 tests | |
| 2 | Tiers and scope | next | F19, F117, F118 |
| 3 | Autopilot profile tools | | F217 |
| 4 | Loop | | |
| 5 | Stop and pause | | |
| 6 | Router and Settings rows (merge main first: F120 edits routes.py) | | |
| 7 | Verify wired to F120 (waits on F120) | | F120 reuse |

## Notes

- Test runner from this worktree: `/Users/chetanpatel/Desktop/Operon/.venv/bin/python -m pytest tests/ui_executor` (no `.venv` here).
- Existing files edited: none yet.
