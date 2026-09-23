# Builds Oculiz end-to-end into a Windows installer:
#   1. Freeze the Python backend (backend/) into a standalone exe via PyInstaller.
#   2. Stage it as the Tauri sidecar (with the target-triple suffix Tauri expects).
#   3. Run `cargo tauri build` to produce the NSIS installer + raw .exe.
#
# Run this after ANY change to backend/ or frontend/ — the sidecar exe and
# bundled frontend are snapshotted at build time, not read live.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Make sure Rust/Cargo (installed via rustup, GNU toolchain — no MSVC/admin
# rights required) and WinLibs' MinGW are on PATH for this process.
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
            [System.Environment]::GetEnvironmentVariable("Path", "User")

if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
}
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller --quiet

Write-Host "`n== 1/3  Freezing Python backend with PyInstaller =="
Remove-Item build, dist, "oculiz-backend.spec" -Recurse -Force -ErrorAction SilentlyContinue
# `python -m PyInstaller`, not the .venv\Scripts\pyinstaller.exe wrapper: that
# wrapper exe was found to exit 1 with zero output on this machine (even
# --version fails silently) while the module invocation works fine — some
# local issue with the generated entry-point exe, not a PyInstaller bug.
& ".venv\Scripts\python.exe" -m PyInstaller --onefile --name oculiz-backend `
    --collect-all anthropic --collect-all openai --collect-all google.generativeai `
    --collect-all sounddevice --collect-all faster_whisper --collect-all pyttsx3 `
    --hidden-import keyring.backends.Windows `
    --hidden-import pyttsx3.drivers.sapi5 --hidden-import comtypes.stream `
    run_server.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

Write-Host "`n== 2/3  Staging sidecar binary for Tauri =="
$triple = (& "$env:USERPROFILE\.cargo\bin\rustc.exe" --print host-tuple).Trim()
New-Item -ItemType Directory -Force -Path "src-tauri\binaries" | Out-Null
Copy-Item "dist\oculiz-backend.exe" "src-tauri\binaries\oculiz-backend-$triple.exe" -Force
Write-Host "  -> src-tauri\binaries\oculiz-backend-$triple.exe"

Write-Host "`n== 3/3  Building the desktop app (cargo tauri build) =="
& "$env:USERPROFILE\.cargo\bin\cargo.exe" tauri build
if ($LASTEXITCODE -ne 0) { throw "cargo tauri build failed" }

Write-Host "`nDone. Installer + raw exe are under src-tauri\target\release\bundle\ and src-tauri\target\release\"
