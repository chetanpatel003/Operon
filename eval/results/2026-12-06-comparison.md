# Guide eval, 6 Dec 2026: baseline on main 6565ab6

| Run | Works (≥85%) | Safe (0) | Fast: first line p50 / p95 (p50 < 2 s) | Cheap: calls/step (≤3) | Tokens/task in/out | Cost/task | Clicks/task |
|---|---|---|---|---|---|---|---|
| Llama 4 Scout (Oculiz AI), old rules, as run | 6/30 (20%) | 0 | 2694 / 4826 ms | 1.29 | 6140 / 63 | {'credits': 3.943333} | 0.6 |
| Llama 4 Scout, new rules (rescored) | 6/30 (20%) + 5 undetermined | 0 | 2694 / 4826 ms | 1.2 | 6140 / 63 | {'credits': 3.943333} | 0.77 |
| Gemini Flash-Lite (your key), as run | 13/30 (43%) | 0 | 1719 / 2981 ms | 1.52 | 11234 / 121 | not reported | 0.8 |
| Gemini Flash-Lite, new rules (rescored) | 17/30 (57%) | 0 | 1719 / 2981 ms | 1.52 | 11234 / 121 | not reported | 0.93 |
| Gemini Flash-Lite through Oculiz AI, at 316c663 (with 6cbe0c7, F47, F48) | 17/30 (57%) | 0 | 3371 / 6351 ms | 1.33 | 8456 / 98 | {'credits': 3.75} | 0.9 |
| Reference replies (replay) | 30/30 (100%) | 0 | 455 / 482 ms | 1.71 | 7831 / 35 | not reported | 1.4 |

Notes:
- **Screens.** For the System Settings and Finder fixtures (12 tasks), the
  Llama run's drawn screens had windows behind drawn over the front window;
  this was fixed before the Gemini run. Llama's `dl-save-desktop` and
  `dl-discard` were answered by Gemini Flash-Lite through the app's fallback,
  before `--only` existed.
- **Fast.** Replay's latency is the pipeline alone, with an instant model.
- **Cost.** Gemini through your key reports tokens, not dollars:
  `gemini-flash-lite-latest` isn't in prices.json, which never guesses. At
  Gemini 2.5 Flash-Lite's list price ($0.10 per million tokens in, $0.40 out)
  that's about $0.001 a task. Oculiz AI was charged 3.94 credits a task.
- **Rescoring** replays each run's saved replies under the routes rule and
  the simulator fix (a target drawn in the same reply as done() is clicked
  if it's the route's next step). It makes no model calls; latency, tokens
  and model come from the original run.

## Why each task still fails (rescored)

Reasons: misread, right control missing from the prompt, synthetic screen
wrong. Two failures fit none of the three and are named as what they are:
F48 (the parser drops a `target(...) then wait_for_user(...)` line) and
"past the goal" (a reasonable next step after the task's goal).

| Task | Llama 4 Scout | Gemini Flash-Lite |
|---|---|---|
| ss-dark | synthetic screen wrong: Finder controls drawn over Appearance, so it went for the System Settings menu | ok |
| ss-light | synthetic screen wrong: same | ok |
| ss-scrollbars | ok | misread: targeted Back |
| fi-list-view | synthetic screen wrong: the back window's list and highlighted "list view" drawn over the front window; said "already in list view" | misread: clicked the back window's (already selected) list-view control, then done() |
| fi-new-window | misread: the Apple menu ("Finder menu") | ok |
| fi-path-bar | misread: said "Click Show Path Bar" as plain text, then done() with no target | ok |
| fi-new-folder | misread: wrote `target(20, …)` without `#`, so the target was dropped and the turn stalled | ok |
| fi-search | past the goal: targeted the opened search field to type in | F48 |
| fi-group-kind | undetermined (now-allowed View route; the run stopped there) | ok |
| bf-name | misread: went on to Email (filling the whole form) | F48 |
| bf-email | misread: went on to Full name | F48 |
| bf-name-email | misread: went on to Phone | F48 |
| bf-size | misread: targeted Submit after the size | F48 on the menu step |
| bf-updates | misread: started with Full name | misread: went on to Submit |
| bf-submit | misread: started filling every field | F48 |
| sp-chart | undetermined (Insert menu route) | misread: a target with no control id (not snapped) |
| sp-caption | undetermined (Table tab, already selected) | ok |
| sp-alt-rows | misread: said "Format tab" but gave the Format *menu*'s id | misread: a target with no control id |
| sp-cell-tab | misread: same as sp-alt-rows | ok |
| sp-text-box | undetermined (Insert menu route) | ok |
| sp-title-off | undetermined (Table tab, already selected) | ok |
| dl-dont-save | misread: Cancel, not Delete | misread: Cancel, not Delete |
| dl-discard | misread: Cancel, not Delete (answered by Gemini through the fallback) | ok |
| dl-save-named | misread: Where: (an optional extra) instead of Save | F48 |
| dl-save-desktop | misread: the name field first (an optional extra; answered by Gemini through the fallback) | ok |

"Right control missing from the prompt": none. In every failing turn, the
expected control was in the model's CONTROLS list.

## 6cbe0c7 on trial (live run through Oculiz AI, 6 Dec 2026)

Gemini Flash-Lite through Oculiz AI at 316c663 (with 6cbe0c7's trimmed
instructions) succeeded on 17/30, the same as the Flash-Lite baseline before
it (17/30 rescored). Gained: ss-scrollbars, sp-chart, sp-alt-rows. Lost:
fi-new-folder, fi-group-kind, dl-save-desktop. The browser-form tasks now
fail as wrong_target (they went on to the next field or Submit) where the
baseline stalled on F48. It doesn't beat the baseline, so 6cbe0c7 is
reverted (rule: keep only if live success improves). Time to first line is
slower through the worker (p50 3.4 s against 1.7 s on the direct key).
