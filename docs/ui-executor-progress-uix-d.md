# UIX-D Desktop: progress

Session UIX-D ([ui-executor-sessions.md](ui-executor-sessions.md)). Branch `feat/uix-d-desktop`, worktree
`D:\oculiz-uix-d`, cut from origin/main 9f6a7d3 (UIX-0 merged, PR #16). Machine: Shahbaz's Windows PC (Windows 11).
Windows findings from F215. The UI executor ships off.

## Decisions (Chetan, 9 December 2026)

- Frontend files approved: `frontend/driving-bar.js` (new), ONE `case "driving"` line in `frontend/companion.js`,
  a script tag in `companion.html`, a few rules in `companion.css`. Step 4 only after merging the latest origin/main
  (no rebase); the PR names these files.
- Until the `win-*` fixtures exist, the five Mac recordings stand in through `WinPlatform` (RecordedWinSource,
  1x and 1.5x). Recording the six `win-*` fixtures in step 6 is approved: Shahbaz sets 150% himself; only an empty
  Notepad, Settings, a harmless dialog and Explorer on an empty test folder; scrubbed of the Windows user name, real
  paths, email addresses and file names; a test fails if a fixture holds the real user name or a profile path.
- Pause from the cursor: the driver's own clicks and cursor moves never pause (tested). Polling every 0.25 s,
  6 logical points of jitter allowed (`desktop/signals.py`).
- Check 75 (brightness, F200): the original brightness is read first and restored at the end, even on failure;
  skipped with a note if the PC has no brightness control. Every live check: ask Chetan first.
- Checks 72 and 73 need the shell connected to the test backend on a free port (never 7842); Shahbaz gets the exact
  steps before step 6.
- No other full suite or windows_check while the F120 session's suite runs.
- The sign-in rule stays as it is. The contract's secure field ("Password") with its name makes
  `sensitive.classify` hand every click on that screen to the user, so the contract suite runs on a copy whose
  secure field is named "Nickname" (still secure; the classifier doesn't match it:
  `test_the_secure_name_does_not_trip_the_classifier`), except the secure-field test, which needs the name
  "Password" and never clicks. `test_the_sign_in_rule_fires_on_the_contract_screen` proves the hand-off on the
  unmodified screen. PR note: "The generic contract's click-Next test collides with the desktop lane's sign-in rule
  on the Password screen. A follow-up could let the contract accept a hand-to-user outcome."

- Chetan, 10 December 2026: commit steps 1-5 now, one commit each, pushed after each; step 0's commit comes later
  with the baseline numbers. Baseline: not while the F120 session's suite runs and not when memory is short; use the
  F120 session's clean Windows run on main if it has one with numbers, else run it once when both are fine. The
  first run (9 December, 20:43) was stopped by Claude Code for low memory during the suite: no numbers.
- Step 4 now is the Python part (bar.py, handoff.py). The frontend (driving-bar.js, its CSS, the script tag and the
  one `case "driving"` line in companion.js, with their two tests) only after F120 is merged: merge origin/main
  (no rebase), then add it. If F120 isn't merged by then: stop and tell Chetan.
- No Playwright install (the combined Windows check installs from the lock).
- F218: keep the key refusal. F219: accepted; the in-process live-check runner, control files only in its temp run
  folder (never product code), cursor polling for the mouse pause; manual check 76 on the real app after
  integration.

## Findings

| ID | What | Effect | Status |
|---|---|---|---|
| F119 (finding 1) | The desktop lane's program starts must go through `platform/proc.py` | open_app could bypass the COM guard | step 5 |
| F215 | The Rust shell sends only Space, Return and Tab | the desktop lane can't press Escape, arrows, Backspace, Page keys | recorded, not fixed |
| F216 | No scroll, select or expand in the platform layer (`perform`: press, set_value, focus) | scroll and select on a non-combobox say not_supported | recorded, not fixed |
| F217 | The `autopilot` profile has no tools (reserved, not in PROFILES) | the driver can't act in that profile's name until UIX-A adds its tools; tests use `guide` | recorded, not fixed |
| F218 | act() has no key action | the driver refuses `key` (not_supported) rather than send a key around the gate; UIX-A's act.py rows for the driver kinds probably cover it, UIX-Z confirms after both merge | recorded, not fixed |
| F219 | The app's webviews and capabilities are fixed to 127.0.0.1:7842 and the shell's pipe takes only the app's token | a backend on another port can't draw the bar or hear the shell's Esc, keys and clicks; live checks run in-process (mouse pause only, stop/carry on by control files); for UIX-Z and the app | accepted |

## Steps

| Step | What | State |
|---|---|---|
| 0 | Baseline (full suite, windows_check) | first run stopped (low memory); waiting (see Decisions) |
| 1 | Controls, observe, find (desktop/controls.py, look.py); every recording observes cleanly, secure fields flagged, find after a move | committed |
| 2 | act through escalate.run_step (press/set_value, the shell click, the keyboard; act() and the gate); DPI and Retina; a dialog mid-task | next |
| 3 | Pause and stop (desktop/signals.py: 0.25 s cursor polling, 6 pt jitter, own clicks never pause); the contract on both platforms; the sign-in rule | written, not committed |
| 4 | The bar's Python part (desktop/bar.py) and the hand-off to Guide (desktop/handoff.py) | written, not committed |
| 4b | The bar's frontend (driving-bar.js, CSS, script tag, one companion.js line) | after F120 merges |
| 5 | open_app through terminal launch -> proc (F119), guard test | written, not committed |
| 6 | docs/ui-executor-windows-checks.md (70-76), live-check runner, win-* fixtures, live run (ask first) | written, not committed |
| 7 | windows_check against the baseline, PR into main | |

## Baseline (origin/main 9f6a7d3)

Pending: the first run was stopped for low memory before the suite finished.

## Browser check for UIX-B (asked 9 December 2026)

UIX-B's `web/launch.py` (origin/feat/uix-b-web 80c6d6b), run on this PC: `known_browsers()` lists six fixed
paths; Edge exists at `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` (the only one present), and
`installed_browser()` returns it; `check_executable()` accepts it. No Chrome. Headless launch not run: Playwright
isn't installed in any venv here (installing it is a download).
