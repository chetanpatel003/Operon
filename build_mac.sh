#!/usr/bin/env bash
# Builds Oculiz end-to-end into a macOS .app (and .dmg) — the macOS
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

# requirements.lock is made for Python 3.12 (T5); other versions may not install it.
if [ "$(.venv/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])')" != "3.12" ]; then
    echo "Warning: .venv is not Python 3.12; requirements.lock is made for 3.12." >&2
fi
# Pinned, hash-checked versions (T5); PyInstaller freezes from this venv.
.venv/bin/pip install -r requirements.lock --quiet

echo
echo "== 1/3  Freezing Python backend with PyInstaller =="
rm -rf build dist
# --collect-all pulls in each package's data files and native libs (e.g.
# sounddevice's bundled PortAudio, ctranslate2 for faster-whisper). The
# keyring backend must be named explicitly — it's loaded via entry points,
# which PyInstaller's static analysis can't see.
.venv/bin/pyinstaller --onefile --name oculiz-backend --noconfirm \
    --collect-all anthropic --collect-all openai --collect-all google.generativeai \
    --collect-all sounddevice --collect-all faster_whisper \
    --hidden-import keyring.backends.macOS \
    --specpath build \
    run_server.py

echo
echo "== 2/3  Staging sidecar binary for Tauri =="
triple="$(rustc --print host-tuple)"
mkdir -p src-tauri/binaries
cp dist/oculiz-backend "src-tauri/binaries/oculiz-backend-$triple"
chmod +x "src-tauri/binaries/oculiz-backend-$triple"
echo "  -> src-tauri/binaries/oculiz-backend-$triple"

echo
echo "== 3/3  Building the desktop app (cargo tauri build) =="
# Sign with a stable local identity when one exists (scripts/make_dev_cert.sh
# creates it). Ad-hoc signing changes the app's identity on every rebuild,
# which makes macOS forget Screen Recording / Microphone grants each time.
# APPLE_SIGNING_IDENTITY is what tauri-bundler reads; an explicit value in
# the environment always wins.
# shellcheck source=scripts/mac_signing_identity.sh
. scripts/mac_signing_identity.sh
IDENT="$(mac_signing_identity)"
if [ "$IDENT" != "-" ]; then
    export APPLE_SIGNING_IDENTITY="$IDENT"
else
    echo "  NOTE: no \"Oculiz Dev\" signing identity — building ad-hoc signed."
    echo "        macOS will re-ask for keychain, screen and mic access after every"
    echo "        rebuild; run scripts/make_dev_cert.sh once to fix that."
fi
[ -n "${APPLE_SIGNING_IDENTITY:-}" ] && echo "  signing identity: $APPLE_SIGNING_IDENTITY"
# --bundles overrides tauri.conf.json's Windows-only "nsis" target list, so
# that file stays valid for build_exe.ps1.
(cd src-tauri && cargo tauri build --bundles app)

APP="src-tauri/target/release/bundle/macos/Oculiz.app"
VERSION="$(.venv/bin/python -c 'import json;print(json.load(open("src-tauri/tauri.conf.json"))["version"])')"
ARCH="${triple%%-*}"
DMG_DIR="src-tauri/target/release/bundle/dmg"
DMG="$DMG_DIR/Oculiz_${VERSION}_${ARCH}.dmg"

if [ "${SKIP_DMG:-0}" != "1" ]; then
    echo
    echo "== 3b   Packaging the .dmg =="
    # Tauri's bundled create-dmg script styles the Finder window via
    # AppleScript and intermittently dies with "Can't get disk (-1728)" —
    # a race inside Finder, not anything in this project. Retry a few
    # times; if Finder still won't cooperate, fall back to a plain hdiutil
    # image with identical contents (app + Applications link), just without
    # the icon layout.
    #
    # Always ask for "app,dmg" together, never "dmg" alone: a dmg-only
    # bundle treats the .app as an intermediate and deletes it afterwards.
    # The app step above already compiled everything, so this is seconds.
    built=0
    for attempt in 1 2 3; do
        if (cd src-tauri && cargo tauri build --bundles app,dmg); then built=1; break; fi
        echo "  dmg attempt $attempt failed (Finder race) — retrying..."
        sleep 2
    done
    if [ "$built" != "1" ]; then
        echo "  styled dmg failed 3x; building a plain dmg with hdiutil instead"
        staging="$(mktemp -d)"
        cp -R "$APP" "$staging/"
        ln -s /Applications "$staging/Applications"
        mkdir -p "$DMG_DIR"
        rm -f "$DMG"
        hdiutil create -volname Oculiz -srcfolder "$staging" -ov -format UDZO -quiet "$DMG"
        rm -rf "$staging"
    fi
    echo "  -> $DMG"
fi

echo
echo "Done."
echo "  App: $APP"
[ -f "$DMG" ] && echo "  DMG: $DMG"
