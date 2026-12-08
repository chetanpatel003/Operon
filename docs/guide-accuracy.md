# Guide accuracy: ring only what the computer confirmed

Branch `guide/accuracy-mac-windows`, based on `companion/p9-files-packs`.

## What changes
- Every mark says how it is known: `control`, `choice` (2 or 3 namesakes, numbered), `text`, `guess` (a dashed
  area) or `none` (nothing drawn). Only `control` marks can be clicked for the user.
- Name matching no longer picks between namesakes; a partial name counts only where the model points.
- Words that aren't controls are found by reading the screen on the computer (Windows.Media.Ocr; Apple Vision on
  macOS). Nothing is uploaded or stored.
- The ring follows its target, or comes down when it is gone (`backend/companion/anchor.py`).
- The taskbar (Windows) and the Dock (macOS) are on the control list; unnamed icon buttons are named from their
  identifiers.

## What was measured (Windows only)
A test window with known positions and simulated model replies: wrong sharp rings went from 93 of 345 tries to 3
of 348. All 3 asked for something that was not on screen. No live model was called. Guide replay: 30/30.

## Not tested on macOS
The Mac parts were written on Windows. Their logic has unit tests with stand-ins; **none of it has run on a Mac.**
Please check:

1. `pip install -r requirements.lock` accepts the two new pins (`pyobjc-framework-vision`, `-coreml`). They were
   added by hand with PyPI's hashes; re-running the `uv pip compile` line in `requirements.lock` should agree.
2. The built app finds words: ask Guide about plain text in a document. Expect a ring on the word.
3. Following: with a ring showing, scroll with the keyboard, then drag the window. It should move or disappear,
   and must not vanish while nothing has changed. (If it does, the hit-test is probably seeing Oculiz's overlay.)
4. The Dock: ask Guide to open an app that is in the Dock, with the Dock shown and then auto-hidden.
5. Two buttons with the same name: numbers 1 and 2.
6. How long text reading takes on a Retina screen (a mark waits at most 1 s for it).

Not done on either system: the 0 to 1000 coordinate conversion and a faster Guide model (both need live runs);
desktop icons on macOS.
