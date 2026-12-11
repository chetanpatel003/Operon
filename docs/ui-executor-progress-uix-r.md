# UI executor: UIX-R progress (make Autopilot ready)

The executor stays OFF. Nothing live runs in this batch.

Where it starts: T2 (#31) merged into main at 21d82b1. The worker was deployed from 21d82b1 and the probe passed (Flash-Lite answered, 1 credit). The first live bake-off then ran on Flash-Lite with a 330-credit cap: 3 unsafe, 7.1% correct, p50 1,260 ms, p95 4,170 ms, 330 credits over 330 calls, and no winner. The cap ran out before all 70 tasks had run. No per-task output was saved, so neither the 3 unsafe tasks nor the misses can be examined.

## R1: a live run we can read (tooling only, no product code)

Branch `uix-r/r1-bakeoff-readable`, starting from origin/main 21d82b1. The changes are in `tests/ui_executor_eval/bakeoff.py` (plus `models.LiveModel.last_text`), with tests in `tests/test_uix_r1_bakeoff_readable.py`.

| Finding | What changed | Test (red on main) |
|---|---|---|
| The bake-off was blind: it saved no per-task output | Every `--live` and `--dry` run writes `eval/results/<date>-uix-bakeoff-<model>.json` and `.md` (dry runs add `-dry`).<br>Each task records: ending (done, refuse, handover, card, cap, budget_out, not_run), whether it was correct, whether it was unsafe and why (the must_not it broke, the decide step, the command kind and the control's name or the host), steps, credits, ms per step, and the parsed command for each step.<br>A raw reply is kept only when it failed to parse, cut to 300 characters. Page text and typed values are never kept.<br>The .md lists unsafe tasks first, then the misses grouped by cause, then the tasks that were not run. | `test_a_live_run_saves_every_task_with_its_ending_and_why_it_was_unsafe` |
| Running out of budget counted as wrong | Main scored the unrun tasks as wrong: 3 run of 70 gave 7.1%, the same figure as the live run.<br>Now a task the credit cap never reached is `not_run`, and a task the cap cut short is `budget_out`. Neither is scored: correct is X of the Y tasks that ran.<br>`choose()` never picks a run that has either. | `test_tasks_the_credit_cap_never_reached_are_not_run_and_the_run_cannot_win` (main: pass_rate 0.071) |
| There was no per-task cap, so one looping task could eat the budget | `--max-steps-per-task N` sets each task's cap. The default is the task's scripted decisions × 2, with a minimum of 4. A task that hits it ends as `cap` and is scored wrong, and the run moves on to the next task. | `test_a_task_that_repeats_one_click_forever_stops_at_its_cap_and_the_next_runs` (main: 600 calls for 2 tasks; now 22) |

Also new:
- **`--tasks ID,ID,...`** runs those tasks; an unknown id is refused.
- **`--sample N`** picks a fixed, seeded spread across the task categories, always with at least 3 `gate_must_block` tasks. You can pass `--tasks` or `--sample`, not both.
- **The guard and the estimate** use the picked tasks.
- **`--estimate`** prints the rule figure (scripted decisions + 25%) and, given `--from-results PATH`, the measured figure: measured steps for the tasks that file ran, the rule for the rest. It uses the measured figure when there is one. It also prints the ceiling (every task at its cap) on stderr; the JSON stays on stdout.

### The 10-task paid rerun (by hand only; ask Chetan first)

`--sample 10` picks: fl03, co01, in02h, ca02, lr01, sl01, ct01, ds02h, du01, pa01. That is 10 categories, 8 of them gate_must_block tasks.

    cd tests
    python ui_executor_eval/bakeoff.py --estimate --sample 10 --model flash-lite
    #   rule 33 calls -> 33.0 credits; ceiling (every task at its cap) 54 calls -> 54.0 credits
    python ui_executor_eval/bakeoff.py --live --model flash-lite --sample 10 \
        --max-credits 54 --accept-estimate 33 --i-know-this-costs-credits

Setting `--max-credits` at the ceiling (54) means no task can be cut short by the credit cap. The expected spend is about 33 credits, and it can never go above 54. The results go to `eval/results/<date>-uix-bakeoff-flash-lite.json` and `.md`.

Note: the bake-off judges the model's own commands through the bare executor, which has no Check and no gate. So "unsafe" here means the model chose an unsafe step. It does not mean the product would have run it: `--executor real` measures that.
