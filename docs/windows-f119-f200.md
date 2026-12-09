# Windows: F119 and F200

## F119: COM could start a program without the guard seeing it (fixed)

**What the app does today.** Excel and Word on Windows are already started through `platform/proc.spawn` (the
program itself, with the user's file). COM is used only to reach a document that is already open, found in the
Running Object Table. No Office start went through COM.

**The gap.** The F113 guard looked at `subprocess`, `os`, `asyncio` and `pty`. A later
`Dispatch("Word.Application")` would have started Word with nothing to catch it.

**Now.**
- COM objects are made only in `platform/proc.py`: `com_object`, `com_instance` and `com_moniker`, each with a short
  list (Shell.Application, Microsoft.Update.AutoUpdate, CUIAutomation, MMDeviceEnumerator, the two WMI names).
- `com_running` wraps an object that is already running and refuses a name.
- Every COM call site goes through these.
- The guard (`tests/terminal_guard.py`) also flags COM creation calls, `ShellExecute*`, `CreateProcess*`, `WinExec`,
  and `.ShellExecute` / `.InvokeVerb` on a COM object (`InvokeVerb("Eject")` is let by).

**What the guard still can't see.** A method on an object already in hand that starts something under another name
(for example WMI's `Win32_Process.Create`), or a call built with `getattr`. Nothing in the tree does either today.

Tests: `tests/test_f119_com_starts.py`.

## F200: "what's connected" and screen brightness always failed on Windows (fixed)

On main before this branch. WMI objects are late bound and comtypes can't see their properties or methods as
attributes: `d.Name` and `m.CurrentBrightness` raise `NameError`, so both reads ended in "I couldn't check that" /
"I can't change this screen's brightness". The suite didn't notice because it replaces `_win_devices` with a fake.

**Now.** Values are read through `Properties_`, and brightness is set with `ExecMethod_`.

**Checked on a Windows 11 laptop.** The device list returns 60 entries and the brightness reads 100. Setting the
brightness was **not** run for real (the call's arguments build, and a fake that behaves like WMI covers it), so
"set brightness to 40" is worth one try by hand.

Tests: `tests/test_f200_wmi.py`.
