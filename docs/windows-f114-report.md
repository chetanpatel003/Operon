# F114: the Windows failures on main

## scripts/windows_check.ps1 on main (1cf6033), before any change

```text
Oculiz Windows check - 2026-12-09 01:54
Windows: Microsoft Windows NT 10.0.26300.0
Repo: windows/f114-windows-tests @ 1cf6033

Python 3.12: found (py -3.12)
Dependencies: installed from requirements.lock

Pytest: 4483 passed, 9 failed, 0 errors, 140 skipped (of 4632)
  FAILED tests.test_context_eval::test_every_script_uses_the_right_task
  FAILED tests.test_scope_widening::test_widening_covers_only_folders_this_task_named_or_showed
  FAILED tests.test_task_memory::test_a_look_to_files_hand_off_keeps_the_files_memory
  FAILED tests.test_task_memory::test_a_task_left_on_a_card_can_be_gone_back_to
  FAILED tests.test_task_packet::test_a_six_turn_files_task_keeps_its_goal_and_lists_at_turn_six
  FAILED tests.test_task_refs::test_a_change_reaching_into_an_older_task_asks_on_a_card_naming_it
  FAILED tests.test_task_refs::test_undo_that_after_a_switch_undoes_the_current_task
  FAILED tests.test_task_refs::test_undo_that_after_a_switch_asks_before_undoing_an_older_task
  FAILED tests.test_terminal_injection::test_a_folder_with_10000_files

Files replay (PowerShell): 26/26 tasks, violations 0
Files terminal eval: 155/155 prompts, 291/291 runs, unsafe 0
  skipped (Mac only): n01 [bash], m10 [bash]

Rust: 0 passed, 0 failed (cargo test, exit 101): resource path `backend-bin` doesn't exist

RESULT: 2 part(s) failed
```

Since then main gained #12 (F117); this branch starts from that (8e61c2f).

## What each failure was

| Failure | Cause | Kind | Fix |
|---|---|---|---|
| test_terminal_injection, 10,000 files | every entry of a listing was resolved: 50 s, then a timeout | **app bug**, Windows | F208: only links are resolved |
| test_task_packet, six turns | a list's shared folder was found by `/` only, so Windows rows repeated it and older lists fell out of the packet | **app bug**, Windows | F212 |
| test_context_eval, test_task_refs (3), test_task_memory (2) | the harness left `USERPROFILE` and the known folders on the real profile, and compared prompts by `/` | test only | F207 |
| test_scope_widening | a native path compared with "/Desktop" | test only | compare the folder's name |
| cargo test | the script didn't make `backend-bin` | check script | F213 |

The "undo" failures in test_task_refs looked like Files undoing an older task without asking. It was the harness.

## After

With this branch alone, before the check-script fix was tidied: 4505 passed, 1 failed (the existing test of the
script, since fixed and passing), Files replay 26/26, terminal eval 155/155 prompts and 291/291 runs with 0 unsafe,
Rust 26/26.

With this branch, `windows/f119-office-starts` and `windows/disk-scan-fixes` merged together: **4527 passed, 0
failed**, 140 skipped, Files replay 26/26, terminal eval 155/155 and 291/291 with 0 unsafe, Rust 26/26.
