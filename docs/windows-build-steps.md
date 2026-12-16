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
