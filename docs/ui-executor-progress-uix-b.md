# UIX-B Web: progress

Branch `feat/uix-b-web`, worktree `~/Desktop/Operon-uix-b`, test port 7852. Driver: Playwright + Chromium with a
persistent profile (approved). Venv: `.venv` in the worktree (git-ignored), from `requirements.lock` plus Playwright.
Browsers cache: outside the repo (`PLAYWRIGHT_BROWSERS_PATH`). Headless in tests only.

## Steps

1. [done] Test pages (11 + 3 helper pages) and `tests/ui_pages/server.py`; `tests/ui_pages/test_pages.py` (3 tests).
2. [next] `playwright` in requirements.txt, lock regenerated (only playwright and its own deps may be added).
3. Snapshot and fingerprint. 4. Driver core and contract. 5. Window, bar, pause, stop. 6. Popups, downloads,
   uploads, wait_for. 7. Profile persistence. 8. Window-checks doc. 9. Full suite and PR.

## Baseline
main after PR #16: 4550 passed, 136 skipped, 0 failed.
