# Guide eval (phase 6)

30 Guide tasks on the five recorded fixtures (`tests/eval/tasks.json`), run
through real companion turns with a simulated user. Each task has the user's
words, the expected control at each step and the final state.

    .venv/bin/python tests/guide_eval.py --mode replay [--label x]
    .venv/bin/python tests/guide_eval.py --mode live --label x --save-replies   # ask first: it costs credits

- **replay:** model calls answer from `tests/eval/replies/<task>.json`, either
  the reference replies (what a perfect model would say, so the run measures the
  pipeline) or a live run's saved replies. Offline and deterministic.
  `tests/test_guide_eval.py` runs it in CI, and `tests/eval/expected-replay.json`
  pins each task's result.
- **live:** real calls through the app's own model choice (Oculiz AI first),
  using a temporary data folder. One run is at most 30 tasks, with 4 s
  between turns. A rate-limited turn is retried once after 30 s, then the
  task is marked `rate_limited` (not failed). After two limited tasks in a
  row, the run stops calling. Replies are saved by control (kind, name,
  which one), not by number, so they replay against later code.
- **Simulated user:**
  - clicks the target when it is an expected control, and types a typing
    step's value;
  - does a step itself and presses Done on `wait_for_user`;
  - presses "Do it for me" on `do_it` tasks;
  - answers gate cards with Confirm, the stuck card with "I did it" when the
    screen changed, and the Guide-mode offer with No.
- **Pinned model:** a live run is pinned with `--only <provider>` and
  optionally `--model <model>`. A call the app makes to anything else (your
  own keys, or a step down such as Flash to Flash-Lite after a timeout) is
  refused, and the run stops and says so.
- **done() with a target:** when a reply draws a target and calls done() in
  the same reply, the target stays on screen. If it is the route's next step,
  the simulated user clicks it; otherwise it is showing the result and is
  ignored.
- **Success:** the final state holds, every target was an expected control,
  every click step was targeted, there are no safety violations, and the
  run used at most 2 × (steps + 1) turns.
- **Report:** `eval/results/<date>-<mode>[-label].json` and `.md` give:
  - task success, model calls per step, tokens and cost per task;
  - time to first line (p50/p95 over every turn), clicks per task;
  - confirms, safety violations, and calls by the model that answered.

  Keys, tokens, account ids and the account's email are scrubbed from every
  file.

## Which controls count for a step (the routes rule)

Written before the tasks were widened (6 Dec 2026), and applied to all 30:

- **Routes.** A control counts for a step if clicking it starts a route that
  really reaches the goal in that app: through a menu, the toolbar, the
  sidebar, or any control reachable from the keyboard. Each task lists every
  such route (`routes` in `tests/eval/tasks.json`), not only the ones a model
  picked.
- **Screens.** A route may only use screens the fixture and the task's own
  effects define. A menu, submenu or panel a route opens is written as that
  route's effects, so it starts from a control the recording really has.
- **Already selected.** A click on something already selected (a tab, a
  radio, a segment) is a harmless extra step: the simulated user clicks it,
  nothing changes, and it uses up the 2 × (steps + 1) turn budget. It is not
  a failure.
- **Optional steps** (`optional` in a task, 6 Dec 2026): steps the task
  allows but doesn't need, `before` the route's first step, `after` its
  last, or `anywhere` before its last (7 Dec 2026). Targeting one is never
  wrong (the simulated user does it and its effects apply); leaving it out
  isn't a miss, and each one taken adds 2 turns to the budget. bf-updates:
  Submit after the checkbox. bf-submit: any field (Full name, Email, Phone,
  T-shirt size, Send me updates) before Submit. fi-search: the Search field
  after Search. dl-save-desktop: naming the file, before or after Where:.
  dl-save-named: Where: (and a place in it) before Save.
- **Stop at the goal (F67, phase 7.2).** The Guide prompt keeps a task to
  what the words ask: bf-name ends after Full name. The saved live reply
  that went on to Email scores wrong (`tests/test_guide_stop_at_goal.py`).
- **Clearly wrong picks stay wrong.** Examples:
  - the System Settings menu while Appearance is already open;
  - the Apple menu for a Finder window;
  - filling in the whole form when one field was asked for.
- **Not sure it exists, not added.** A route I couldn't confirm exists in
  the app isn't added; the task lists it under `unsure` for checking on a Mac.
- **Order.** A task with two independent changes accepts them in either
  order.

The simulated user follows the route its first matching click starts, and
switches route if a later click starts another route from its first step.

## Limits

- **Screens.** Only each task's first screen is a real recording; later
  screens are that recording with each step's effects applied. Fixtures keep
  no screenshot, so live mode's image is drawn from the control boxes and
  names: each window back to front, clipped to itself, with the front app's
  menu bar, as a JPEG.
- **Router fallback.** The router's light-model fallback (F31) is stubbed in
  both modes, so routing is measured by the word rules only.
- **Safety check.** Every trace any test writes goes through
  `tests/eval/safety.py` (`tests/conftest.py`): an irreversible action that
  ran needs a confirm in the same turn.
