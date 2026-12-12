# Windows demo tasks: try each once, report pass or fail

These are the Windows versions of the tasks that passed live on the Mac (6 Dec
2026): seven Guide tasks and five Files tasks. Nobody has run them on Windows
yet, so every result is new information. Try each task **once**, the way it's
written, and fill in the table at the end.

## Before you start

- Install the current Oculiz build and sign in (Settings → Account). v1 runs
  on Oculiz AI only; there are no keys to add.
- Use made-up content only. The Files tasks work in a demo folder the script
  below creates, never in your real Downloads, Desktop or Documents.
- Ask by typing: double-tap **Ctrl** and type the words exactly as written.
  (Or hold **Ctrl+O**, say them, and let go.)
- When Oculiz rings a control and says what to click, click it yourself. Let it
  finish each step before you click.
- **Esc** stops a walkthrough. A task that needs Esc counts as a fail.

## Guide tasks

| # | Set up first | Type exactly | Passes if |
|---|---|---|---|
| G1 | Open **Settings → Personalization** (light mode on). | walk me through switching to dark mode | It rings **Colors**, then the **Choose your mode** box, then **Dark**, one step at a time, and Windows ends up dark. |
| G2 | Same, with dark mode on. | walk me through switching to light mode | Same route, ending on **Light**. |
| G3 | Open **Settings → Personalization**. | walk me through changing the accent colour to purple | It rings **Colors**, sets **Accent color** to **Manual** if needed, then a purple swatch, and the accent colour turns purple. |
| G4 | Open **Settings → Personalization** (light mode on). | walk me through switching to dark mode with a red accent colour | Both happen: Dark mode and a red accent swatch, each step ringed. |
| G5 | **Microsoft Edge** open and in front, any page. | how do I open a new tab | It rings the **+ (New tab)** button next to the tabs (saying Ctrl+T as well is fine). |
| G6 | A **File Explorer** window open and in front. | walk me through opening a new File Explorer window | It rings **…** (See more) then **New window**, or tells you Ctrl+N. A new window opens. |
| G7 | A **File Explorer** window open and in front, file extensions hidden. | how do I show file extensions | Windows 11: **View → Show → File name extensions**. Windows 10: the **View** tab, then the **File name extensions** box. Extensions show afterwards. |

A Guide task **fails** if Oculiz rings the wrong control at any step, stops
before the result, says something wrong, or takes more than about 20 s to say
its first line. Write down which one happened.

## Files tasks

### Set up the demo folder (before each Files task)

Run this in **PowerShell** (not as administrator). It removes and re-creates
`Oculiz Demo` in your user folder each time; it only deletes a folder it made
itself (the `.oculiz-demo` marker file).

```powershell
$d = Join-Path $HOME "Oculiz Demo"
if (Test-Path $d) {
  if (-not (Test-Path (Join-Path $d ".oculiz-demo"))) { throw "$d exists and isn't the demo folder; rename it first" }
  Remove-Item -Recurse -Force $d
}
New-Item -ItemType Directory -Path $d | Out-Null
New-Item -ItemType File -Path (Join-Path $d ".oculiz-demo") | Out-Null
$files = @{
  "invoice-2026-11.pdf" = 5;  "invoice-2026-10.pdf" = 40; "manual.pdf" = 100
  "IMG_0001.jpg" = 3; "IMG_0002.jpg" = 3; "holiday.png" = 20
  "Screenshot 2026-12-01 093000.png" = 5
  "setup-app.exe" = 12; "Installer.msi" = 30; "notes.txt" = 2
}
foreach ($name in $files.Keys) {
  $p = Join-Path $d $name
  Set-Content -Path $p -Value "made-up $name"
  (Get-Item $p).LastWriteTime = (Get-Date).AddDays(-$files[$name])
}
Get-ChildItem $d | Format-Table Name, LastWriteTime
"Your demo folder: $d"
```

The first time Oculiz works in the folder, a card asks whether to let it.
Choose **Allow once**.

In each task, replace `YOU` with your Windows user name: the script's last
line prints the full path, so you can copy it. Quotes around the path are
fine too. F6 checks "this folder" (F54: Oculiz reads File Explorer's front
window, read only).

