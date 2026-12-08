# Windows check of the task-context work

Branch `windows/task-context-check`: `companion/task-context` plus `windows/p8-fixes`, run on Windows 11
(build 26300), Python 3.12, 9 December 2026. Five test files conflicted in the merge; both sides were kept.

## 1. scripts/windows_check.ps1 (at 1dd532a)

| Step | Result |
|---|---|
| Test suite | 4278 passed, 11 failed, 139 skipped |
| Files replay | 26/26, 0 violations |
| Terminal eval, offline | 155/155 prompts, 291/291 runs, 0 unsafe (m10, n01 are Mac-only and skipped) |
| cargo test | did not build: `resource path 'backend-bin' doesn't exist` |

The 11 failures:

| Tests | Why | Kind |
|---|---|---|
| test_p9_approval (2), test_run_tmp (4) | creating a symlink needs a right this account doesn't have (WinError 1314) | Windows only, test setup |
| test_terminal_step10, step12 (1), t11 (2) | the test expects `~/Desktop/...`; the prompt shows backslashes | Windows only, test expectation |
| test_terminal_step12 `[m10-bash]` | a Mac-only prompt | Windows only, test not skipped |

cargo test fails because the script creates `voice_models` but not `src-tauri/backend-bin`.

These are listed for the F114 work on main.

## 2. Disk scan, in tests with a temp profile

Tests: `tests/test_windows_disk_scan.py`. Every row is Windows only, and fixed with a test on this branch.

| ID | Asked | Before | Now |
|---|---|---|---|
| F201 | A junction loop is not followed or double-counted | this branch lacked the junction fix; the loop was walked until the time limit, legacy junctions counted twice, `du -sh ~/*` included them | not followed, counted once |
| F202 | A denied junction is "Couldn't read 1 folder" | not counted as unreadable | counted |
| F203 | A cloud-only file is 0 on disk and never opened | counted at its full size and stat'ed | 0, not opened |
| F204 | The right size-on-disk call | a failed call was counted as 4 GB | error checked |
| F205 | A path over 260 characters doesn't crash | silently skipped where long paths are off | walked, with the `\?\` form |
| F206 | (found) the home guard didn't see `\?\` paths | a test could have read the real profile that way | seen |

**Size on disk** uses `GetCompressedFileSizeW`, rounded up to the volume's cluster size from `GetDiskFreeSpaceW`.

This PC has long paths switched on, so the "long paths off" case is simulated.

**Listed for you** (from reading the code, not fixed):
- F210: a real Windows profile has several legacy junctions that refuse listing ("My Music", "Application Data"
  and others), so a scan of the home folder will say "Couldn't read N folders" every time.
- F211: finding duplicates and searching inside files read cloud-only files, which downloads them.

## 3. "give me the disk analysis" on a real profile

Typed into the app (build of main, 8e61c2f). **The PC was also running the test suite**, so treat the app run
as a loaded-machine result:

- Lines one by one: no, none appeared.
- Finished or stopped inside 60 s: the scan stopped at its 20 s command limit with nothing to show; the whole turn,
  speech included, took 50 s.
- AppData: not shown in the log. The timing below confirms it is skipped.

**F214: the disk analysis is far too slow on Windows (listed for you).** The same scan, run directly on an idle PC:

| Code | 20 s limit | 120 s |
|---|---|---|
| main (8e61c2f) | 1 of 25 folders, cut short | 8 of 25 |
| with pull requests #13, #14, #15 | 1 of 25 folders, cut short | 8 of 25, about 20% sooner |

Documents, Downloads and Desktop are never reached. Profiling one folder (`.cache`, 22,525 files, 43 s): `GetCompressedFileSizeW` per file 14 s, `lstat` per file
10 s, resolving paths for the never-touch check 3.6 s, and most of the rest matching its patterns.
Ideas: take the size from the directory entry and call `GetCompressedFileSizeW` only for compressed or sparse
files; `lstat` only large files for hard links; resolve only links in the never-touch check.

With the junction fixes, this profile also reports **10** folders that couldn't be read (F210).

## 4. Context eval

32/32 after fixing the harness (F207): it now points `USERPROFILE` and the known folders at the temp home and
compares prompts with forward slashes. The three "undo" failures it showed first were the harness, not the app.

Also fixed here: F208, listing a folder of 10,000 files took 50 seconds and timed out (every entry was resolved);
F209, two tests assumed an `E:` drive and symlink rights this PC doesn't have.

## Not on main

`companion/task-context` is on main now, but the fixes for F201-F209 are not. They will come as pull requests
from main.
