# UIX-B Web: progress

Branch `feat/uix-b-web`, worktree `~/Desktop/Operon-uix-b`, test port 7852. Driver: Playwright + Chromium with a
persistent profile (approved). Venv: `.venv` in the worktree (git-ignored), from `requirements.lock` plus Playwright.
Browsers cache: outside the repo (`PLAYWRIGHT_BROWSERS_PATH`). Headless in tests only.

## Steps

1. [done] Test pages (11 catalogue + helpers incl. download.html, upload.html) and `tests/ui_pages/server.py`.
2. [done] `playwright==1.65.3` (+ `greenlet==3.5.6`) in requirements.txt / lock; no other pin changed (own commit).
3-7. [done, one commit] `backend/companion/autopilot/web/`: `snapshot.py` (in-page control list, refs, secure
   detection, fingerprint paths), `driver.py` (WebDriver), `window.py` (Chromium window, persistent profile under
   `<data dir>/web-profile` only, popups, downloads/uploads/dialogs reported, pause/stop, test-only network block),
   `bar_js.py` (the bar and user listeners, as a Python string so a packaged build needs no data file; the plan said
   bar.js), `install.py` (`browser_status`, `ensure_browser(confirm)`). `tests/test_web_driver.py`: 40 tests (contract
   suite on contract.html + feature tests on every catalogue page).
8. [done] `docs/ui-executor-web-window-checks.md` (for UIX-E).
9. [next] PR into main with the comparison table, results, bundle size.

10. [done, after review] `launch.py`: the ONE function that starts the browser (`launch_browser`), executable fixed by
    code (managed Chromium, or an installed Chrome/Edge only at a `known_browsers()` path); launch record
    (executable, args, ms) available as `driver.launch_record` and through `trace=` for UIX-A's trace step;
    `Window.close()` also ends any process the window started (psutil, only its own children). Tests: no node or
    Chromium process after close (twice), after an exception mid-task, after a browser crash and after a failed
    launch; the launch record; the executable allow-list; nothing else in the package starts a process.

11. [done] `tests/ui_pages/endless.html` ("Load more" adds ten rows forever, for UIX-E's 40-step limit check), a
    50-click test, and a line in the window-checks doc.

12. [partly done] Supervised real-window run (Mac, local pages, managed Chromium): phases 0-3 and 6 done; phases 4-5 and
    7-10 still to run (see the PR body). Found and fixed: the bar kept saying "You're in control" after the pause
    released by itself (test added). Script: not committed (scratch); the checks are in the window-checks doc.

13. [done] Second supervised run, part 1 (driver only; window 1): popup, download refused, upload refused, 50 presses
    on endless.html all as designed, except: a window.open() popup had NO bar (fixed: the bar script is re-run after each
    load and no longer trusts `isConnected`; test added). Cookie restart and the human steps still to run (waiting for Chetan).

## Numbers
- Baseline main after PR #16: 4550 passed, 136 skipped, 0 failed.
- This branch, full suite: 4593 passed, 136 skipped, 0 failed (+43: 40 driver tests, 3 page tests).
- Playwright's cost to the bundle: 161 MB uncompressed in site-packages (the Node driver is 141 MB of it), 47 MiB as
  a tgz; greenlet 1.1 MB. Chromium is NOT bundled: downloaded on first use, 598 MB on disk
  (chromium 1255 + headless shell + ffmpeg; the headless shell is test-only). Packaging (`oculiz-backend.spec`) is
  untouched, to be decided later.

## Decisions / notes
- Playwright is imported lazily, in `Window.open` and `install` only (a test checks no module imports it at the top).
- `find()` additionally requires the name to match (`name_score >= 0.6`): platform/fingerprint.py alone matched
  "Next" to a neighbouring "Cancel" (0.61).
- Pause comes only from trusted events (isTrusted); the driver's own input is ignored for the instant it is sent
  (`Window.driving`), the page's bridge is a random binding name + token, deleted from `window`.
- The network block (`allow_hosts`, tests only) is a context-level route + a resolver rule, so popups and new tabs
  are covered; the product passes None.
- Chromium cache for my runs: `~/Library/Caches/oculiz-playwright` (outside the repo); tests find it by stat only
  (the home guard stops a scan of the real home) or from `PLAYWRIGHT_BROWSERS_PATH`; they skip, saying why, if absent.

## Outside the web lane (for the end report)
See the PR body.
