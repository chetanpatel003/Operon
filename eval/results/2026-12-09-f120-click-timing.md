# F120: click to next ring, before and after (9 Dec 2026)

`tests/guide_click_timing.py` on the 30 replay tasks (offline, recorded screens, scripted model). 36 click turns; 11 of
them draw a next ring (the other 25 end the task with "done" and have no ring). Time is from the turn's start to the
first `target` event. The fake platform captures instantly and never reports a screen change, so this is the
pipeline's own cost, not a real PC's.

    .venv/Scripts/python.exe tests/guide_click_timing.py [--structured-plans] [--no-instant] [--model-delay 1.0]

"Before" is `--no-instant` (`guide_advance.INSTANT = False`: today's full turn, the same as the step a baseline).
"After" is the current branch. `--structured-plans` writes each reply's plan the way the step b prompt asks (an object
per step with the control name and `expected_change`); the recorded replies are all the old plain-sentence format,
which the instant path can't use.

## Structured plans (what a model that follows the new format sends), model delay 0

| Turns | n | Before p50 / p95 | After p50 / p95 |
|---|---|---|---|
| All 11 ring turns | 11 | 505 / 633 ms | 495 / 885 ms |
| Same-window steps (toggle, radio, checkbox) | 2 | 496 and 633 ms | **29 and 22 ms** |
| Screen-changing steps | 7 | about 500 ms | about 495 ms (7 of 7 without the model) |
| Ring turns that still call the model | 2 | 514 ms | 885 ms |

With a 1 s model delay: all ring turns 511 / 1516 ms before, 500 / 1903 ms after; same-window steps 29 ms after.

## Recorded replies (old plain-sentence plans), model delay 0

All 11 ring turns: 499 / 695 ms before, 507 / 883 ms after. 8 of the 9 non-model turns now take the instant path; none
is faster, because a plain sentence says nothing about whether the screen stays the same, so each waits for the change
like today.

## What this shows, and what it doesn't

- A same-window step now gets its next ring in about 25 ms instead of about 500 ms and without a model call.
- A screen-changing step is no faster here, only because the harness has no screen events: the wait ends at its
  0.45 s cap, as today's fixed settle did. Real apps report the change sooner; the Mac and Windows manual check
  (`docs/guide-click-manual-check.md`) reads the real numbers.
- **A cost:** when the instant path tries and the next control isn't found, the turn has waited up to 0.8 s before the
  model is asked (today 0.45 s). That is the +190 to +370 ms on the 2 model turns above. It is paid only when the model
  is needed anyway.
- Nothing here is a real model's speed or a real PC's.
