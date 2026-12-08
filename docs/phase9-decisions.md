# Phase 9: decisions taken unattended

Each is the safest choice that keeps the prompt's safety rules. Change any of
them and the tests named in the plan say what moves.

## Setup

- **D1. Own virtualenv.** The worktree's `.venv` and `voice_models` are
  symlinks into `~/Desktop/Operon`. The first baseline run used that `.venv`
  before this was noticed. Everything after uses a virtualenv built from
  `requirements.lock` in the session's scratch folder; it gave the same counts
  (3119 passed, 97 skipped). `voice_models` is left as it is: the voice code
  still checks whether the files there exist. Neither symlink is committed.

## Engine changes (the prompt asked to be told first; nobody could be asked)

- **D2.** Small engine changes were unavoidable and are the only ones: a
  countdown after Confirm (P6), progress and Stop for a running step (F84),
  one allowed `diskutil` form (P8), and unattended runs (P10). No tier, gate
  row or never-run rule is loosened for the model.
- **D3. Never-run list unchanged for the model.** `shutdown`,
  `restart-computer`, `softwareupdate`, `netsh`, `networksetup`, `schtasks`,
  `launchctl`, `osascript` stay tier 4 as typed commands. The new features are
  reached through `oculiz …` commands, which code turns into fixed argument
  lists. The one exception is exactly `diskutil eject <name>`, as the prompt says.

## Platform choices

- **D4. No new Python dependency.** Where Windows would need one (WinRT radios
  for Bluetooth and Wi-Fi, Night light), Oculiz says so and opens the settings
  page instead.
- **D5. macOS brightness, Bluetooth, Night Shift and lock** have no public
  command, so they use Apple's private frameworks through ctypes/objc. When a
  call isn't there or fails, Oculiz says it couldn't; it never claims success.
- **D6. macOS restart, shut down and sign out** ask System Events (a fixed
  AppleScript, like the dark-mode recipe), so apps can still stop it to save
  work. macOS asks once for Automation permission. Windows uses
  `shutdown /r|/s|/l` without `/f`.
- **D7. Windows media keys** are sent as an app command message, not as
  synthetic input (that stays in the Rust shell).
- **D8. Disk encryption on Windows** tries `manage-bde`, then the shell's own
  BitLocker property. `Get-BitLockerVolume` isn't run: it needs PowerShell
  (a shell) and administrator rights.

## Behaviour

- **D9. Pausing an automation asks too** (the prompt: "creating, changing or
  deleting is tier 3").
- **D10. Moving between two folders unattended** (Downloads to
  Documents/Invoices) needs Always allow on both. Interactive grant rules are
  unchanged.
- **D11. Automations are made by code, not by the model**: the trigger and
  action are parsed from the words, so a run never calls a model.
- **D12. `download` moves from the Apps pack to the Internet pack**, so its
  switch is the one under Internet.

## Found while fixing F86

- **D13.** On macOS the eval's temp home sits behind the `/var` link, so F86
  let the whole home be approved there, which hid a second problem: when the
  targets of one request share only the home, the engine asked for one folder
  and then said "I won't touch X" about the others without asking. It now asks
  once for each folder. The phase 7 eval's fixture gained the `~/Public`
  folder every real Mac home has.

## Found while building

- **D14. Words about an automation give no permission over files.** "Delete
  the friday automation" can't be used to trash files, and Review asks before
  every move.
- **D15. A screenshot and an eject** run without a card only when the user's
  own words asked; a model that adds one on its own gets a card.
- **D16. The progress card lives in `confirm-card.js`**, not a separate file.
- **D17. `netsh wlan show interfaces`** is the one use of `netsh`, run by code
  to read the Wi-Fi name on Windows. Typed `netsh` stays refused.
- **D18. Review offers no separate card of its own**: it uses the phase 7 plan
  card, which can offer Always allow.

## After review

- **D19. A run is held to what the creation card showed**: the kind-to-folder
  map is saved with the automation, and a folder that has become a link stops
  the run. An automation with no saved map moves nothing.
- **D20. A pause, delete or switch-off is checked before each file** of an
  unattended run.
