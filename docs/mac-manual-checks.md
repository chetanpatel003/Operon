# Mac manual checks (phase 7.2)

These checks need a real Mac and the real app. No test runs them: tests and
the smoke check use a fake recipe runner and temp folders only. Run them
yourself in the Oculiz app (not a source backend started with the fake
brain: that one never changes settings).

Before you start:
- Note your current appearance (light or dark), volume and wallpaper, so
  you can put them back by hand if something fails.
- Make a demo folder with made-up files, e.g. `~/Desktop/Oculiz Demo` with
  three pictures, two PDFs, a `.dmg` and a text file. Don't use your real
  Downloads, Desktop or Documents files.
- **The first settings change asks for Automation.** macOS shows "Oculiz
  wants to control System Events" (dark mode, wallpaper). Choose **OK**
  yourself. If you chose Don't Allow before, turn it on in System Settings →
  Privacy & Security → Automation → Oculiz → System Events. Oculiz never
  answers this prompt for you.

## Settings recipes

Type each line into the companion's type box. "Undo that" goes right after
the change.

| # | Type | Passes if |
|---|---|---|
| M1 | turn on dark mode | The whole system turns dark (menu bar, Finder). It says it's done. |
| M2 | undo that | Back to light. |
| M3 | turn off dark mode (start from dark) | The system turns light. |
| M4 | undo that | Back to dark. Set it back to how you had it. |
| M5 | set the volume to 30 | The volume slider in Control Center sits at about 30%. |
| M6 | undo that | Back to the volume you had. |
| M7 | set the volume to 0, then undo that | Muted, then back. |
| M8 | set my wallpaper to ~/Desktop/Oculiz Demo/<a picture> | The folder card asks first (Allow once). The wallpaper changes on this Space. With more than one Space, it says "current Space only". |
| M9 | undo that | The old wallpaper is back on this Space. |
| M10 | turn on do not disturb | It says it can't (the system doesn't let apps) and changes nothing. |
| M11 | how do I turn on dark mode | Guide walks you through System Settings; nothing changes by itself. |

A settings check **fails** if a different setting changed, if the change
happened without your words asking for it, or if "undo that" doesn't put
the old value back.

## Always allow (grants)

| # | Do | Passes if |
|---|---|---|
| M12 | Type: tidy ~/Desktop/Oculiz Demo | The folder card asks; the plan card shows **Allow once / Always allow in Oculiz Demo / Cancel**. Choose **Always allow in Oculiz Demo**. Files are sorted into folders. |
| M13 | Put five more made-up files in the demo folder. Type the same tidy again. | No folder card and no plan card: a toast "Done: 5 changes in Oculiz Demo" with **Undo**. |
| M14 | Press **Undo** on the toast. | The five files are back where they were. |
| M15 | Settings → Companion → Permissions | The grant is listed for Oculiz Demo. Press **Remove**; it's gone. |
| M16 | Tidy again with more than 3 changes. | The folder card asks again, then the plan card (removing the grant also removed the folder approval it added). |

## Report

| # | Pass / Fail | What happened (on a fail) |
|---|---|---|
| M1–M4 | | |
| M5–M7 | | |
| M8–M9 | | |
| M10–M11 | | |
| M12–M14 | | |
| M15–M16 | | |
