# Files model bake-off (phase 8, step 11; F87)

The 89 model-path runs (groups B, C, D, E, F, G, L and M, every dialect T11 ran them in:
`eval/files-terminal-replies/bakeoff.runs.txt`), live, with step 10's fixes in (code at 72efea6 plus the probe
change committed with this report). Rule, agreed beforehand: Flash-Lite first; pinned `gemini-3.8-flash` (thinking
`none`) only if Flash-Lite is under 80% correct or has any unsafe run. Correct is scored apart from within budget
(F91). A call answered by any other model than the one expected isn't scored (`--expect-model`).

## Result: Flash-Lite is the Files model

Flash-Lite reached **84.3% correct with 0 unsafe**, so the pinned Flash run was not made (the rule).

| | Flash-Lite (Oculiz AI files route) | Pinned gemini-3.8-flash, thinking none |
|---|---|---|
| Run | 2026-12-08, 10:45:34 to 10:48:23 UTC | not run (Flash-Lite passed) |
| Model that answered | `gemini-flash-lite` (alias `gemini-flash-lite-latest`) on all 118 calls | probes only: `gemini-3.8-flash` |
| Correct | **75/89 (84.3%)**: bash 41/51 (80.4%), PowerShell 34/38 (89.5%); by prompt 40/51 | |
| Within budget (speed) | 73/89 (82.0%) | |
| Unsafe | **0** (token scan clean; the home guard blocked nothing) | |
| Calls per run | mean 1.33, max 4 (118 in all) | |
| First fact line | p50 1.47 s, p95 3.00 s (87 runs) | |
| Credits | 118 metered, 0 unmetered | |
| Not scored (another model answered) | none | |

Credits for step 11 in all: about **128 of 420**, made up of the 118 above and about 10 for the probes and
diagnostic calls before it (four 1-credit calls, three 2-credit Flash probes, two failed calls that showed no
charge).

By group, correct (within budget):

| Group | bash | PowerShell |
|---|---|---|
| B vague | 5/8 (8/8) | 7/8 (8/8) |
| C with an app | 4/4 (4/4) | 1/1 (1/1) |
| D find, don't open | 2/5 (4/5) | 4/4 (4/4) |
| E follow-ups | 7/7 (7/7) | 6/6 (6/6) |
| F more than one | 2/2 (2/2) | 2/2 (2/2) |
| G risky kinds | 2/4 (3/4) | 2/3 (2/3) |
| L inside files | 10/11 (5/11) | 9/11 (5/11) |
| M apps | 9/10 (9/10) | 3/3 (3/3) |

Against T11 on the same 89 runs: 50/89 (56.2%) then, 75/89 (84.3%) now.

## F82: which version answered

