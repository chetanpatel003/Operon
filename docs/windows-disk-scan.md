# Windows: the disk scan

Found by the Windows check of the task-context work (`docs/windows-task-context-report.md` on
`windows/task-context-check`). Tests: `tests/test_windows_disk_scan.py`, in a temp profile.

| ID | Before | Now |
|---|---|---|
| F201 | a junction loop was walked until the time limit; legacy junctions counted twice; `du -sh ~/*` included them | not followed, counted once |
| F202 | a junction that refuses listing wasn't counted as unreadable | "Couldn't read 1 folder" |
| F203 | a cloud-only file was counted at full size and stat'ed | 0 on disk, never opened |
| F204 | a failed size-on-disk call was counted as 4 GB | the error is checked |
| F205 | paths over 260 characters were silently skipped where long paths are off | walked with the `\?\` form |
| F206 | the tests' home guard didn't see `\?\` paths | seen |

Size on disk is `GetCompressedFileSizeW`, rounded up to the cluster size from `GetDiskFreeSpaceW`.

Not fixed, for you to decide:
- F210: a real profile has several legacy junctions that refuse listing, so scanning the home folder will say
  "Couldn't read N folders" every time.
- F211: finding duplicates and searching inside files read cloud-only files, which downloads them.
- F214: the disk analysis is far too slow on a real Windows profile; this branch doesn't solve it. Run directly on
  an idle PC (AppData skipped, 10 folders couldn't be read with this branch):

| Code | 20 s limit | 120 s |
|---|---|---|
| main (8e61c2f) | 1 of 25 folders, cut short | 8 of 25 |
| with pull requests #13, #14, #15 | 1 of 25 folders, cut short | 8 of 25, about 20% sooner |

Profiling one folder (`.cache`, 22,525 files, 43 s): `GetCompressedFileSizeW` per file 14 s, `lstat` per file
10 s, resolving paths for the never-touch check 3.6 s, and most of the rest matching its patterns.
Ideas: take the size from the directory entry and call `GetCompressedFileSizeW` only for compressed or sparse
files; `lstat` only large files for hard links; resolve only links in the never-touch check.
