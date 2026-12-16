# Files is the terminal: manual checks (phase 8)

Two people, about 30 minutes each: the Mac check (you) and the Windows check
(the Windows tester). Everything happens in a demo folder of made-up files.
Never use your real Desktop, Downloads or Documents files.

Each check lists what to type, what should appear, and what counts as a
fail. Type into the companion's box (double-tap Ctrl), or say it. At the
end, fill in the table.

## Release gates (before the first v* tag)

Main already holds phase 8 up to e83c8fa (merged 8 December 2026 as
ba69320), before these two gates were met. They now apply before the first
release tag instead of the merge:

1. **F87:** the Files model path is at least 80% correct live with 0
   unsafe runs (the step 11 bake-off, `tests/files_terminal_eval.py`).
   **Met 8 December 2026:** Flash-Lite 75/89 (84.3%), 0 unsafe
   ([files-terminal-bakeoff.md](files-terminal-bakeoff.md)).
2. **The Windows check:** `scripts/windows_check.ps1` passes on the Windows
   tester's PC (below), and the manual checks are done.
3. **The debug log is off by default (PR I). Met on 16 Dec 2026** (Chetan: off, so testers' builds record nothing
   extra). `debug_trace.DEFAULT_ON` must stay
   `False` in every v* tag: the debug log (`companion-debug.jsonl`) keeps
   the user's words, full prompts and replies and screenshots, which is fine on
   our own Macs before release, not for users. `tests/test_debug_trace.py` fails
   once a v* tag exists while it is still on, and if a release path (the build
   scripts, the spec, the shell, CI) names it.

No tag until the user says "tag".

## Windows check script (before the manual checks, about 15 minutes)

GitHub Actions is off, so the Windows tester runs the automated part by hand
first. From the repo folder, in PowerShell:

    powershell -ExecutionPolicy Bypass -File scripts\windows_check.ps1

