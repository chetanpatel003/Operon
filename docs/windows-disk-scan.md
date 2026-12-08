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
