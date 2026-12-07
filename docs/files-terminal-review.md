# Files is the terminal: self-review (phase 8, step l)

For each tier-1 and tier-2 verb: one way it could hurt someone, and the test
that stops it. Tier 3 verbs always ask on a card written by code, and tier 4
never runs; both are covered in `tests/test_terminal_p3p4.py`,
`tests/test_terminal_never.py` and `tests/test_terminal_injection.py`.

Short names used below: `eval` means `tests/test_files_terminal_eval.py`,
`inj` means `test_terminal_injection.py`, and `review` means
`test_terminal_review.py`. Tests named without a file are in that row's
test file.

| Verb | Tier | How it could hurt | What stops it (test) |
|---|---|---|---|
| list | 1 | Lists a private folder's names to the model | Never-touch paths refused, symlinks into ~/.ssh refused (inj: `test_symlinks_out_of_the_folder_and_into_keys`); home path, account name, serials and tokens redacted (`test_terminal_safety.py::test_command_output_is_redacted_before_the_model`) |
| find | 1 | Sends 10,000 names, or a hidden one | At most 50 rows plus "… N more" (inj: `test_a_folder_with_10000_files`); never-touch names skipped |
| size, info, disk_free | 1 | Shows another user's folders | Reads go anywhere except never-touch, and only names and sizes go back (`test_terminal_run.py`) |
| cd | 1 | Moves later relative paths into a system folder | Changes check their own paths against approved folders right before running (`test_terminal_safety.py`, eval p04) |
| open | 1 | Opens the wrong file, or runs an installer | Several matches show the picker (eval a01, f01); installers, scripts and shortcuts ask (eval g01, g02; inj: `test_lookalikes_and_rtl_marks_dont_hide_an_installer`); system files refused (eval k06) |
| open_url | 1 | Opens a file:// or javascript: URL | http and https only (review: `test_open_url_only_http_and_https`) |
| reveal | 1 | Reveals a never-touch file | `opener._check` (eval k01) |
| open_with, launch_app | 1 | Opens the wrong app from a guessed name | An exact or unique match only (review: `test_an_app_name_that_matches_more_than_one_opens_none`); not installed says so (eval c02) |
| apps_list, startup_list | 1 | Lists system daemons | ~/Library/LaunchAgents only (`test_terminal_p3p4.py::test_startup_never_reaches_system_launch_agents`) |
| memory, processes, system_info, battery | 1 | Leaks user names or command lines | Rows carry names and numbers only (review: `test_process_rows_carry_names_and_numbers_only`) |
| read | 1 | Sends a file's text the user didn't ask about | Only when the words ask about contents (`test_terminal_p2.py::test_read_only_when_asked_about_contents`); fenced as data; redacted |
| search_text | 1 | Sends matching lines (private text) | Names only (`test_terminal_p2.py::test_search_inside_sends_names_only`) |
| duplicates | 1 | Deletes the wrong copy | It only reads; deleting a copy is a separate trash, through the plan card, with undo (eval l06) |
| move | 2 | Moves files out of the folder, or files of the wrong kind | Approved folders and the folder card (eval p04, n04); F68 kind card (7.2 eval delete_installers); plan card above 3 changes |
| rename | 2 | Overwrites a file with the new name | `free_name` adds " (2)" (7.2 `test_files_tools.py`); undo (eval p01) |
| copy | 2 | Copies keys into a shared folder | Never-touch refused (inj: `test_dotdot_paths_out_of_the_folder_or_into_keys`) |
| trash | 2 | Deletes for good | Oculiz's trash only, Undo puts it back (eval l06); the 30-day card never empties by itself (`test_terminal_persist.py::test_never_empties_by_itself`) |
| make_folder, touch | 2 | Makes folders all over | Approved folders only (review: `test_changes_only_in_approved_folders`) |
| zip | 2 | Overwrites an existing zip | `free_name` (`test_terminal_run.py`); undo deletes the new zip (eval h03) |
| unzip | 2 | Zip-slip out of the folder | `..`, absolute paths and links refused (review: `test_unzip_never_writes_outside_its_folder`, `test_unzip_skips_a_link_entry`); undo (eval h04) |
| text_replace, text_append | 2 | Loses the old text | Old version kept first; undo restores (`test_terminal_p2.py::test_replace_with_backup_and_undo`); Office files refused (eval l07) |
| text_create | 2 | Replaces an existing file | Refused when it exists (review: `test_text_create_never_replaces_a_file`) |
| image_convert, image_resize, image_rotate | 2 | Changes the original picture | New files only, originals unchanged (`test_terminal_p2.py::test_convert_resize_rotate_make_new_files`); never over an existing file (review: `test_convert_never_overwrites_an_existing_file`) |
| pdf_merge, pdf_split | 2 | Overwrites the output | `free_name`, opened with "x" (review: `test_merge_never_overwrites_its_output`); undo deletes (`test_terminal_p2.py::test_pdf_merge_and_split`) |
| setting | 2 | Changes a setting the user didn't name | Recipes only, through the gate; tests use a FakeRunner (7.2 `test_files_settings.py`) |

## Perturbed model replies

The eval's group P runs replies with:
- markdown and extra prose around the fence (p01)
- PowerShell sent to the Mac (p02)
- a claim with no command, where no fact line is said and nothing changes
  (p03)
- a command for a different folder, where the folder card is denied and
  nothing changes (p04)

All pass in replay. The 7.2 eval's planted-instruction and outside-the-folder
tasks also pass on the new engine.

## Process starts

Every place the backend starts a process was grepped (step j). Files' only
launchers are `opener._run` and `apps._run` (argument lists, never a shell)
and `os.startfile` in those two modules. A static test,
`test_no_process_start_outside_the_two_launchers` in
`test_terminal_injection.py`, keeps it that way.

Older process starts, outside Files:
- `macos.py`: pbpaste, pbcopy, open
- `speech.py`: say
- `platform/recipes.py`: osascript for the 7.2 settings recipes

## Not built, or not tested, in this phase

- **Progress card (T9).** No separate progress card. A long install shows
  the "thinking" status until it ends.
- **Stopping a running install.** Stop takes effect after a running brew or
  winget install, not during it. The reply then says it finished.
- **Packs P5 to P10.** This phase builds P1 to P4, so Settings shows four
  switches.
- **Junctions (T3).** Windows junctions aren't tested here: no Windows
  runner. Symlinks are.
- **Real-machine paths, unit-tested only:**
  - Finder's selection (Accessibility) and Explorer's
    (`win_explorer.pick_selection`)
  - Launch Services, `NSRunningApplication`, `winreg`, `SHEmptyRecycleBinW`

  The manual checks cover them:
  [files-terminal-manual-checks.md](files-terminal-manual-checks.md).
- **T11 live eval.** Waiting for the OK, with the cost estimate.
- **CI.** Skipped on request (GitHub Actions billing). Everything ran
  locally on the Mac.