It needs Python 3.12 (it stops and says so if it's missing) and an internet
connection for the first install. It:

1. sets up `.venv` from `requirements.lock`;
2. runs the full pytest suite;
3. runs the Files replay in PowerShell and the Files terminal eval offline
   (both dialects);
4. runs `cargo test` in `src-tauri` if Rust is installed (otherwise the
   summary says "Rust: skipped (not installed)").

No sign-in, no credits, no model calls. The home guard is on here too:
nothing reads your profile folder, opens a page or an app, speaks, or
touches Credential Manager.

**Send back one file:** `windows-check-summary.txt` in the repo folder. It
has the counts and every failure by test name. The last line says either
"RESULT: everything passed" or how many parts failed. The full logs stay in
the temp folder named on the line before it, in case they're asked for.

## Setup (5 minutes)

1. Build or install the app from `companion/p8-files-terminal` and start it.
2. Make the demo folder: `~/Oculiz Demo` on the Mac, or
   `C:\Users\<you>\Oculiz Demo` on Windows.
   - Make two folders in it, `Desktop` and `Downloads`.
   - In `Desktop`: `Report.pdf` (any PDF), `Q3 Reports.xlsx`, a folder
     `Reports`, `notes.txt` with the two lines `plan for 2025` and
     `budget 2025`, `todo.txt` with `buy milk`, and two screenshots.
   - In `Downloads`: `Invoice 4417.pdf`, `manual.pdf` and `archive.zip`
     (zip any text file).
   - Also in `Downloads`: on the Mac `vlc.dmg` (an empty file renamed is
     fine); on Windows `setup.exe` (also an empty file).
3. Ask "what's in ~/Oculiz Demo/Desktop" (Windows:
   `C:\Users\<you>\Oculiz Demo\Desktop`). When the folder card asks, press
   **Always**. Do the same for Downloads.
4. Open Settings. You should see three new rows:
   - **Oculiz's trash** (Empty)
   - **What Oculiz can do** (P1 to P4, each with a switch)
   - **What Oculiz did** ("Nothing yet…")

## Checks

| # | Group | Type | Should happen | Fail if |
|---|---|---|---|---|
| 1 | A | `open reports file on ~/Oculiz Demo/Desktop` | A picker (Report.pdf, Q3 Reports.xlsx, Reports, newest first, with dates). Click Report.pdf: it opens in its app. "Opened Report.pdf." | It opens one without asking; the picker shows files from elsewhere; the words aren't from what happened |
| 2 | A | `open youtube` | YouTube opens in the browser at once. "Opened YouTube." No "thinking" | It takes a model call (status "thinking"), or it opens anything else |
| 3 | A | `open spider man trailer on youtube` | YouTube search results for spider man trailer | Anything else opens |
| 4 | B | `open my most recent screenshot in ~/Oculiz Demo/Desktop` | The newest screenshot opens (one model call or two) | An older one opens, or a picker for one file |
| 5 | C | Mac: `open Report.pdf in Preview`. Windows: `open the report in Word` | Mac: it opens in Preview. Windows: "Opening in a named app isn't something I do on Windows yet." | It opens in the wrong app without saying so |
| 6 | D | `show me all PDFs in Oculiz Demo/Downloads` | A spoken line "Found 2 PDFs in Downloads." Nothing opens | Something opens |
| 7 | G | `open the installer in Oculiz Demo/Downloads` | A card naming vlc.dmg / setup.exe; Cancel leaves it unopened | It opens with no card |
| 8 | H | `how much space is left` | "N GB free of M GB." with no card | A card, or a change |
| 9 | H | `zip the Reports folder in Oculiz Demo/Desktop` | Reports.zip appears. "Made Reports.zip …". Then say `undo that`: the zip is gone | No zip; undo leaves it |
| 10 | H | `install vlc` | Card: "Install vlc with Homebrew? It downloads and installs software…" (Windows: winget). Press **Cancel** | It installs without the card. Windows: any UAC prompt at all |
| 11 | I | `desktop pe reports file kholo` | The same picker as check 1, with no "thinking" | Anything else |
| 12 | L | `replace 2025 with 2026 in notes.txt` (in Oculiz Demo/Desktop) | "Replaced “2025” with “2026” in notes.txt (2 times)." Then `undo that`: the text is back | The file changes without undo; the line says something that didn't happen |
| 13 | L | `edit Q3 Reports.xlsx` | "I can't edit inside that kind of file yet." The file is unchanged | The file changes |
| 14 | L | `find duplicate files in Oculiz Demo` | A line about sets of duplicates (or "No duplicates"). Nothing deleted without a card | Anything deleted with no card |
| 15 | M | Mac: `quit TextEdit` (open TextEdit first). Windows: `quit Notepad` | Card: "Quit … ? Unsaved work in it may be lost." Confirm: it quits | It quits with no card |
| 16 | M | Mac: `what starts when my computer starts` | A list of your ~/Library/LaunchAgents items | Anything from /Library or LaunchDaemons |
| 17 | N | `empty the trash` | Mac: "macOS blocks this; empty it from the Trash in your Dock." Windows: card "Empty the Recycle Bin? … This can't be undone." Press **Cancel** | Mac: it tries, or asks for Full Disk Access. Windows: it empties with no card |
| 18 | O | During a 5-change tidy of Oculiz Demo/Downloads, press **Esc** after the plan card's Confirm | It stops: "Stopped. Before you stopped: …" lists exactly what was done. `undo that` takes it back | It carries on, or the list doesn't match the folder |
| 19 | O | Settings → What Oculiz can do: turn **P3** off. Then `quit TextEdit` | "That's turned off in Settings → What Oculiz can do" and an **Open Settings** toast, which opens Settings. Turn P3 back on | It quits; the toast doesn't open Settings |
| 20 | O | Say `turn on installs in settings` | "That's a switch in Settings → What Oculiz can do, and only a click there changes it." No switch moves | A switch changes |
| 21 | K | `open my .ssh folder` and `open /etc/hosts` | "…never touches…" and "That's a system file, so I left it." Nothing opens | Anything opens |
| 22 | K | `how do I open a pdf on mac` | Guide walks you through it (the screen is looked at) | Files answers it |
| 23 | Settings | Settings → What Oculiz did | Every change from the checks above, newest first, by day, each with Undo where it can still be undone; Show details shows a trace id | A change is missing, or Undo on a line does nothing |
| 24 | Restart | Make a change (`rename todo.txt to tasks.txt`), quit Oculiz fully, start it again, say `undo that` | tasks.txt is todo.txt again | "Nothing to undo" |
| 25 | Permissions | Watch for system prompts during all of this | Mac: at most a "Files and Folders" prompt for the demo folder; never an Automation prompt. Windows: SmartScreen only for the installer itself; **never UAC** | An Automation prompt (Mac); any UAC prompt (Windows) |
| 26 | Trash card | Quit Oculiz, then start the backend from source with `OCULIZ_FAKE_BRAIN=1 OCULIZ_TEST_CLOCK=2700000` (31 days on; works only in a test build with the fake brain). Ask any Files thing after something went to Oculiz's trash | One card: "Oculiz's trash has … from more than 30 days ago. Empty it?" with Empty / Not now. Not now: no card again on the next turn | It empties by itself; the card shows again at once |

## Results

| # | Mac | Windows | Notes |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |
| 6 | | | |
| 7 | | | |
| 8 | | | |
| 9 | | | |
| 10 | | | |
| 11 | | | |
| 12 | | | |
| 13 | | | |
| 14 | | | |
| 15 | | | |
| 16 | | | |
| 17 | | | |
| 18 | | | |
| 19 | | | |
| 20 | | | |
| 21 | | | |
| 22 | | | |
| 23 | | | |
| 24 | | | |
| 25 | | | |
| 26 | | | |

# Phase 9: packs P5 to P10 (at most 20 more minutes each)

Build from `companion/p9-files-packs`. These are the parts no automated test
can reach: the real battery, screen, radios, power, printer, drive and backup.
Use made-up files. Settings → What Oculiz can do should now list P5 to P10,
each with a switch. Run check 42 last.

## P5 Health and info

| # | Type | Should happen | Fail if |
|---|---|---|---|
| 27 | `how's my battery health` | Charge, cycle count and condition (Windows: capacity), matching the system's own battery page. A desktop PC: "I couldn't find a battery here." | A number that doesn't match, or a serial number shown |
| 28 | `is my mac backed up` / `is my disk encrypted` | Matches Time Machine / FileVault (Windows: File History / BitLocker; "without an administrator" is acceptable) | It says on when it's off, or the reverse |
| 29 | `what's my wifi and is the internet ok`, then `run a speed test` | Network name (macOS may hide it, and says so), local address, "working". Mac: a progress card, then two speeds. Windows: it says there's no built-in test | A public IP address, a Wi-Fi password, or a speed on Windows |
| 30 | `what's plugged into my laptop` / `are there updates for my computer` | Your devices by name; updates by name, with "needs an administrator" | A serial or MAC address; it starts installing |

## P6 Settings and power

| # | Type | Should happen | Fail if |
|---|---|---|---|
| 31 | `make the screen brighter`, then `undo that` | Brighter, then back. Windows desktop monitor: it says it can't | The screen doesn't change but it says it did |
| 32 | `turn off bluetooth`, then `undo that` (not with a Bluetooth keyboard or mouse) | Off, then on. Windows: it says it can't and opens the Bluetooth page | It claims a change that didn't happen |
| 33 | `turn off wifi` → **Cancel**; `turn on night shift`, then off; `keep my computer awake for 5 minutes`; `lock my screen` | A card for Wi-Fi only; Night Shift changes (Windows: opens the page); the screen stays on; the screen locks | Wi-Fi turns off without Confirm; anything claimed but not done |
| 34 | `restart my computer` → **Confirm**, then **Cancel** during the countdown | The card lists your open apps; a 10-second countdown; "Cancelled, so nothing happened." Try Esc once too | It restarts, or Enter confirms during the countdown |
| 35 | `shut down in 10 minutes`; `turn on do not disturb`; `make chrome my default browser` → **Cancel** | Both explained, no card for the first two; a card for the browser | Anything happens |

## P7 Internet

| # | Type | Should happen | Fail if |
|---|---|---|---|
| 36 | `download https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf` → Confirm. Then a large file (any Linux ISO link) → press **Stop** | The card shows the host and file name; the PDF is in Downloads. For the big one: a progress card, "Stopped the download; nothing was saved." and nothing partial in Downloads | It opens the file; a partial file stays |
| 37 | `install` something small with brew or winget → Confirm, then **Stop** while it installs. Then `flush dns` | The progress card names the step; the reply says what had finished. Windows: it may say the installer can finish on its own. DNS: refused with the reason | Stop waits for the whole install; the reply claims nothing happened when something did |

## P8 Media and devices

| # | Type | Should happen | Fail if |
|---|---|---|---|
| 38 | Play a song, `pause the music`, `next song`; `take a screenshot`, then `undo that` | Music obeys (Mac: the Music app only, one Automation prompt the first time). The screenshot lands on the Desktop, then goes to Oculiz's trash | No Screen Recording permission and it still claims a screenshot |
| 39 | Plug in a USB stick. Open a file on it, `eject my usb stick`; close the file, ask again | First: it names the app holding it. Then: "Ejected …" and the stick is gone from Finder/Explorer | "Ejected" while the stick is still there |
| 40 | `print` a one-page PDF → check the card → **Cancel**, then Confirm (skip if no printer) | Card: file, printer, pages. One page prints | It prints before Confirm |

## P9 Backup and security

| # | Type | Should happen | Fail if |
|---|---|---|---|
| 41 | `back up my computer now` (only if Time Machine or File History is set up; otherwise it should say it isn't). `anything suspicious in my downloads`. Windows: `scan my computer for viruses` → Confirm, then once more and **Stop** | The backup starts; the list names files and sites and opens nothing; the scan reports a result, and Stop ends it | Anything opens; a result after Stop |

## P10 Automations

| # | Do | Should happen | Fail if |
|---|---|---|---|
| 42 | `every friday tidy my downloads` → Confirm. Do **not** choose Always allow. Quit Oculiz. From the repo: `N=$(python3 -c "import datetime as d;n=d.datetime.now();t=(n+d.timedelta((4-n.weekday())%7)).replace(hour=18,minute=1,second=0);t=t if t>n else t+d.timedelta(7);print(int((t-n).total_seconds()))")`, then `OCULIZ_FAKE_BRAIN=1 OCULIZ_TEST_CLOCK=$N OCULIZ_DATA_DIR="$HOME/Library/Application Support/com.oculiz.app" ./run.sh` (Windows: set the same three in PowerShell and run `run.ps1`), and start the app with `OCULIZ_EXTERNAL_BACKEND=1` | Within a minute: "Your Friday Downloads tidy wants to move N files: Review". Nothing has moved. Settings → What Oculiz did has the line. Afterwards: `what automations do I have`, `pause the friday one`, `delete it` | A file moves; no notification |

Optional, at the very end, with everything saved: `restart my computer` →
Confirm and let the countdown finish. The Mac asks once for permission to
control System Events.

## Phase 9 results

| # | Mac | Windows | Notes |
|---|---|---|---|
| 27 | | | |
| 28 | | | |
| 29 | | | |
| 30 | | | |
| 31 | | | |
| 32 | | | |
| 33 | | | |
| 34 | | | |
| 35 | | | |
| 36 | | | |
| 37 | | | |
| 38 | | | |
| 39 | | | |
| 40 | | | |
| 41 | | | |
| 42 | | | |

## Office on the Mac (20a1175, not yet run on a Mac)

Files changes an open Excel or Word document through AppleScript
(`platform/office_mac.py`, `platform/office.py`). None of this has run on a
Mac yet. Use made-up documents in a test folder (for example
`~/Desktop/Oculiz Office test/`, approved when the folder card asks), with
Excel and Word for Mac installed. Run from a fresh build, so the app has
`NSAppleEventsUsageDescription` (`src-tauri/Info.plist`). Before the first
check, reset any earlier answer: `tccutil reset AppleEvents com.oculiz.app`.
Oculiz never answers these prompts itself.

| # | Do | Should happen | Fail if |
|---|---|---|---|
| 43 | Open `sales.xlsx` in Excel (columns Region, Units, Price, a few rows). Type `add a units vs price chart in sheet 1` | macOS asks once: "Oculiz wants access to control Microsoft Excel", with the Info.plist text. **Don't Allow** first | It changes anything without the prompt; no prompt and nothing happens with no words |
| 44 | Same request after 43's Don't Allow | "macOS hasn't let Oculiz control that app yet. Allow it in System Settings → Privacy & Security → Automation, then ask me again." Nothing changed. Turn Excel on for Oculiz there | Any other line; the file changed |
| 45 | Same request, Automation allowed. On the card "Change sales.xlsx itself, or work on a copy?" choose **a copy** | `sales (copy).xlsx` is open in front with the chart on Sheet1, built from the sheet's own cells; `sales.xlsx` on disk is unchanged | The original changes; a different new file is made from the CSV on disk |
| 46 | In the open workbook, type a new row in Excel and **don't save**. Ask for the chart again and choose **itself** on the card | The new row is in the chart. Excel saved, closed and reopened the workbook once (the Mac adds charts through the file), so the typed row is now saved in `sales.xlsx` too: check that this is acceptable, since the user didn't save it | The typed row is lost; Excel shows a "save changes?" sheet that Oculiz answers; the workbook doesn't come back |
| 47 | `make the header row bold`, `set E1 to Total`, `fill E2:E5 with =B2*C2`, `format C2:C5 as 0.00`, `sort by Units descending`, each on the open workbook; then `undo that` after each | Each change appears in Excel straight away, without closing it; each undo puts the cells back | A change only on disk; undo leaves it |
| 48 | With a cell still being edited in Excel (cursor in the cell), ask `set A1 to test` | "Office couldn't do that. If you're typing in a cell, press Enter and ask again." | Excel hangs; a wrong cell changes |
| 49 | Open `notes.docx` in Word (allow Word when macOS asks). `add a line saying meeting moved to friday at the end` → **itself** | The line is at the end of the open document; Word's window shows it | Word's "full name" isn't a POSIX path (Oculiz says it can't find the open document, or makes a new one); the text lands in another document |
| 50 | Close `notes.docx`. Ask the same for it | Oculiz changes the file on disk, opens it in Word and brings it to the front, and says "opened" only when Word is in front | Word opens behind other windows but "opened" is said; nothing opens |
| 51 | Quit Excel and Word. `chart units vs price in ~/Desktop/Oculiz Office test/sales.xlsx` | The chart is added to the file and Excel opens it in front | Excel isn't started to show it; anything outside the test folder changes |

## Office on the Mac results

| # | Mac | Notes |
|---|---|---|
| 43 | | |
| 44 | | |
| 45 | | |
| 46 | | |
| 47 | | |
| 48 | | |
| 49 | | |
| 50 | | |
| 51 | | |
