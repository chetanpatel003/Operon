#!/usr/bin/env bash
# Builds Oculiz for macOS (Apple Silicon) into Oculiz.app and a .dmg.
# The macOS counterpart of build_exe.ps1, from the same source:
#   1. Freeze the Python backend (backend/) into a folder with PyInstaller.
#   2. Stage it as the backend-bin resource the app starts.
#   3. Build the app with Tauri, sign it ad-hoc, and pack a .dmg.
#
# Runs on a Mac (or GitHub's macOS runners: .github/workflows/build-macos.yml).
# Prereqs on a Mac: Xcode Command Line Tools, Python 3.12, Rust (rustup), Node.
# OCULIZ_FOR_SHARING=1 ./build_mac.sh: ad-hoc signed, for a .dmg you give to someone else.
# Output: Oculiz_MacOS/dist/Oculiz_<version>_aarch64.dmg (SKIP_DMG=1: the .app only).
# This is the one build script (F53): ./build_mac.sh only calls it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.cargo/bin:$PATH"

VERSION="$(python3 -c 'import json;print(json.load(open("src-tauri/tauri.conf.json"))["version"])')"
ARCH="$(uname -m)"; [ "$ARCH" = "arm64" ] && ARCH="aarch64"
OUT="$ROOT/Oculiz_MacOS/dist"
echo "== Oculiz $VERSION for macOS ($ARCH) =="

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
  for c in python3.12 /opt/homebrew/opt/python@3.12/bin/python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1; then PYTHON="$c"; break; fi
  done
fi
[ -d .venv-mac ] || "$PYTHON" -m venv .venv-mac
# requirements.lock is made for Python 3.12 (T5); other versions may not install it.
if [ "$(.venv-mac/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])')" != "3.12" ]; then
  echo "Warning: .venv-mac is not Python 3.12; requirements.lock is made for 3.12." >&2
fi
.venv-mac/bin/pip install --upgrade pip --quiet
# Pinned, hash-checked versions (T5, F52); PyInstaller comes from the lock too.
.venv-mac/bin/pip install -r requirements.lock --quiet

echo
echo "== 1/3  Freezing the backend (PyInstaller, folder) =="
rm -rf build dist
.venv-mac/bin/python -m PyInstaller --onedir --noconfirm --name oculiz-backend \
  --collect-all anthropic --collect-all openai --collect-all google.generativeai \
  --collect-all sounddevice --collect-all faster_whisper \
  --collect-all kokoro_onnx --collect-all espeakng_loader --collect-all onnxruntime --collect-all phonemizer \
  --collect-all pptx --collect-all av \
  --collect-data language_tags --collect-data csvw --collect-data segments \
  --hidden-import keyring.backends.macOS \
  --hidden-import backend.studio_video --hidden-import backend.slides_render --hidden-import backend.site_render \
  --hidden-import backend.site_samples --hidden-import backend.art \
  --hidden-import backend.companion.macos --hidden-import backend.companion.ax \
  --hidden-import Quartz --hidden-import ApplicationServices --hidden-import AppKit --hidden-import Vision \
  --hidden-import AVFoundation \
  run_server.py

# Google's client library carries a description of every Google service (612 files, ~108 MB). Only the Gemini library
# uses that client, with a description of its own, so none of them is ever read (build_exe.ps1 drops them too).
find dist/oculiz-backend -type d -path "*googleapiclient/discovery_cache/documents" -prune -exec rm -rf {} +

echo
echo "== 2/3  Staging the backend and voice models =="
rm -rf src-tauri/backend-bin
cp -R dist/oculiz-backend src-tauri/backend-bin
mkdir -p voice_models
# Oculiz's natural voice (Kokoro, Apache-2.0). Public model files; skipped if offline.
KOKORO="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
[ -f voice_models/kokoro-v1.0.int8.onnx ] || curl -fsSL -o voice_models/kokoro-v1.0.int8.onnx "$KOKORO/kokoro-v1.0.int8.onnx" || echo "  (natural voice model not downloaded: the macOS voice is used)"
[ -f voice_models/voices-v1.0.bin ] || curl -fsSL -o voice_models/voices-v1.0.bin "$KOKORO/voices-v1.0.bin" || true
# Sign-in client credentials come from a secret on CI; a placeholder otherwise (build.rs).
if [ -n "${OCULIZ_CREDENTIALS_JSON:-}" ]; then printf '%s' "$OCULIZ_CREDENTIALS_JSON" > backend/oculiz_credentials.json; fi

echo
echo "== 3/3  Building Oculiz.app =="
rm -rf src-tauri/target/release/bundle/macos
npx --yes @tauri-apps/cli@2 build --bundles app
APP="src-tauri/target/release/bundle/macos/Oculiz.app"
[ -d "$APP" ] || { echo "Oculiz.app wasn't built"; exit 1; }

# Sign inside out: Apple Silicon won't start an unsigned app. With a stable
# local identity (scripts/make_dev_cert.sh) the app and its backend stay the
# same program across rebuilds, so macOS keeps "Always Allow" for the
# keychain and the Screen Recording / Microphone grants. Without one (e.g.
# CI) it's ad-hoc, as before. Not notarised either way (that needs an Apple
# Developer account), so testers open it once with right-click → Open (see
# Oculiz_MacOS/README.md).
# shellcheck source=../scripts/mac_signing_identity.sh
. "$ROOT/scripts/mac_signing_identity.sh"
IDENT="$(mac_signing_identity)"
find "$APP/Contents/Resources/backend-bin" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -111 \) -print0 \
  | xargs -0 -n 50 codesign --force --sign "$IDENT" --timestamp=none 2>/dev/null || true
# The backend reads the keychain, so it must carry the stable identity too.
codesign --force --sign "$IDENT" --timestamp=none "$APP/Contents/Resources/backend-bin/oculiz-backend"
codesign --force --deep --sign "$IDENT" --timestamp=none "$APP"
codesign --verify --deep --strict "$APP" && echo "  signed (${IDENT/#-/ad-hoc})"
if [ "$IDENT" = "-" ]; then
  echo "  NOTE: ad-hoc signed: macOS will re-ask for keychain, screen and mic access"
  echo "        after every rebuild. Run scripts/make_dev_cert.sh once to fix that."
fi

if [ "${SKIP_DMG:-0}" = "1" ]; then
  echo
  echo "Done: $APP (no .dmg: SKIP_DMG=1)"
  exit 0
fi

mkdir -p "$OUT"
DMG="$OUT/Oculiz_${VERSION}_${ARCH}.dmg"
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/If Oculiz won't open.txt" <<'TXT'
Oculiz isn't notarised yet, so macOS may refuse it the first time.

1. Drag Oculiz onto Applications.
2. Open Terminal and paste:  xattr -cr /Applications/Oculiz.app
3. Right-click Oculiz in Applications, then Open, then Open.

Still blocked? System Settings > Privacy & Security > scroll down > Open Anyway.
TXT
rm -f "$DMG"
# hdiutil sometimes reports "Resource busy" while macOS scans the new files: retry.
for attempt in 1 2 3 4 5 6; do
  if hdiutil create -volname "Oculiz" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null; then break; fi
  [ "$attempt" = 6 ] && { echo "hdiutil kept failing"; exit 1; }
  echo "  hdiutil busy, retrying ($attempt)..."; sleep $((attempt * 5))
done
rm -rf "$STAGE"
echo
echo "Done: $DMG ($(du -h "$DMG" | cut -f1))"
