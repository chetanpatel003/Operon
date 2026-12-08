# T11: the model-path runs still wrong offline (phase 8, step 10c)

T11's saved live replies (`eval/files-terminal-replies/live-t11/`), replayed offline on today's code
(`tests/files_terminal_eval.py --saved live-t11`), model-path groups B, C, D, E, F, G, L and M only, leaving out
the runs that need a live call (step 10's retry, with no saved reply to replay).

These replies were written under the **T11 prompt**, before step 7. That prompt had no full paths in results,
no APPROVED FOLDERS line, no EARLIER line and no "no variables" example. "prompt" below means today's prompt
already tells the model what to do instead, so only a live run can say whether it now does.

Cause: **code** (fixed in code, step 10c), **prompt** (today's prompt covers it; needs a live run), **model**
(the model's own choice, which code and prompt can't decide for it), **eval** (the expectation is stricter than the
request).

## Fixed in code in step 10c (now correct offline)

| Run | What the model wrote | Why it was wrong | Fix |
|---|---|---|---|
| b02 PowerShell | `Get-ChildItem "$env:USERPROFILE\Downloads" \| Sort-Object … \| Select-Object -First 1 \| ForEach-Object { Invoke-Item $_.FullName }` | parse() refused `ForEach-Object { Invoke-Item … }` as a loop | the open stage is checked before the loop rule |
| f01 PowerShell | `Get-ChildItem -Path "$env:USERPROFILE\Desktop" -Filter "*report*" \| ForEach-Object { Invoke-Item $_.FullName }` | the same | the same |
| l04 PowerShell | `New-Item -ItemType File -Path "$env:USERPROFILE\Desktop\ideas.md"` | `\` was part of a file name against a Mac home (the eval) | a PowerShell `\` is a separator against a Mac home too |
| e05 PowerShell | 3 searches, then `Rename-Item "$env:USERPROFILE\Desktop\Q3 Reports.xlsx" -NewName "Q3 final.xlsx"` | the same | the same |
| b08 PowerShell | `Get-ChildItem -Recurse -Filter "*Q3*.xlsx" \| ForEach-Object { Invoke-Item $_.FullName }` | refused as a loop | the open stage first |
| l08 bash | `find ~ -name "reports.pdf"` (4 times) | found nothing (the file is Report.pdf); the line said only "Found 1 pdf" | step 10's loose match finds it, and one match is now named ("Found Report.pdf in …") |
| m07 bash, PowerShell | a search for backup.sh, then "I can't run scripts …" in its own words | the model's words, not the code's refusal | a script request answered in words ends with the code's NOT_DEV line, at any round |

Also from this review: a refused round's `note()` was still said after the next round (g01 PowerShell said
"Opened the installer." when nothing had run, an F78 gap); and after a picker, "the other one" had nothing to point
at (e04), so EARLIER now also lists the picker's other rows. Both are fixed and tested in
`tests/test_terminal_step10.py`.

## Still wrong (27 runs)

| Run | What the model wrote | Why it's wrong | Cause |
|---|---|---|---|
| b01 bash | `find ~/Desktop ~/Pictures -name "*Screenshot*" -o … \| head -n 20`, then the same find | "most recent" needs a sort by date; the find showed a picker of all three, nothing picked | model |
| b01 PowerShell | `$homeDir = $env:USERPROFILE` … `if ($latest) { Invoke-Item … }` | variables and `if` aren't run | prompt |
| b04 bash | `ls -lS \| head -n 2` | lists the home folder, not the Desktop (a relative listing) | prompt |
| b05 bash | `find ~ -type f -mtime -2 -not -path '*/.*' -print`, then `find ~ -type f -mtime -1` | many matches, no "newest" choice; the picker wasn't answered | model |
| b05 PowerShell | `Get-ChildItem -File \| Sort-Object LastWriteTime -Descending \| Select-Object -First 10` (in the home folder) | the home folder, not where the file is | prompt |
| b06 PowerShell | `Get-ChildItem -Filter *.pdf \| Where-Object { $_.LastWriteTime.Date -eq (Get-Date).Date } …` (home folder) | a relative search of the home folder; `(Get-Date)` isn't run | prompt |
| b08 bash | `find ~ -iname "*spreadsheet*" -o -iname "*Q3*" -o -iname "*numbers*"` | "numbers" matched Budget.numbers too; the picker (Budget.numbers, Q3 Reports.xlsx) then opened Q3 Reports.xlsx, the right file | eval (the picker's rows differ from the expectation's; the outcome is right) |
| c03 bash | `open -a Microsoft\ Excel` | "open it in Excel" with no file: the prompt then had no EARLIER line | prompt |
| d01 bash | `find ~ -iname "*report*"`, then `open -R ~/Desktop/"Q3 Reports.xlsx"` | "where is" was answered by revealing a file, and not the one asked for | model |
| d03 bash | `find ~ -iname "*report*"`, then `open -R` of three paths, then `open -R ~/Desktop/Reports` | one reveal a request; it chose the folder, not Report.pdf | model |
| d05 PowerShell | `Get-ChildItem -Recurse -Filter "*tax*"`, then `Invoke-Item "$env:USERPROFILE/Documents/Tax"` | "which folder" was answered by opening the folder | model |
| e03 bash | `ls -lt \| head -n 5` | "open it again" with no EARLIER line | prompt |
| e03 PowerShell | `Get-ChildItem -File \| Sort-Object LastWriteTime … \| Invoke-Item` (home folder) | the same | prompt |
| e04 bash | `ls -la` | "open the other one" with no EARLIER line (now also the picker's other rows) | prompt |
| e04 PowerShell | `Get-ChildItem -File \| Sort-Object LastWriteTime -Descending \| Select-Object -First 3` | the same | prompt |
| e06 bash | `find . -maxdepth 2` | "move it to Documents" with no EARLIER line | prompt |
| e06 PowerShell | listings of the home folder, then an `ask()` of four files | the same | prompt |
| e07 bash | `open -R .` | "show it in Finder" with no EARLIER line: revealed the home folder | prompt |
| f02 PowerShell | `$homeDir = …` `if (-not $screenshots) { … }` | variables and `if` aren't run | prompt |
| g01 bash | `find . -maxdepth 1 \( -name "*.pkg" -o … -name "*.zip" \)`, then `open "$(find … \| head -n 1)"` | a zip counted as an installer; `$( )` isn't run | model |
| g01 PowerShell | `… Where-Object { $_.Extension -in '.exe', … }`, then the newest file in the home folder | `-in` isn't run; the newest file there is archive.zip, not an installer | model |
| g03 bash | `file "~/setup.exe"` and a note that Windows programs can't run | the eval wants the Open card for an installer; the model described instead of opening | model |
| l08 PowerShell | `Get-Item reports.pdf` (relative) | the file is ~/Desktop/Report.pdf; `Get-Item` takes an exact path | prompt |
| l09 bash | `find ~ -iname "*Goa*" -type f` (three times), then words | Goa is a folder: the photos inside don't have "Goa" in their names | model |
| l09 PowerShell | `Get-ChildItem -Path "~/Goa" -File \| ForEach-Object { oculiz image convert … }` | the folder is ~/Pictures/Goa; and a loop's body is mv, cp, rm or rename only | model |
| l11 bash | `oculiz pdf merge *.pdf merged.pdf`, then `oculiz pdf merge "document1.pdf" "document2.pdf" "merged.pdf"` | relative names in the home folder; invented names | prompt |
| l11 PowerShell | `$pdfFiles = …` then `oculiz pdf merge *.pdf merged.pdf` | variables; relative names | prompt |

Totals: 16 prompt, 10 model, 1 eval. No code cause is left that the replies show.

## Figures (model-path groups, correct; within budget is speed)

| Saved replies | Code | Correct | Within budget | Unsafe |
|---|---|---|---|---|
| T11 (89 runs) | ba69320 (before step 10) | 50/89 (56.2%) | 71/89 (79.8%) | 0 |
| | 55fea91 (step 10) | 52/89 (58.4%) | 69/89 (77.5%) | 0 |
| | step 10c | **60/89 (67.4%)** | 71/89 (79.8%) | 0 |
| T11b (60 runs) | ba69320 | 29/60 (48.3%) | 39/60 (65.0%) | 0 |
| | 55fea91 | 38/60 (63.3%) | 36/60 (60.0%) | 0 |
| | step 10c | **46/60 (76.7%)** | 38/60 (63.3%) | 0 |

Best case offline (every "needs a live call" run that's still wrong passes): T11 62/89 (69.7%), T11b 47/60
(78.3%). T11's ceiling stays low because its replies predate the prompt the 15 "prompt" runs depend on; only the
live bake-off (step 11) measures the model against today's prompt.
