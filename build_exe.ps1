# Builds Oculiz end-to-end into a Windows installer:
#   1. Freeze the Python backend (backend/) into a folder via PyInstaller (--onedir:
#      a single-file exe unpacked ~170 MB on every launch, ~18 s of a 20 s start).
#   2. Stage that folder as the backend-bin resource the shell starts.
#   3. Run `cargo tauri build` to produce the NSIS installer + raw .exe.
#
# Run this after ANY change to backend/ or frontend/ — the sidecar exe and
# bundled frontend are snapshotted at build time, not read live.
#
# -SkipPipInstall: don't run `pip install -r requirements.lock`. The lock is hash-pinned for
# Python 3.12, so on a 3.13 .venv the install fails; use this when .venv is already complete.
# On Windows PowerShell 5.1, PyInstaller's progress on stderr is treated as an error under
# "Stop", so start this through cmd:
#   cmd /c "powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1 -SkipPipInstall > build.log 2>&1"

param([switch]$SkipPipInstall)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Make sure Rust/Cargo (installed via rustup, GNU toolchain — no MSVC/admin
# rights required) and WinLibs' MinGW are on PATH for this process.
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
            [System.Environment]::GetEnvironmentVariable("Path", "User")

if (-not (Test-Path ".venv")) {
    # requirements.lock is made for Python 3.12 (T5): use it when the py launcher has it.
    $hasPy312 = $false
    try { & py -3.12 -c "import sys" 2>$null; $hasPy312 = ($LASTEXITCODE -eq 0) } catch { }  # no py launcher: fine
    if ($hasPy312) {
        Write-Host "Creating Python virtual environment with Python 3.12..."
        & py -3.12 -m venv .venv
    } else {
        Write-Host "Creating Python virtual environment..."
        python -m venv .venv
    }
}
$pyVer = & ".venv\Scripts\python.exe" -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($pyVer -ne "3.12") { Write-Warning ".venv is Python $pyVer; requirements.lock is made for 3.12." }
# Pinned, hash-checked versions, PyInstaller included (T5); PyInstaller freezes from this venv.
if ($SkipPipInstall) {
    Write-Host "Skipping the package install (-SkipPipInstall): using what is already in .venv."
} else {
    & ".venv\Scripts\python.exe" -m pip install -r requirements.lock --quiet
}

Write-Host "`n== 1/3  Freezing Python backend with PyInstaller =="
Remove-Item build, dist, "oculiz-backend.spec" -Recurse -Force -ErrorAction SilentlyContinue
# `python -m PyInstaller`, not the .venv\Scripts\pyinstaller.exe wrapper: that
# wrapper exe was found to exit 1 with zero output on this machine (even
# --version fails silently) while the module invocation works fine — some
# local issue with the generated entry-point exe, not a PyInstaller bug.
& ".venv\Scripts\python.exe" -m PyInstaller --onedir --noconfirm --name oculiz-backend `
    --collect-all anthropic --collect-all openai --collect-all google.generativeai `
    --collect-all sounddevice --collect-all faster_whisper --collect-all pyttsx3 `
    --collect-all comtypes --hidden-import comtypes.client `
    --collect-all kokoro_onnx --collect-all espeakng_loader --collect-all onnxruntime --collect-all phonemizer `
    --collect-all pptx --collect-all av --hidden-import backend.studio_video --hidden-import backend.slides_render --hidden-import backend.site_render --hidden-import backend.site_samples --hidden-import backend.art `
    --collect-data language_tags --collect-data csvw --collect-data segments `
    --hidden-import keyring.backends.Windows `
    --hidden-import pyttsx3.drivers.sapi5 --hidden-import comtypes.stream --hidden-import win32com.client.dynamic --hidden-import pythoncom --hidden-import backend.companion.platform.office_win `
    run_server.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

# Google's client library carries a description of every Google service (612 files, ~108 MB). Only the Gemini library
# uses that client, with a description of its own, so none of them is ever read.
$googleDocs = "dist\oculiz-backend\_internal\googleapiclient\discovery_cache\documents"
if (Test-Path $googleDocs) { Remove-Item -Recurse -Force $googleDocs }

Write-Host "`n== 2/3  Staging the backend folder for Tauri =="
Remove-Item -Recurse -Force "src-tauri\backend-bin" -ErrorAction SilentlyContinue
Copy-Item "dist\oculiz-backend" "src-tauri\backend-bin" -Recurse -Force
Write-Host "  -> src-tauri\backend-bin ($((Get-ChildItem src-tauri\backend-bin -Recurse -File).Count) files)"

Write-Host "`n== 3/3  Building the desktop app (cargo tauri build) =="
# Tauri copies resources into target\release but never deletes old ones:
# start from a clean copy so removed assets don't ship in the installer.
Remove-Item -Recurse -Force "$PSScriptRoot\src-tauri\target\release\frontend" -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$PSScriptRoot\src-tauri\target\release\backend-bin" -ErrorAction SilentlyContinue
& "$env:USERPROFILE\.cargo\bin\cargo.exe" tauri build
if ($LASTEXITCODE -ne 0) { throw "cargo tauri build failed" }

Write-Host "`nDone. Installer + raw exe are under src-tauri\target\release\bundle\ and src-tauri\target\release\"
