# Oculiz for macOS

The full Oculiz app on a Mac, **including the companion**: hold **Control+O** to ask about your screen, the companion points at real buttons and walks you through tasks, and conversation mode keeps listening after each answer.

It's built from the same source as the Windows app (`backend/`, `frontend/`, `src-tauri/`). The Mac-specific parts are:

| Piece | Windows | macOS |
|---|---|---|
| Keys and clicks (Control+O, Esc, clicks during a walkthrough) | keyboard/mouse hooks (`src-tauri/src/companion.rs`) | Quartz event tap (`src-tauri/src/companion_mac.rs`) |
| Overlays on every display | layered windows | transparent always-on-top windows on every Space |
| Reading real buttons and menus | UI Automation (`backend/companion/uia.py`) | Accessibility API (`backend/companion/ax.py`) |
| Screens, windows, clipboard | Win32 (`backend/companion/displays.py`) | CoreGraphics + AppKit (`backend/companion/macos.py`) |

## Download and install (testers)

1. Open the latest **[release](https://github.com/chetanpatel003/Operon/releases)** and download the `.dmg`: `Oculiz_<version>_x86_64.dmg` runs on every Mac (Intel, and Apple Silicon through Rosetta); an `_aarch64` one, when present, is native for Apple Silicon.
2. Open the `.dmg` and drag **Oculiz** onto **Applications**.
3. The app isn't notarised by Apple yet, so the first time:
   - **Right-click Oculiz in Applications → Open → Open.**
   - If macOS only offers "Move to Bin": open **System Settings → Privacy & Security**, scroll down, click **Open Anyway** next to Oculiz.
   - Or in Terminal: `xattr -dr com.apple.quarantine /Applications/Oculiz.app`
   - Building a `.dmg` for someone else: `OCULIZ_FOR_SHARING=1 ./build_mac.sh` signs ad-hoc instead of with your own "Oculiz Dev" certificate, which other Macs don't trust. The `.dmg` also carries an "If Oculiz won't open" note.
4. When the companion switches on, macOS asks for two permissions. Allow both (**System Settings → Privacy & Security**):
   - **Accessibility**: lets the companion hear Control+O, see your clicks and point at real buttons.
   - **Screen Recording** (or **Screen & System Audio Recording**): lets it see your screen when you ask.
   - Then **quit and reopen Oculiz**; macOS applies these on the next start.
   - **Microphone** is asked the first time you talk.

Oculiz → Settings → Companion shows whether each permission is on, with buttons that open the right System Settings page.

> Each new test build is a "new app" to macOS (it's signed ad hoc, not with an Apple certificate), so after updating you may need to switch Oculiz off and on again in the Accessibility and Screen Recording lists.

## Shortcuts on a Mac

| Keys | What it does |
|---|---|
| Hold **Control+O** | Talk to the companion about your screen; release to send |
| Tap **Control+O** | Quick panel |
| Double-tap **Control** | Type a question instead |
| Hold **Control+Command** | Dictate into any app |
| **Esc** | Stop talking and clear the screen |

## Please report

Anything that lags, looks off, or doesn't respond: the Mac version is new, so screenshots of the companion on your screen are the most useful thing you can send. The app's logs are in `~/Library/Application Support/com.oculiz.app/` (`companion.log`, `oculiz-shell.log`).

## Building it yourself

GitHub builds it automatically on every push to `main` (`.github/workflows/build-macos.yml`) and attaches the `.dmg` to the release. To build on your own Mac:

```bash
xcode-select --install                      # once
curl https://sh.rustup.rs -sSf | sh -s -- -y # once (Rust)
brew install python@3.12 node                # once
bash Oculiz_MacOS/build_mac.sh
```

The `.dmg` lands in `Oculiz_MacOS/dist/`. Sign-in with Google needs the app's OAuth client file (`backend/oculiz_credentials.json`, not in git); on GitHub it comes from the `OCULIZ_CREDENTIALS_JSON` secret.
