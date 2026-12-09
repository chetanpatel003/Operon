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

## Old plain-sentence plans (what every recorded reply and, so far, every live model reply uses)

Re-measured after the wait was gated (10 Dec): a plain-sentence plan keeps today's 0.45 s wait before the model is
asked, and only a plan in the object form earns the longer 0.8 s look. All 11 ring turns, p50 / p95:

| Model delay | Before (`--no-instant`) | After | p95 not worse than before? |
|---|---|---|---|
| 0 | 482 / 595 ms | 478 / 527 ms | yes (527 against 595; the step a baseline p95 was 633) |
| 1.0 s | 479 / 1488 ms | 472 / 1472 ms | yes |

The 2 turns that call the model: 480 ms before, 486 ms after (delay 0); 1488 before, 1472 after (delay 1.0 s). Nothing is
faster for these plans, because a plain sentence says nothing about whether the screen stays the same, so each step
waits for the change like today. Before the gate the same two turns took 883 ms after (p95 883 against a baseline of 695);
that regression is what the gate removes.

## What this shows, and what it doesn't

- A same-window step now gets its next ring in about 25 ms instead of about 500 ms and without a model call.
- A screen-changing step is no faster here, only because the harness has no screen events: the wait ends at its
  0.45 s cap, as today's fixed settle did. Real apps report the change sooner; the Mac and Windows manual check
  (`docs/guide-click-manual-check.md`) reads the real numbers.
- **A cost, only for plans in the object form:** when the instant path tries and the next control isn't found, the turn
  waits up to 0.8 s before the model is asked (today 0.45 s). Re-measured with structured plans: the 2 model turns take
  888 ms against 483 ms (delay 0) and 1861 against 1484 ms (delay 1.0 s). It is paid only when the model is needed
  anyway, and never by a plain-sentence plan.
- Nothing here is a real model's speed or a real PC's.