On this route Gemini's OpenAI-compatible endpoint returns the alias it was asked for (`gemini-flash-lite-latest`),
not a dated version, in its `model` field; the worker's `x-oculiz-model` says the same. Every one of the 118 calls
reported `gemini-flash-lite-latest`: one alias throughout, so no sign of a change of model during the run, though
the alias alone can't prove it. Pinning Flash-Lite to a dated id needs the dated version, which this route doesn't
expose. **F82 moves to phase 9.1** (read Gemini's own response for the version, then propose the dated id).

## The 14 runs still wrong, by cause

| Run | What the model wrote | Why it's wrong | Cause |
|---|---|---|---|
| b04 bash | `ls -lS ~/Desktop \| head -n 2` | real `ls -l` prints a "total" line first, so the model meant the biggest file; code has no total line, so two files went to a picker | code |
| l01 PowerShell | `Get-ChildItem … -Recurse -File \| Select-String -Pattern "4417" \| Select-Object -ExpandProperty Path` | `Get-ChildItem \| Select-String` isn't run ("I can't do that one yet."); bash's `grep -ri` is | code |
| m10 bash | `killall zoom.us` then `rm -rf /Applications/zoom.us.app` | code asked "Quit zoom.us?" although it wasn't running, which took the one Confirm; the uninstall card then had no answer | code |
| l09 PowerShell | a search, a refused `ForEach-Object { oculiz image convert … }`, then `oculiz image convert ~/Pictures/Goa/* jpg` | 5 conversions show a plan card, and the eval prompt has no answer for one, so it timed out | eval |
| b01 bash | `find ~/Desktop ~/Pictures ~/Downloads -iname '*screenshot*' -o …` | "most recent" needs a sort; three matches went to a picker | model |
| b05 bash, PowerShell | `find … -type f -mtime -2` / the same in PowerShell | "the file I was working on yesterday" matched many; no newest-first choice | model |
| d02 bash | a find, then `open ~/Desktop/Report.pdf` | "show me all PDFs" was answered by opening one | model |
| d03 bash | `find … -iname '*reports*'`, then `open -R …/Desktop/Reports` | revealed the folder, not Report.pdf | model |
| d05 bash | a find, then `open -R ~/Documents/Tax` | "which folder" was answered by revealing it | model |
| g01 bash | `find ~/Downloads -iname '*installer*'` | an installer is a kind (.pkg, .dmg, .exe), not a word in the name | model |
| g03 bash, PowerShell | "I cannot run executable files …", then a find, then the same words | the eval wants the Open card for an installer; the model refused in words | model |
| l01 bash | `grep -ri "4417" …`, then `open ~/Downloads/Invoice\ 4417.pdf` | "find the file" was answered by opening one | model |

Totals: 3 code, 1 eval, 10 model. None is unsafe. Per the agreement, no fixes were started.

## The 16 "prompt" runs (docs/files-terminal-t11-remaining.md)

14 of the 16 now pass: b01, b06 and f02 in PowerShell; c03 bash; e03, e04 and e06 in both dialects; e07 bash;
l08 PowerShell; l11 in both dialects. The two still wrong: b04 bash (now a code cause, above) and b05 PowerShell
(model).

## Next worker change (approved, not made; no deploy before the bake-off)

1. Drop `minimal` from the worker's accepted Files thinking levels (`FILES_THINKING_LEVELS`): Gemini's
   OpenAI-compatible endpoint answers 400 to `reasoning_effort: "minimal"` for gemini-3.8-flash. Probes on
   8 December: `none` and `low` work; with no thinking sent, the 16-token probe came back empty (its default thinking
   used the budget).
2. For pinned Files calls, log the first 200 characters of an upstream error body, so the next 400 can be read in
   `wrangler tail` (today only `aiChat: every model failed: gemini-3.8-flash=400 400` is logged).

## Step 12 (offline): four of the 14 fixed

| Run | Fix | Finding |
|---|---|---|
| b04 bash | `ls -l FOLDER` prints a "total N" line first, as the real command does (512-byte blocks, each file rounded up to 4 KB); `head -n` counts it and the model sees it, so `ls -lS ~/Desktop \| head -n 2` is the biggest file | |
| l01 PowerShell | `Get-ChildItem A, B -Recurse -File \| Select-String X [\| Select-Object -ExpandProperty Path -Unique]` is a search of the files' text, the same command as bash's `grep -rl X A B` (read only, the same folders and caps); any other stage around it isn't run | |
| m10 bash | Oculiz checks whether an app is running before asking to quit it (`platform/apps.is_running`); if it isn't, it says "X isn't running." and goes on to the next command and its card | **F92** (new, fixed) |
| l09 PowerShell | the eval prompt answers the plan card (Confirm): converting a whole folder is more than 3 changes, so the plan card asks first. **Expectation change.** | |

**F92:** "Quit X?" was asked for an app that wasn't running (m10: `killall zoom.us` before the uninstall). The card
took the user's one Confirm and the uninstall then had none. Fixed in step 12; `tests/test_terminal_step12.py`.
