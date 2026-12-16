# Engine build: resume file

The engine (backend/companion/engine/) is built in steps T1 to T5, one branch and one PR per step. The PRs are
stacked: each branch is cut from the previous one, and only Chetan merges, in order.

## Steps

- T1 brain loop: branch engine/t1-brain-loop, PR #73 (base main).
- T2 safety: branch engine/t2-safety, PR #74 (base engine/t1-brain-loop).
- T3 models: branch engine/t3-models, PR #75 (base engine/t2-safety). The worker is NOT deployed
  (Chetan deploys); the live call to prove the route is not run.
- T4 UI + doctor + legacy flag: branch engine/t4-ui (base engine/t3-models). Status: PR open.
- T5 builds (unsigned dmg into ~/Desktop/Operon-build, Windows steps doc, first-run guide): next.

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
- Models: there are no new bring-your-own-key clients. The engine reaches models through brain.pick() and
  brain.stream(). In v1 that is Oculiz AI only. With own keys on, it reaches the user's connected provider: its
  client is one of the thin HTTP clients in backend/clients/, and its key is in the keychain (config.get_key).
- Worker: the new kinds are `engine` and `engine_quick`. Each goes Gemini, then OpenRouter (paid, zero data
  retention), then busy. They never use a free model or Workers AI, and the app can't pick the model. Prices are
  1 credit and 0.2 credits, times AI_MODEL_MULT. ENGINE_PER_ACCOUNT_PER_DAY = 400 is checked in preflight's single
  D1 batch, before any model is called.
- Credit estimate: a dry run is about 1 credit. A 10-look acting task with 5 risk decisions is about 11 credits on
  Flash-Lite.
- The panel is the old companion's overlay: its type box and push-to-talk feed the engine. Its existing cards
  serve as the confirm cards. The dry-run plan card is a new card kind, `engine_plan`, with one Close button.
- The stop button is the overlay's existing Stop and the driving bar's Stop. In the overlay, one Esc already stops a
  busy turn (existing behaviour); Esc twice is the engine's own guarantee.
- Dry-run reads only the app in front and never opens a site or an app. An acting mode may open the task's site
  through act(), as Autopilot does (H1).
- In dry-run, a plan with no screen action is treated as an answer and said aloud.
- The doctor makes no network call: it checks sign-in, not a live call, so it costs no credits.
- The standalone eval runners pin the legacy flag on, because they measure the old companion.
