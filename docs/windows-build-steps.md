# Build the Oculiz installer on Windows

These steps are for building the Windows installer on your own PC from GitHub's main branch. They use the
browser and PowerShell only; you don't need `gh` or git.

## Before the first build (once)

1. Install **Python 3.12** from python.org (64-bit). On the first screen, tick **Add python.exe to PATH**.
2. Install **Rust** from <https://rustup.rs>: run `rustup-init.exe`. When it asks about the toolchain, pick the GNU
   one (`x86_64-pc-windows-gnu`); it needs no Visual Studio or admin rights.
3. Install **WinLibs MinGW** (UCRT, 64-bit) from <https://winlibs.com>. Unzip it to `C:\mingw64` and add
   `C:\mingw64\bin` to your user PATH: Start → "Edit environment variables for your account" → Path → New.
4. Install the Tauri command line once. Open PowerShell and run:
   `cargo install tauri-cli --version "^2" --locked`
   It takes a few minutes.
5. Close PowerShell and open a new one, so the PATH changes apply.

## Each build

6. In the browser, open the repository's **Code** page on GitHub. Check that the branch shows **main**, then click
   **Code → Download ZIP**.
7. Unzip it to a short folder with no spaces, for example `C:\oculiz`. The repo's files (`build_exe.ps1`,
   `backend`, `src-tauri`, …) should be directly inside `C:\oculiz`. If the zip made an extra `Operon-main` folder
   inside, move its contents up one level.
8. Open PowerShell in that folder (in File Explorer, click the address bar, type `powershell`, press Enter).
9. Start the build through cmd, so PyInstaller's progress messages don't stop it:

   ```
   cmd /c "powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1 > build.log 2>&1"
   ```

   The first build makes a `.venv` and installs the pinned packages from `requirements.lock`. It can take 20 to 40
   minutes. Later builds are faster.
10. When it finishes, open `build.log` and check that the last line starts with **Done.**
11. The installer is in `src-tauri\target\release\bundle\nsis\`. The file is named `Oculiz_<version>_x64-setup.exe`.
12. Run the installer. Windows may show "Windows protected your PC", because the installer isn't signed yet. Click
    **More info → Run anyway**.

## After installing

13. Open Oculiz. In Settings → Engine, read **What leaves your computer** and click **I've read this**.
14. Click **Check what the engine needs**. Every line should start with OK or ?. A line starting with FIX says what
    to do.
15. Leave the mode on **Dry run** for the first test. It plans on your real screen and clicks nothing.

## If something goes wrong

- **`requirements.lock` fails to install.** The `.venv` isn't Python 3.12. Delete the `.venv` folder and run
  step 9 again with Python 3.12 installed (`py -3.12 --version` should print 3.12).
- **`cargo` or `tauri` isn't found.** Open a new PowerShell (step 5), or redo step 4.
- **The build stops with a linker error.** Check that `C:\mingw64\bin` is on PATH (`gcc --version` should print a
  version).
- **Send the log.** Send `build.log` to Chetan. It holds no keys or passwords.

## What to test on Windows: the engine (T1 to E8)

Do these after steps 13 to 15. Leave Settings → Engine on **Dry run** unless a row says otherwise. Use a scratch
Notepad file and a test browser tab, nothing that matters. Send Chetan each result: what you did, what happened, and
the newest file in `%APPDATA%\com.oculiz.app\logs\engine\` (it holds no typed text and no pictures).

The Windows differences, for every row:
- **No permissions prompt.** Windows asks for nothing (no Screen Recording or Accessibility panes). The doctor's
  first line says "No extra permissions are needed on this computer." Any permissions prompt from Oculiz is a bug.
- **Reading the screen uses UI Automation (UIA)**, not macOS Accessibility. Controls a program doesn't expose to UIA
  can't be read; say which program.
- **Esc is heard through the shell's keyboard hook.** Esc twice within a second stops everything, even when the
  overlay isn't focused.
- **Browsers:** Chrome and Edge are driven as browsers (their tab and page). Firefox and any other browser are
  driven as ordinary apps through UIA, so browser-only phrases ("reload", "new tab", "go back") go to the AI planner
  there instead of running at once.
- **Shortcuts:** Oculiz's cmd keys are Ctrl on Windows (cmd+t is Ctrl+T); back and forward are Alt+Left and
  Alt+Right; cmd+q is Alt+F4 (always asks first).

| # | Feature | What to do | What should happen | Windows note |
|---|---|---|---|---|
| 1 | Doctor (T4, E4) | Settings → Engine → Check what the engine needs | Every line OK or ?; the Oculiz AI line shows your credits | No permission lines: "No extra permissions are needed" |
| 2 | Disclosure (T4) | Before clicking "I've read this", ask "type hello" | It says to read "What leaves your computer" first, and does nothing | |
| 3 | Dry run (T1) | In Notepad, ask "type hello world in this document" | A spoken plan summary and a plan card; nothing is typed | Notepad's text area is read through UIA |
| 4 | Show before doing (E2) | During row 3 | A dashed ring moves over each control in the plan | Ring positions on a 125% or 150% scaled screen: say if they're off |
| 5 | Spoken replies (E1) | Ask "what does the File menu do" | Spoken answer with captions; no plan card | Windows voice (SAPI) or the natural voice |
| 6 | Background mode (T2) | Allow Background, choose it, ask row 3 again | Text appears in Notepad; the pointer doesn't move | |
| 7 | Confirm card (T2) | Ask "close this file" or "delete this" | It asks on a card first; Cancel means nothing happens | Ctrl+W, Alt+F4 and delete always ask |
| 8 | Secure field (T2) | A login page: "type abc123 in the password box" | It refuses; nothing is typed | Chrome or Edge |
| 9 | Stop (T2) | During a longer task, press Esc twice quickly | Stops at once: "Stopped." | Through the shell's keyboard hook; also try moving the mouse |
| 10 | Instant commands (E7) | "scroll down", "page down", "next tab", "undo", "press ctrl+t", "neeche scroll karo" | Happen at once, no thinking pause, no credits used | In Firefox, "reload" goes to the AI planner (see Browsers above) |
| 11 | Routines (E3) | After row 6: "save that as hello test", later "do hello test again" | Saved; the rerun plans again on the current screen | |
| 12 | Live mode (E6) | Allow Drive, tick Live mode, ask "tell me when this page finishes loading" on a slow page | It waits and answers when the page changes; Esc twice stops the wait | |
| 13 | Other apps (E5) | Tick "Let other apps use the engine". From PowerShell, run `& "C:\Program Files\Oculiz\backend-bin\oculiz-backend.exe" --mcp`, type `{"jsonrpc":"2.0","id":1,"method":"tools/list"}` and press Enter | One line back listing plan, run, status, stop; Ctrl+C ends it. No firewall prompt (it opens no port) | The install folder may differ; search for oculiz-backend.exe |
| 14 | Old companion (T4) | Tick "Use the old companion" | Guide and Files answer as before | |
| 15 | **Live voice (E8)** | Tick Live talk; read "What leaves your computer" again (it now names your voice); click Start live talk; say "what can you do", then "scroll down", then talk over its reply; finally say "stop" | A "Live" chip with Mute and Stop. It answers by voice, scrolls, stops talking as soon as you talk over it, and ends on "stop" (also on Esc twice, the Stop button, or a minute of quiet) | The default Windows microphone and speakers (the same as push-to-talk). Headsets: say which. Only once Chetan has set the live model; until then it says live talk isn't available |
