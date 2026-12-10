# UI executor: Windows checks for the desktop lane (UIX-D)

By hand, on a real Windows PC, with Chetan's OK for each run. Numbered from 70. The runner is
`backend/companion/autopilot/desktop/live_check.py`: the real platform layer (UI Automation), `act()` and the trust
gate, no model (each check is a fixed list of commands), a temporary data folder, no server. Every confirm card is
answered Cancel by the runner. It never answers a permission prompt and touches only the app under test.

    set OCULIZ_LIVE_CHECK=yes
    .venv\Scripts\python -m backend.companion.autopilot.desktop.live_check 70 --run-dir %TEMP%\uixd-70

The run folder must be inside the system temp folder (the runner refuses any other). The person at the computer steers through files there (whoever runs it creates them on request; nothing in the product reads them):
`carry_on` (the bar's Carry on), `stop` (the bar's Stop, or Esc), and `confirm` or `cancel` for a card shown (60 s without one is Cancel). The runner writes `events.jsonl` (the driver's
and the bar's events, codes only) and `result.json`.

**What these checks can't cover on a free port.** The Oculiz app's webviews and Tauri capabilities are fixed to
`127.0.0.1:7842`, and the shell's pipe accepts only the app's own token (T1, T2). A backend on another port can't
draw the overlay's bar or hear the shell's Esc, keys and clicks (F219). So the runner logs the bar's events instead
of drawing them, stops through the `stop` file instead of Esc, and pauses from the mouse only (cursor polling,
`signals.POLL_S` = 0.25 s); clicks run by UI Automation only (escalation's way 1). The bar's drawing, Esc through
the shell and the shell's click fallback are checked offline (tests/test_desktop_driver.py) and on the app later.

| # | Check | Set up | Pass when |
|---|---|---|---|
| 70 | Notepad task | Nothing open (the check opens Notepad through `open_app`, i.e. `platform/proc.py`), or an empty Notepad | A card asks to open Notepad (F233: `open_app` is gated in the autopilot profile); create the file `confirm` in the run folder within 60 s (no file: Cancel, and the check stops there). Notepad opens; the line `Hello from Oculiz (UIX-D check 70).` is typed into the empty document (set_value through UI Automation, through `act()` and the gate); the document's value holds it. Close Notepad without saving afterwards. |
| 71 | Settings task that stops before anything irreversible | Settings open on **System** | The driver clicks System, then Recovery; on **Reset this PC** the gate asks (irreversible) and the runner answers Cancel: result `declined`, nothing resets. |
| 72 | Stop (Esc's path) | An empty Notepad | While driving (a look every second), the `stop` file is created: the driver stops within a second and refuses the next step (`stopped`). |
| 73 | Mouse pause and carry on | An empty Notepad | Moving the mouse while driving pauses it (`why: mouse`); nothing runs while paused; the `carry_on` file resumes it. |
| 74 | A dialog mid-task | An empty Notepad | During the task the user opens Notepad's Open dialog (Ctrl+O; moving the mouse to do it pauses the driver, since keys aren't seen without the shell; then carry on): the dialog's controls are listed, and the next click on Notepad itself is refused as `unexpected_dialog` with no way tried. Close the dialog with Cancel yourself afterwards. |
| 75 | Screen brightness for real (F200) | A laptop screen (an external monitor has no WMI brightness) | The brightness is read first, set to 40, read back as 40, and restored to the original at the end even if a step fails. No brightness control: skipped with a note. |
| 76 | Esc and the bar on the real app (after integration, UIX-Z) | The Oculiz app running normally (its own backend on 7842), Autopilot on, a desktop task in Notepad | The overlay shows "Oculiz is driving Notepad" with Stop; clicking in Notepad or typing pauses it (Carry on appears) and Carry on resumes; Esc stops it and the bar goes; a step nothing changes is ringed with "I couldn't do this one. Click here and I'll carry on."; the shell's click fallback runs when UI Automation can't press. Not runnable before UIX-A and UIX-Z wire the desktop lane in (F219). |

## Results

Not run yet.
