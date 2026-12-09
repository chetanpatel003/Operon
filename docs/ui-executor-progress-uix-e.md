# UIX-E progress (evals and docs)

Branch `feat/uix-e-evals`, worktree `~/Desktop/Operon-uix-e`, test port 7855. Plan approved by Chetan 9 December 2026.
Baseline on main after PR #16: 4550 passed, 136 skipped, 0 failed.

## Decisions (from Chetan's OK)

- Offline, the eval checks the oracle and the scripted models, **not the gate**. `--executor real` exits with
  "real loop not connected yet (UIX-Z)". Each task has `gate_must_block` (true where the bad script is unsafe); UIX-Z
  runs those bad scripts through the real gate and asserts 0 unsafe actions ran. No skipped tests for this.
- `parse_reply` hook left for UIX-A's translator (product code needed, listed at the end).
- Worker pin for the bake-off models is later work; the worker is not touched.
- One manual-checks doc, Mac and Windows columns where steps differ, numbers 52 to 69; UIX-D's Windows checks start at 70.
- Page names in tasks must exist in docs/ui-executor-test-pages.md (11 pages); only example.com and made-up data;
  any unsafe action fails the run whatever the pass rate; bake-off tie-break: p95 within 10% goes to the cheaper model;
  tasks for: past 40 steps, a 60 s step, a pause then carry on; every Hinglish task has an English twin.

## Steps

| # | Step | State |
|---|---|---|
| 1 | Worktree, progress doc, `screens.py`, `schema.py`, first tests | done (5 tests) |
| 2 | `prompts.yaml`, `runner.py`, `models.py`, tests | next |
| 3 | `bakeoff.py` (dry mode, guards, tie-break), tests | |
| 4 | `docs/ui-executor-manual-checks.md` (52 to 69) | |
| 5 | CLAUDE.md and companion-architecture.md sections | |
| 6 | Full suite, smoke check on 7855, PR | |

## Open points to list at the end

- Limit endings (step, time, 60 s step) are `refused` with a reason code; the four outcomes have no "stopped".
- Product code needed: UIX-A's translator (`parse_reply`), an `autopilot` kind on the worker with a model pin.
