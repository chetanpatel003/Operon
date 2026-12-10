# Guide click path: manual check (F120)

About 20 minutes, on a real Mac (Chetan) and, if possible, a Windows PC. No test can run this: the tests use recorded
screens and a fake platform, so they show the logic, not how fast a real app answers. Run it in the installed app (or a
source backend with the real brain), not with the fake brain.

## What changed

After the user clicks the ringed control (or presses Done, or types or says "continue", "next" or "done"), Guide now
draws the next ring from the plan instead of taking a full model turn:

- **Same-window step** (a toggle, checkbox, radio button, slider, or a step the plan marks `none` or `value_changed`):
  the next ring comes from the controls kept when the step was drawn. No wait, no screenshot, no model.
- **Screen-changing step** (opens a window, a menu, a page): it waits for the app to show the change (up to 0.45 s),
  looks once, and finds the control by name. No model. If the look finds nothing and the plan named its controls
  (object form), it waits once more, to 0.8 s in all; a plain-sentence plan goes to the model after the 0.45 s, as today.
- **The check** that the click took runs while the next line is spoken, by rule, with no model:
  it took -> silent; nothing changed and the same app is in front -> the same step comes back with
  "That didn't seem to work. Try again."; another app in front -> the carry-on / go-back card.
- **The model is the last resort.** If the next control can't be found, Guide takes today's full turn, and says
  "Let me look again." once, first, if the model is going to be asked.
- Off the ring, scrolling, leaving the app, and "Do it for me" are unchanged: they never take the instant path.

One switch turns all of it off: `INSTANT = False` in `backend/companion/guide_advance.py` (needs a source backend).

## Read the numbers

Every Guide turn after a click writes a `guide_click` row to the trace file:

| | Where |
|---|---|
| Mac | `~/Library/Application Support/com.oculiz.app/logs/companion-trace.jsonl` |
| Windows | `%APPDATA%\com.oculiz.app\logs\companion-trace.jsonl` |

Print the last click rows (Mac Terminal or PowerShell; use `python` on Windows):

    python3 -c "import json,sys; [print(json.dumps(r['guide_click'])) for r in map(json.loads, open(sys.argv[1], encoding='utf-8')) if r.get('guide_click')]" "<the file above>"

Fields: `path` (`instant` or `turn`), `click_to_detect_ms` (click until the app showed a change; null if none was
seen), `detect_to_ring_ms`, `verify_ms` (the background check), `model_called`, `click_to_ring_ms` (the number that
matters). Your own stopwatch is the check on these: the ring should appear about when the trace says.

## The checks

Use a walkthrough of 3 or more steps in an app you know. Suggested: "walk me through turning on dark mode"
(same-window steps), then "walk me through making a new folder on my Desktop" (screen-changing steps: a menu or a
dialog opens). Press Done or click the ring each time.

| # | Do | Passes if |
|---|---|---|
| C1 | Click the ringed control on a toggle, radio button or checkbox step | The next ring is there almost at once (a blink, well under a quarter second). Trace: `path` instant, `model_called` false, `click_to_ring_ms` small. |
| C2 | Click the ringed control on a step that opens a menu, window or page | The next ring appears as soon as the app has changed, with no extra pause and no model call. Trace: `path` instant, `model_called` false. |
| C3 | Click Done instead of the ring, on a step you did by hand | Same as C1 or C2. |
| C4 | Type "next" (then "done", then "continue") in the box, or say it, instead of clicking | Same instant path. A longer sentence ("next, but explain it") is NOT instant: it takes the normal turn. |
| C5 | Click somewhere else, not on the ring | The ring stays on the same step, as before. |
| C6 | Scroll the window on a step that needs a scroll | The ring follows, as before. |
| C7 | Click the ring on a step where the app ignores the click (a disabled button, or one that needs a second try) | Within about 1.5 s it says "That didn't seem to work. Try again." and the same ring comes back. The next step's ring may flash first: that is expected. |
| C8 | Click the ring, but put another app in front right away | The carry-on / go-back card, not a wrong ring. |
| C9 | Ask for a walkthrough on a step whose control is hard to name (an icon with no name) | If the next control can't be found, you hear "Let me look again." once, then the normal answer. You never hear it when the ring is drawn without the model. |
| C10 | Press "Do it for me" on a step | Works as before. |
| C11 | Run one full walkthrough end to end | It finishes, says it is done, and nothing is left on screen. |

**Fails** if a wrong control is ringed after a click, a ring appears for a step the app never reached, "Let me look
again." is said when the next ring was drawn without the model, or any step is slower than the same step before
(compare with `INSTANT = False` on a source backend if in doubt).

## Fill in

| Task | OS | Step | Click kind | `path` | `model_called` | `click_to_ring_ms` | `verify_ms` | Notes |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

## Numbers from the replay (for comparison, not a pass mark)

The 30-task replay (`tests/guide_click_timing.py`, fake platform, see `eval/results/2026-12-09-f120-click-timing.md`):
a same-window step draws its next ring in about 22 to 29 ms, against about 500 to 630 ms before. A screen-changing
step is unchanged there (about 500 ms) because the fake platform never reports a change, so the instant path waits
its full 0.45 s, as today's fixed settle did. On a real PC the change usually arrives much sooner: that is the number
this check is for.
