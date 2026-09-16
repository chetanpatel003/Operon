#!/usr/bin/env bash
# Builds Operon end-to-end into a macOS .app (and .dmg) — the macOS
# equivalent of build_exe.ps1:
#   1. Freeze the Python backend (backend/) into a standalone binary via PyInstaller.
#   2. Stage it as the Tauri sidecar (with the target-triple suffix Tauri expects).
#   3. Run `cargo tauri build` to produce the .app bundle + .dmg.
#
# Run this after ANY change to backend/ or frontend/ — the sidecar binary and
# bundled frontend are snapshotted at build time, not read live.
#
# Prereqs: Xcode Command Line Tools, rustup (stable), tauri-cli 2.x on PATH
# (cargo install tauri-cli --version "^2", or the prebuilt cargo-tauri binary
# from the tauri releases page dropped into ~/.cargo/bin).
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
    for candidate in /opt/homebrew/opt/python@3.12/bin/python3.12 python3.12 python3.11 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then PYTHON="$candidate"; break; fi
    done
fi

if [ ! -d .venv ]; then
    echo "Creating Python virtual environment with $PYTHON..."
    "$PYTHON" -m venv .venv
fi
.venv/bin/pip install -r requirements-dev.txt --quiet

echo
echo "== 1/3  Freezing Python backend with PyInstaller =="
rm -rf build dist
# --collect-all pulls in each package's data files and native libs (e.g.
# sounddevice's bundled PortAudio, ctranslate2 for faster-whisper). The
# keyring backend must be named explicitly — it's loaded via entry points,
# which PyInstaller's static analysis can't see.
.venv/bin/pyinstaller --onefile --name operon-backend --noconfirm \
    --collect-all anthropic --collect-all openai --collect-all google.generativeai \
    --collect-all sounddevice --collect-all faster_whisper \
    --hidden-import keyring.backends.macOS \
    --specpath build \
    run_server.py

echo
echo "== 2/3  Staging sidecar binary for Tauri =="
triple="$(rustc --print host-tuple)"
mkdir -p src-tauri/binaries
cp dist/operon-backend "src-tauri/binaries/operon-backend-$triple"
chmod +x "src-tauri/binaries/operon-backend-$triple"
echo "  -> src-tauri/binaries/operon-backend-$triple"

echo
echo "== 3/3  Building the desktop app (cargo tauri build) =="
# --bundles overrides tauri.conf.json's Windows-only "nsis" target list, so
# that file stays valid for build_exe.ps1.
BUNDLES="${BUNDLES:-app,dmg}"
(cd src-tauri && cargo tauri build --bundles "$BUNDLES")

echo
echo "Done. Output under src-tauri/target/release/bundle/macos/ (and dmg/)."
