# Recording the Windows fixtures

The platform conformance suite (`tests/test_platform_conformance.py`) and the
replay tests run the real `WinPlatform` on recorded snapshots
(`RecordedWinSource`: the recording is reported back as physical pixels, the
way Win32 and UI Automation report it, and `WinPlatform` converts it to
logical points). Until the files below exist in `tests/fixtures/snapshots/`,
their tests skip with "Windows fixtures not recorded yet". Once they are
committed, the Windows CI runner runs them on every push.

Recordings hold logical points on every OS (W1): a display keeps its
origin and its size is divided by its DPI scale. Use made-up content only.

## Setup (once)

1. A Windows 10 or 11 PC, with the repo checked out and Python 3.12.
2. In PowerShell, from the repo, start the backend with recording on:

   ```powershell
   $env:OCULIZ_RECORD_SNAPSHOTS = "1"
   .\run.ps1
   ```

   `run.ps1` makes a launch token and runs the backend with
   `OCULIZ_EXTERNAL_BACKEND=1`, so it writes `api-token` to
   `%APPDATA%\com.oculiz.app\`.
3. Quit Oculiz if it is running. In a second PowerShell, start the installed
   app on that backend:

   ```powershell
   $env:OCULIZ_EXTERNAL_BACKEND = "1"
   & "$env:LOCALAPPDATA\Oculiz\oculiz.exe"
   ```

   (Use the path where Oculiz is installed if it differs.)

## Each fixture

For each row: set up the screen, put the mouse over the window, open the type
box (double-tap Ctrl) and ask the question **once**. A turn that looks at the
screen saves `tests/fixtures/snapshots/<app>-<time>.json` plus `.reply.txt`.
Rename the pair to the fixture's name (e.g. `win-explorer.json`,
`win-explorer.reply.txt`) and delete any extra pairs.

| Fixture | Set up | Ask |
|---|---|---|
| `win-explorer` | File Explorer on a demo folder (e.g. `Desktop\Oculiz Demo` with 3–4 made-up files), in front. Display scaling 100%. | "how do I make a new folder here" |
| `win-browser-form` | `tests/fixtures/test-form.html` open in Edge, in front. | "walk me through filling in this form" |
| `win-settings` | Settings open on **Personalization → Colors**. | "walk me through switching to dark mode" |
| `win-spreadsheet` | Excel or LibreOffice Calc with a made-up table, ribbon/toolbar visible. | "how do I add a chart to this spreadsheet" |
| `win-dialog` | Notepad: type a line, press Ctrl+W (or close the window) so the "Do you want to save" dialog shows; mouse over **Cancel**. | "what does this button do" |
| `win-scaled-150` | Settings → System → Display → Scale **150%** on the display you record on, then `tests/fixtures/test-form.html` in Edge, in front. Set the scale back afterwards. | "walk me through filling in this form" |

## Check the files

Recording already scrubs them: field values are dropped, your home folder
(`C:\Users\<you>`) becomes `C:\Users\demo` and your user name `demo`, and
windows of other apps keep their bounds and order but are titled
"Other window". Re-scrub a file with
`.venv\Scripts\python.exe -m backend.companion.snapshot --scrub FILE...`.
`test_recorded_fixtures_name_nobody` fails if a fixture still names you.

Then run, offline:

```powershell
.venv\Scripts\python.exe -m pytest tests/test_platform_conformance.py tests/test_platform_windows.py tests/test_companion_replay.py
```

`win-scaled-150.json` should show `"scale": 1.5` on its monitor and logical
sizes (e.g. a 1920×1080 panel as 1280×720).
