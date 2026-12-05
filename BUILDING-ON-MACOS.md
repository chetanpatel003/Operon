# Running and building on macOS

Oculiz runs on macOS (Apple Silicon verified; Intel should work with the
`x86_64-apple-darwin` sidecar triple). The Windows build (`run.ps1`,
`build_exe.ps1`, `oculiz-backend.spec`) is untouched — the macOS path lives
alongside it.

## Run from source (dev, in your browser)

```bash
./run.sh
```

First run creates `.venv` (Homebrew Python 3.12 preferred — see note below),
installs `requirements.txt`, and opens http://127.0.0.1:7842. Everything
works here except the Tauri-only pieces (native window, global hotkey,
overlay + quick panel).

The local API needs a launch token. `run.sh` makes one, opens the browser
with it in the URL fragment (`#token=…`; a fragment never reaches the
server), and has the backend write it to
`~/Library/Application Support/com.oculiz.app/api-token` (user-only). To use
the desktop app on this backend, start it with
`OCULIZ_EXTERNAL_BACKEND=1 /Applications/Oculiz.app/Contents/MacOS/oculiz`:
it reads the token from that file. A browser tab opened without the
fragment gets "missing or wrong token": open the address `run.sh` printed.

macOS will ask for **Microphone** (voice) and **Screen Recording** (screen
capture / live share) permission for your terminal app the first time each
is used. Grant them in System Settings → Privacy & Security if you dismissed
the prompt.

## Build the desktop app (.app + .dmg)

Prereqs (one-time):

```bash
xcode-select --install                         # if not already present
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
# tauri-cli: either compile it (slow) …
cargo install tauri-cli --version "^2"
# … or drop the prebuilt `cargo-tauri` from
# https://github.com/tauri-apps/tauri/releases (tauri-cli-v2.x, *-apple-darwin.zip)
# into ~/.cargo/bin.
```

Then:

```bash
./build_mac.sh
```

This freezes the backend with PyInstaller (`--onefile`), stages it as
`src-tauri/binaries/oculiz-backend-<triple>`, and runs
`cargo tauri build --bundles app,dmg`. Output:

- App: `src-tauri/target/release/bundle/macos/Oculiz.app`
- DMG: `src-tauri/target/release/bundle/dmg/Oculiz_0.1.0_aarch64.dmg`

Rebuild after any change to `backend/` or `frontend/` — both are snapshotted
into the bundle at build time.

The DMG step uses Tauri's `create-dmg`, which styles the Finder window via
AppleScript and intermittently fails with "Can't get disk (-1728)".
`build_mac.sh` retries it up to 3× and then falls back to a plain `hdiutil`
image (same contents, no icon layout). `SKIP_DMG=1 ./build_mac.sh` builds
only the `.app`.

## Signing, and why the Screen Recording prompt kept coming back

Run this once per Mac before building:

```bash
./scripts/make_dev_cert.sh      # creates + trusts a local "Oculiz Dev" cert
tccutil reset ScreenCapture com.oculiz.app   # clear the stale ad-hoc grant
tccutil reset Microphone com.oculiz.app
```

An ad-hoc-signed app's identity is the hash of its exact binary
(`codesign -d -r- Oculiz.app` → `cdhash H"…"`). macOS keys privacy grants
(Screen Recording, Microphone) on that identity, so every rebuild is a
"new" app: System Settings still shows Oculiz as allowed, but the running
binary no longer matches the stored grant, and the "would like to record
this computer's screen" prompt returns. With the local certificate the
identity becomes `certificate leaf = H"…"`, identical across rebuilds, and
`build_mac.sh` uses it automatically (or set `APPLE_SIGNING_IDENTITY`).

After granting Screen Recording, macOS requires the app to be relaunched
before it takes effect — that's macOS, not Oculiz. The "would like to
record this computer's screen" alert can't grant anything itself: it
reappears on every launch until the toggle is on in System Settings →
Privacy & Security → Screen & System Audio Recording. Oculiz checks the
grant up front (`screen.capture_permitted()`, CoreGraphics preflight) and
refuses to start a live session with a clear message instead of capturing
a wallpaper-only image — which is what `screencapture` silently returns
without the permission.

**Keychain prompt** ("oculiz-backend wants to access key oculiz"): API
keys live in the login keychain. An item created under a different process
identity — the dev server's Python, or a build before the stable cert —
asks for access the first time the app reads it; that dialog needs your
login password typed in, then **Always Allow**, and it never asks again for
that item. `backend/config.py` reads each key from the keychain at most once
per run, so a Deny costs one dialog per launch, not one per request.

`bundle.macOS.hardenedRuntime` is `false` in `tauri.conf.json`: with a real
signing identity Tauri would otherwise sign with `--options runtime`, whose
library validation refuses the unsigned `.dylib`s PyInstaller unpacks at
runtime. Hardened runtime is only required for notarization.

This is still not an Apple Developer ID: on another Mac, Gatekeeper needs
right-click → Open the first time. Notarization would need a paid Apple
Developer account.

## Python version

`faster-whisper` depends on `ctranslate2`, whose wheels lag the newest
CPython. `run.sh` / `build_mac.sh` prefer `/opt/homebrew/opt/python@3.12`
(`brew install python@3.12`); override with `PYTHON=/path/to/python ./run.sh`.

## Ollama on small-memory Macs

Oculiz picks whichever Ollama model is first in `ollama list`. A model
larger than your RAM (e.g. an 18 GB model on an 8 GB machine) will make
Ollama thrash for minutes and never answer — pull something that fits
(`ollama pull qwen2.5:1.5b` is ~1 GB and answers in about a second) and
remove the oversized one.

## What differs from Windows in the code

- `backend/voice/tts.py` — macOS uses the built-in `/usr/bin/say` (one
  subprocess per sentence; `say -v ?` for the voice list; `interrupt()`
  kills the process). Windows keeps the pyttsx3/SAPI5 COM path. Chosen at
  import time on `sys.platform`. `-v` is always passed: with no explicit
  system-voice preference, `say`'s default resolves non-deterministically
  (measured alternating between Alex and another voice call to call), which
  made one reply come out in two voices. Unset preference → Samantha if
  installed, else Alex, else the first en_US voice.
- `backend/live.py` — the live-share keyframe label (frontmost app name)
  comes from `lsappinfo` on macOS, which needs no Accessibility permission;
  Windows keeps the `user32` FFI path.
- `src-tauri/src/main.rs` — sidecar cleanup lives in `stop_sidecar()` and
  runs on both the main window's close button and `RunEvent::Exit` (⌘Q).
  On non-Windows it's `pkill -9 -x oculiz-backend`: the onefile bootloader's
  re-exec'd child outlives a plain `.kill()` on every platform, and a
  graceful SIGTERM kept port 7842 bound for several seconds — long enough
  for an immediate relaunch to hit the single-instance guard and exit
  silently. Everything else that was Windows-only (`focus_existing_window`,
  `taskkill`) was already `#[cfg(windows)]`-gated.
- `src-tauri/Info.plist` — `NSMicrophoneUsageDescription`; macOS refuses mic
  access to a bundle without it.
- `requirements.txt` — `pyttsx3` is now `sys_platform == "win32"` only;
  `Pillow` (used by `screen.py`/`live.py`) is declared explicitly.
- Tests: `.venv/bin/python -m pytest tests/` covers the macOS TTS and
  window-title branches (a couple of them are audible — they speak).