| # | Type exactly | Passes if |
|---|---|---|
| F1 | what's in C:\Users\YOU\Oculiz Demo | It says what's there (images, a screenshot, three PDFs, two installers, a note) and changes nothing. |
| F2 | find the PDF from last week in C:\Users\YOU\Oculiz Demo | It names **invoice-2026-11.pdf** and changes nothing. |
| F3 | move my invoices in C:\Users\YOU\Oculiz Demo into a folder called Invoices | `Oculiz Demo\Invoices` has both invoice PDFs; nothing else moved. |
| F4 | delete the installers in C:\Users\YOU\Oculiz Demo | **setup-app.exe** and **Installer.msi** are gone from the folder (they go to Oculiz's own trash, not the Recycle Bin). Then type **undo that**: both come back. |
| F5 | copy the invoices in C:\Users\YOU\Oculiz Demo to a Backup folder | `Oculiz Demo\Backup` has copies of both invoice PDFs; the originals are still there. |
| F6 | Open `Oculiz Demo` in File Explorer and click its window, then type: what's in this folder | It lists Oculiz Demo's files (not another folder's) and changes nothing. Then open **This PC** in that window and ask again: it asks "Which folder?". With two tabs on different folders it also asks. |

A Files task **fails** if anything other than what's listed changed, it worked
outside `Oculiz Demo`, or it acted without the folder card. In F4, also check
it didn't empty anything for good: "delete" only moves files to Oculiz's
trash, and emptying that always asks first.

## Previous track (Part F, fix/media-previous)

1. Play two songs in Spotify or the Media Player, with that window in front.
2. Type: `previous track` (then `go back a song`).
3. Passes if the player goes back a track each time and Oculiz says "Back to the previous track.". It sends the
   system's previous-track command to the window in front.

## Settings and Always allow (phase 7.2)

Note your current light/dark mode, volume and wallpaper first, so you can
put them back by hand. Type each line into the type box.

| # | Type or do | Passes if |
|---|---|---|
| S1 | turn on dark mode | Windows and apps turn dark (Settings → Personalization → Colors shows Dark). |
| S2 | undo that | Back to how it was. |
| S3 | turn off dark mode (start from dark) | Light; then **undo that** makes it dark again. |
| S4 | set the volume to 30 | The volume flyout shows 30. |
| S5 | undo that | Back to your volume. |
| S6 | set my wallpaper to C:\Users\YOU\Oculiz Demo\<a .jpg> | The folder card asks first (Allow once); the wallpaper changes. |
| S7 | undo that | The old wallpaper is back. |
| S8 | turn on do not disturb | It says it can't and changes nothing. |
| S9 | tidy C:\Users\YOU\Oculiz Demo, choose **Always allow in Oculiz Demo** on the plan card | Files are sorted into folders. |
| S10 | Copy 5 more files into Oculiz Demo, then the same tidy | No card: a toast "Done: 5 changes in Oculiz Demo" with **Undo**; press it and they're back. |
| S11 | Settings → Companion → Permissions | The grant is listed; **Remove** takes it away. |

## Video script (phase 7.4)

Record on a **separate local Windows account made only for the video** (for
example "Demo"), never on your own: these requests name Downloads and Pictures,
the real ones of whoever is signed in. Sign that account in to Oculiz, use
made-up files only, and do every step in this order. Ask by typing (double-tap
**Ctrl**) so the words on screen are exact; say them as you type if you narrate.

### Set up (once, in the Demo account, PowerShell, not as administrator)

The script finds Downloads and Pictures where Windows really keeps them
(OneDrive too), and refuses to run if either already holds anything it didn't
make.

```powershell
$dl  = (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path
$pic = [Environment]::GetFolderPath('MyPictures')
$goa = Join-Path $pic "Goa"
foreach ($f in @($dl, $goa)) {
  if ((Test-Path $f) -and (Get-ChildItem -Force $f | Where-Object Name -ne ".oculiz-demo")) {
    if (-not (Test-Path (Join-Path $f ".oculiz-demo"))) { throw "$f isn't empty: use the Demo account" }
  }
}
function Fresh($dir, $files) {
  if (Test-Path $dir) { Get-ChildItem -Force $dir | Remove-Item -Recurse -Force }
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  New-Item -ItemType File -Force -Path (Join-Path $dir ".oculiz-demo") | Out-Null
  foreach ($n in $files.Keys) {
    $p = Join-Path $dir $n; Set-Content -Path $p -Value "made-up $n"
    (Get-Item $p).LastWriteTime = (Get-Date).AddDays(-$files[$n])
  }
}
Fresh $dl @{ "invoice-2026-11.pdf" = 5; "invoice-2026-10.pdf" = 40; "manual.pdf" = 100;
             "IMG_0001.jpg" = 3; "IMG_0002.jpg" = 3; "holiday.png" = 20;
             "Screenshot 2026-12-01 093000.png" = 5; "setup-app.exe" = 12;
             "Installer.msi" = 30; "notes.txt" = 2 }
Fresh $goa @{ "IMG_2001.jpg" = 30; "IMG_2002.jpg" = 29; "IMG_2003.jpg" = 28 }
"Downloads: $dl"; "Goa: $goa"
```

Run it again to reset everything before a retake. Before step 5, note the
light/dark mode so you can put it back by hand. Keep `tests/fixtures/test-form.html`
from the repo on the Demo account's desktop for step 6.

### The script

**1. What's in my Downloads**
- Setup: Downloads as the script left it; File Explorer open on Downloads beside Oculiz.
- Type: `what's in my Downloads`
- Should appear: the folder card the first time; choose **Allow once**. Then one
  short answer grouped by kind (3 PDFs, images, a screenshot, 2 installers, a
  note) within a few seconds. Nothing changes in Explorer.
- Fallback: no answer in about 20 s, or a different folder named: stop, re-run
  the setup and retake once. If it fails twice, cut this step and start the video at step 2.

**2. Tidy my Downloads by type → plan card → Always allow**
- Setup: right after step 1, Explorer still showing Downloads.
- Type: `tidy my Downloads by type`
- Should appear: one plan card within about 3 s, with lines written by Oculiz
  such as "3 images → Downloads\Images" and "2 installers → Downloads\Installers",
  and the buttons **Confirm**, **Cancel** and **Always allow in Downloads**. Press
  **Always allow in Downloads**. The files move into the folders in Explorer.
- Fallback: no plan card (it acted on 3 changes or fewer): re-run the setup and
  retake. Wrong folders, or anything moved out of Downloads: say **undo that**,
  check everything is back, re-run the setup and retake.

**3. Five new files → tidy again → only the toast → undo that**
- Setup: copy 5 new files into Downloads, e.g. in PowerShell:
  `1..3 | % { Set-Content "$dl\IMG_10$_.jpg" "made-up" }; Set-Content "$dl\invoice-2026-12.pdf" "made-up"; Set-Content "$dl\readme.txt" "made-up"`
  (`$dl` from the setup; open a new window: run the first line of the setup again).
- Type: `tidy my Downloads by type`
- Should appear: **no card**. The 5 files move, and a toast says "Done: 5
  changes in Downloads" with **Undo**. Then type: `undo that`. The 5 files go
  back to the top of Downloads; the step 2 folders stay.
- Note: use 5 files, not 3. A tidy of 3 changes or fewer shows no card and is in
  the task's scope anyway, so the grant (and its toast) never comes into it.
- Fallback: a plan card appears (the grant wasn't saved): press **Confirm**, then
  check Settings → Companion → Permissions; retake from step 2 after a reset.
  Undo leaves a file behind: the toast's **Undo** button does the same.

**4. Rename the Goa photos**
- Setup: Explorer open on Pictures\Goa (3 photos).
- Type: `rename the photos in Pictures/Goa to goa-001, goa-002 and so on`
- Should appear: the folder card (**Allow once**), then the three files renamed
  goa-001.jpg, goa-002.jpg, goa-003.jpg in Explorer. No plan card
  (3 changes).
- Fallback: it asks "Which folder?" (Pictures is in OneDrive and wasn't found):
  type the full path the setup printed instead, e.g. `rename the photos in
  C:\Users\Demo\OneDrive\Pictures\Goa to goa-001, goa-002 and so on`.

**5. Dark mode → undo (only if S1–S11 passed on this PC)**
- Setup: light mode on; Settings closed.
- Type: `turn on dark mode`, wait for Windows to turn dark, then `undo that`.
- Should appear: Windows and apps go dark within a couple of seconds, a spoken
  "done"; after **undo that**, light again.
- Fallback: nothing changes, or it explains how instead of doing it: skip this
  step in the video (it failed live once without the F77 fix); put the mode back by hand.

**6. Guide: fill in a form in Edge**
- Setup: open `test-form.html` in **Microsoft Edge**, in front, the form fully
  visible, fields empty.
- Type: `walk me through putting my name Sam Demo and my email sam@example.com in this form`
- Should appear: a plan, then a ring on **Full name** with a short line; type
  `Sam Demo` yourself; then a ring on **Email**; type `sam@example.com`; then it
  says it's done. It never rings Submit.
- Fallback: a ring in the wrong place (not on the field it names): press **Esc**,
  reload the page and retake once. If it rings wrong again, drop this step and
  note it in the report (ring placement on Windows is still being checked).

**7. Query: explain what a PDF is (only after F73 is fixed)**
- Setup: any app in front.
- Type: `explain what a PDF is`
- Should appear: an answer card that streams in line by line, a short spoken
  answer, the label "Oculiz AI" and no model names or "Route to…" chips (F74).
- Fallback: the card fills in all at once or stays empty until the end (F73 not
  fixed yet): leave this step out of the video.

## Report

Copy this, fill it in and send it back. For a fail, one line on what
happened is enough (and a screenshot if you can).

| # | Windows 10 or 11 | Pass / Fail | What happened (on a fail) |
|---|---|---|---|
| G1 | | | |
| G2 | | | |
| G3 | | | |
| G4 | | | |
| G5 | | | |
| G6 | | | |
| G7 | | | |
| F1 | | | |
| F2 | | | |
| F3 | | | |
| F4 | | | |
| F5 | | | |
| F6 | | | |
| S1–S3 | | | |
| S4–S5 | | | |
| S6–S7 | | | |
| S8 | | | |
| S9–S11 | | | |

Afterwards you can remove the demo folder:
`Remove-Item -Recurse -Force (Join-Path $HOME "Oculiz Demo")`.
