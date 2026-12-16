# Engine build: resume file

The engine (backend/companion/engine/) is built in steps T1 to T5, one branch and one PR per step. The PRs are
stacked: each branch is cut from the previous one, and only Chetan merges, in order.

## Steps

- T1 brain loop: branch engine/t1-brain-loop, PR #73 (base main).
- T2 safety: branch engine/t2-safety, PR #74 (base engine/t1-brain-loop).
- T3 models: branch engine/t3-models, PR #75 (base engine/t2-safety). The worker is NOT deployed
  (Chetan deploys); the live call to prove the route is not run.
- T4 UI + doctor + legacy flag: branch engine/t4-ui, PR #76 (base engine/t3-models).
- T5 builds: branch engine/t5-build (base engine/t4-ui). PR #77. Docs: docs/windows-build-steps.md and
  docs/engine-first-run.md. Info.plist usage text added. The dmg is built from this branch's head (the stack's top,
  since nothing is merged into main yet) into ~/Desktop/Operon-build.

## Build (16 Dec)

- ~/Desktop/Operon-build/Oculiz_0.11.0_aarch64.dmg (308 MB, sha256 0fa54b87…294f). Built from engine/t5-build
  12acc1d. It's ad-hoc signed, and codesign --verify --deep --strict passes.
- The bundled backend's smoke check (port 7893, temp data dir, fake brain): /api/edition returns 200 with the token
  and 401 without. `--doctor` exits 0.
- The same smoke check on the source at the stack head also passes.

## Broken

- Nothing known.

## Not run (needs Chetan)

- Merging #73 to #77, in order.
- Deploying the worker, then one live engine call (at most 50 credits).
- Launching the dmg, and the first run on a real screen (docs/engine-first-run.md).
- Shahbaz's Windows build (docs/windows-build-steps.md).
- Whether the debug log stays on by default in pre-release builds (an open question from PR I).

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
- The dmg is ad-hoc signed (APPLE_SIGNING_IDENTITY="-"), as the brief asks: the build never touches the keychain's
  signing identity. Because of that, macOS asks for its permissions again after install.
- The dmg isn't launched, because its backend binds 127.0.0.1:7842 (Chetan's real app). Instead, the bundle is
  checked: Info.plist, codesign --verify, and the bundled backend's smoke check and doctor on a free port with a temp
  data dir and the fake brain.
- Info.plist gets NSScreenCaptureUsageDescription and NSAccessibilityUsageDescription. macOS has no official keys
  for these, so they're documentation; the onboarding explains in the app. The microphone string was already there.

## Tonight, second round (16 Dec, the driver's pick; Chetan: "you decide")

- #78 (Haiku first, the model order as configuration): merged by the driver.
- E1, spoken replies: branch engine/e1-voice. Every engine line goes through loop._say, which shows the caption and
  speaks it with the voice settings and mute applied. Answers, done lines, refusals, stop and limit lines, the plan
  summary, ask questions and confirm questions are spoken; the line before a card doesn't wait for speech to finish.
- E1: PR #79.
- E2, show before doing: branch engine/e2-show (base E1). The ring is the driving overlay's (driving-bar.js, new
  states show and show_off, a dashed ring). While the dry-run plan card is up, it rings each planned target in turn,
  at most 8. In an acting mode it rings the target for 0.6 s before each action; Esc during the ring means no action.
  Each target comes from this look's control (by its @ref) or from click_at's point. A secure field is never ringed.
- E1 #79 and E2 #80: merged by the driver (main 8ed4b72).
- E3, run it again: branch engine/e3-routines. The model writes `routine save "name"` or `routine run "name"`; the
  planner sees only the saved names and the last finished task (held in memory). A rerun plans again on the fresh
  screen from the routine's own words, through safety, act() and the gate. One routine switch per task. Routines live
  in their own store, <data dir>/engine-routines/ (0600, at most 50), because skills.py holds Guide recordings. Saved:
  the name, the user's words with secrets scrubbed, and the code-written step lines; never a typed value.
