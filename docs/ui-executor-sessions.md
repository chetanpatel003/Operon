# UI executor: sessions

How the UI executor ([ui-executor-design.md](ui-executor-design.md)) is built
in parallel without clashes. Each session works on its own branch, in its own
worktree, with its own test port. A session changes only the files it owns.

## The contract

**UIX-0 Contract** (`feat/uix-0-contract`, port 7850). This session owns:

- `backend/companion/autopilot/types.py`, `driver.py`, `fake_driver.py`,
  `errors.py` (and the package's `__init__.py`);
- `tests/ui_driver_contract.py`;
- `docs/ui-executor-design.md`, `docs/ui-executor-sessions.md` and
  `docs/ui-executor-test-pages.md`.

After UIX-0 merges, only UIX-0 changes these. Any other session that needs a
change (a new reason code, a field, a command kind) asks the user, and UIX-0
makes it.

## Sessions

| Session | Branch | Port | Owns |
|---|---|---|---|
| UIX-A Core | `feat/uix-a-core` | 7851 | `backend/companion/autopilot/translator.py`, `tiers.py`, `scope.py`, `loop.py`; the router rules; the Settings row (click-only); the trace additions; `tests/ui_executor/` |
| UIX-B Web | `feat/uix-b-web` | 7852 | `backend/companion/autopilot/web/` (driver, window, driving bar); `tests/ui_pages/`; `tests/test_web_driver.py` |
| UIX-C Data and recipes | `feat/uix-c-data` | 7853 | `backend/companion/autopilot/profile_data.py`, `backend/companion/autopilot/recipes/`, their tests and fixtures |
| UIX-D Desktop | `feat/uix-d-desktop` | Shahbaz's Windows PC | `backend/companion/autopilot/desktop/`; `tests/test_desktop_driver.py`; `docs/ui-executor-windows-checks.md` |
| UIX-E Evals and docs | `feat/uix-e-evals` | 7855 | `tests/ui_executor_eval/`; `docs/ui-executor-manual-checks.md`; the executor sections of `CLAUDE.md` and `docs/companion-architecture.md` |
| UIX-Z Integrate | `feat/uix-z-integrate` | 7856 | Glue only, then the evals, the bake-off and the final PR |

A port is for a session's own test server: fake brain, a temp data folder,
never 7842.

## Merge order

1. UIX-0 first.
2. Then UIX-A.
3. Then UIX-B, C, D and E, in any order. Each merges main into its branch
   first.
4. UIX-Z last.

**UIX-A starts only after F120 is merged into main**, because its loop reuses
F120's verify check. UIX-B, C, D and E do not depend on F120.

Every PR ships with `autopilot_enabled` off, so any order is safe.

**Status, 10 December 2026.** F120 (PR #20) and the watch-thread cleanup
(F221, PR #22) are in main. UIX-D merged main (d310663) into its branch with a
merge commit and added the bar's frontend (step 4b), the one part that waited
for F120. Tests that start a Guide walkthrough call `companion_replay.reset_state()`
on teardown and leave no `oculiz-watch` thread behind.

## Rules for every session

- Build against the contract: `Driver`, `Command`, `Observation`, `Verdict`
  and `errors` codes from UIX-0; never a private copy.
- A new driver passes `tests/ui_driver_contract.py`: subclass
  `DriverContract`.
- Tests use `FakeDriver` or local pages (`tests/ui_pages/`). No test opens a
  real website, the user's browser or a real app window (the home guard).
- Live model calls cost credits: by hand only, and ask first.
