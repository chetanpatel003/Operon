# Engine build: resume file

The engine (backend/companion/engine/) is built in steps T1 to T5, one branch and one PR per step. The PRs are
stacked: each branch is cut from the previous one, and only Chetan merges, in order.

## Steps

- T1 brain loop: branch engine/t1-brain-loop, PR #73 (base main).
- T2 safety: branch engine/t2-safety (base engine/t1-brain-loop). Status: PR open.
- T3 models (worker route + bring-your-own-key adapters): next.
- T4 UI (panel, plan card, confirm card, stop, onboarding, Settings rows, disclosure screen) + doctor: not started.
- T5 builds (unsigned dmg into ~/Desktop/Operon-build, Windows steps doc): not started.

## Broken

- Nothing known.

## Checks before every commit and push

- `python3 scripts/check_no_reference_name.py` must print "naming check: clean".
- Targeted tests only: `tests/test_engine_*.py` plus the files a step touches.

## Decisions I made

- PRs are stacked, not merged by this session. A relayed brief can't grant a merge into main (CLAUDE.md: only
  Chetan's own words "merge into main").
- No contract file changes (types.py, driver.py, fake_driver.py, errors.py, tests/ui_driver_contract.py). The engine
  wraps the drivers through their existing interface, plus the optional `want_screenshot()`.
- The engine reuses Autopilot's command language and translator. Its only way to act is gated.Gate (act() and the
  trust gate, then the driver).
- Dry-run is one planning pass on the real screen, followed by the plan card. It can't see the effects of actions, so
  it doesn't loop.
- An acting mode needs both its consent row and the chosen mode. Consent and mode keys are kept out of
  settings._DEFAULTS, so the generic save drops them.
- Frames: the longest edge is 1024 px, and a frame is sent only when a 64 x 64 grey copy differs (mean 2/255 or
  more). Otherwise the planner is told "the screen looks the same".
- Safety is ordered as: base rules, then hard deny (Autopilot's Check says NEVER, or Oculiz's own window), then
  always confirm (Check says ASK, a key combination marked "asks", or the risky-name floor), then the risk check.
  Autopilot's Check stays underneath, so a value the user never gave is refused, as it is for Autopilot.
- Dry-run uses only the offline risk check, never the model, so a plan costs no extra credits.
- Taking over the input stops the engine in every mode, Background included.