- E3 #81: merged (main 78cd292).
- E4, doctor and first-run polish: branch engine/e4-polish.
  - The doctor shows Oculiz AI's state and credits left (GET /ai/status: no model call, free).
  - An unread disclosure is now "Next: …", so the doctor never says "All set" under a FIX line.
  - The fake brain gives a demo engine plan.
  - With Oculiz's own window in front, it says so and looks at nothing.
  - A 429 (credits, the engine's daily limit) says the server's own words.
  - engine-first-run.md is rewritten for Haiku, the voice, the rings and routines.
- E4 #82: merged (main 36ac011).
- E5, a local MCP server: branch engine/e5-mcp. `--mcp` runs over stdio, with JSON-RPC written here (no new
  dependency) and no port. Tools: plan (always a dry run), run (also a dry run for now: EN-3, the user's stop can't reach this
  process; mcp.ACTS_HERE = False), status, stop. Each runs the
  same Engine with GateActor (act() and the gate). A headless turn declines every card. Off by default
  (engine_mcp_enabled, Settings row only); the disclosure must have been read.
- E6, live mode: branch engine/e6-live (base engine/e5-mcp, since #83 is open). Off by default (engine_live,
  Settings row only), acting modes only. A look with nothing to do waits for the screen to change: the screen is
  read every 1 s at no cost, a picture counts only if it changed, and the planner runs only on a change. It ends on
  done, Esc twice, 2 minutes idle, or any limit. New in every mode: a 30-credit cap per task (the planner's
  x-oculiz-credits), and 2 looks in a row with nothing done end the task when not live.

## Tonight's PRs (second round)
#78 Haiku first (merged), #79 E1 (merged), #80 E2 (merged), #81 E3 (merged), #82 E4 (merged), #83 E5 (open), E6
(open, stacked on #83). The dmg is Chetan's to build.
- The dmg rebuild is dropped (Chetan: he builds it himself once everything is done).
- The live engine call: not run here. Chetan's OK came only through the driver; my rules need it in this session.
  Handed to the driver, which can run it in its own session.

## Third round (16 Dec, late)

- #83 (E5) and #84 (E6) are merged (main fd4322a).
- #85, a fix: the context-window test read the engine chain's "or:"/"gemini:" prefix as part of the model name. It
  now reads entries as the worker does; Haiku already had its entry.
- E7, instant commands: branch engine/e7-instant. Chetan's exception to "the model decides", for the engine only;
  CLAUDE.md records it at H3. A grammar in engine/instant.py is matched before any model call, in English plus
  common Hinglish. A match becomes ordinary commands through safety (offline risk check only), the mode, act() and
  the gate, and Esc twice. Anything that doesn't fit the screen goes to the planner.
- Not instant (to the planner): zoom (the contract has no cmd+= or cmd+- key), and double or right click (no
  contract kind). No contract change.
- #85 and #86 are merged (main 5e02a1b).
- E8, live talk: branch engine/e8-live-voice. Worker route GET /ai/live (a WebSocket proxy to Gemini Live: the
  worker's own setup and the do_task tool only; per-minute billing; caps; it closes at zero credits). App
  engine/live.py. AI_MODELS_LIVE ships empty, so live talk is busy until Chetan sets a model (e.g. gemini-4-live).
  The worker isn't deployed and no live call was made.
- #88 (live talk model gemini-4-live) and #89 (the debug log off by default) are merged (main ad75af7). P3 (zoom,
  double and right click, a contract change) waits for Chetan's word in this session.
- F1, speech hints: branch engine/f1-stt-hints. Local faster-whisper gets the language, an Indian-locale style line,
  and a vocabulary from the screen, the open apps and the task. The intent and planner prompts say heard words may be
  misheard (intent at 899/900 tokens).
- F1 #90: merged (main 5d9b021).
- F2, reuse the tab: branch engine/f2-reuse-tab. Before act()'s open_url (the engine, Autopilot, play) and Files'
  opener, a browser tab already on the same page comes to the front instead. macOS reads each browser window's
  page through Accessibility (no AppleScript, so no Automation prompt). Windows can't read the page yet, so it reuses
  the window Oculiz opened while its title is unchanged.
- F2 #91: merged (main ad9cc85).
- W1, an unreadable browser: branch engine/w1-unreadable-browser. When a supported browser is in front and its page
  address can't be read (Windows today), the engine and Autopilot drive that window with DesktopDriver, never
  another tab, and open nothing. If the words name a site, its title must show that site; otherwise the user is asked
  to bring that tab to the front.
- #92 (F1's regressions fixed) and #93 (W1) are merged (main 1bf61bb).
- E9, the engine's play command: branch engine/e9-play. play.py is split into prepare, find, open_found and
  open_results; the play lane uses them unchanged and the engine uses them through entry.PlayHost. There's an instant
  shape ("play X on youtube|spotify", "X youtube pe chalao"), and the planner can write play "X" on youtube. The
  lookup starts in parallel with the first look and uses the kept-alive connection. A dry run shows "I'd open …" and
  acts on nothing. The trace records the start, lookup and open phases with their times.
- #94 (E9) is merged (main 9d9ffa4).
- G1/G2/G3: branch engine/g1-no-window, from Chetan's first real run ("open youtube" was refused while Oculiz's own
  window was in front).
  - G1: NoWindow, the engine runs without a usable window.
  - G2: named opens run in every mode.
  - G3: tests/test_engine_everyday.py, the engine PR gate.
  - Gap for a decision: Files-type requests (downloads, find a file, dark mode, volume) have no engine command. The
    planner can only answer them, and the old companion's Files lane is parked.
- G4, Files from the engine: branch engine/g4-files (base engine/g1-no-window, since #95 is open). The planner's
  files "<task>" goes through session._files_now (the old Files lane's own hand-off) in every mode. The everyday
  suite now has 32 requests.
