# UIX-Z progress (integration)

Branch per PR from the latest origin/main, worktree `~/Desktop/Operon-uix-z`, test port 7856 (never 7842). Three PRs, one
after the other; each waits for Chetan's merge. The executor ships off in every one.

## PR Z1: safety gates in code (no wiring)

| Finding | What | Status | Proof (each new test failed on the old code first) |
|---|---|---|---|
| F227 | The worker had no route for `autopilot_decide`: page text fell into the generic text branch (free OpenRouter models first) | fixed | `tests/test_worker_autopilot_route.py` |
| F231 | A failed step was retried a second way whatever it was: a key the model chose was pressed again, typed text typed again after a click into the field, a click retried with Enter wherever focus was | fixed | `tests/ui_executor/test_uix_z1_no_retry.py` |
| F228 | Verify knew only "the screen changed" | fixed: type, key and scroll have their own checks | `tests/ui_executor/test_uix_z1_verify_actions.py` |
| F226 | A plan step's `match` was carried, never checked | fixed (cheap): see the note below | `tests/ui_executor/test_uix_z1_verify_actions.py` (F226 section) |
| F233 | The desktop driver's `open app` went through a `term_read` step the autopilot profile doesn't have | fixed without widening the profile | `tests/test_desktop_driver.py` (open_app section) |
| F234 | The desktop click and type tests ran in the guide profile | moved to the real autopilot profile, and `desktop/live_check.py` too | `tests/test_desktop_driver.py` |

### F227: the worker's route

`x-oculiz-kind: autopilot_decide` → Gemini direct (`AI_MODELS_GEMINI_AUTOPILOT`) → OpenRouter paid with zero data
retention (`AI_MODELS_OR_AUTOPILOT`) → busy. Never a free model, never Workers AI, never a model picked in the app
first, with or without a picture. `runPlan` also refuses a free, Workers AI or non-zero-retention OpenRouter model for
this kind, whatever a plan names (a bad variable, a later edit). The bake-off pin is `x-oculiz-autopilot-model`
(eval accounts in `AI_EVAL_ACCOUNTS` only, a model in `AI_MODELS_AUTOPILOT_PINNABLE`, never a free one, no fallback;
a model with a "/" is OpenRouter's, zero data retention). The app never sends it. **Not deployed**: the worker
deploy (`cd worker && npm run deploy`) is Chetan's; until it is deployed the live worker still routes this kind as
plain text, so the executor must stay off (turn-on checklist, Z3).

### F231: what is retried

Only a click on a plain button or link, once, by another route to the same control: clicking it where `find()`
by fingerprint finds it now (a new place), or Enter while that very button holds focus (Enter goes to whatever has
focus; without focus it could submit a form from a text field). A key the model chose, typed text, a choice in a list,
back, opening a page or an app and waiting are never repeated. Toggles keep F230's rule. The step goes to the user
(Guide rings the control) with a line written by code that names the control or the key, never a typed value.

### F228: per-action checks (`autopilot/verify.py`)

- **type:** the field is read back, found by ref or by fingerprint: the typed text → done; its old value → failed
  (no retry, F231); another value (autocomplete, formatting), the field gone, or a secure field (never read) → can't
  tell → one more look → `verify_unknown`.
- **key** (on no control, the model's own): focus moved, or another page or window → done; nothing changed at all →
  failed; anything else → can't tell. The loop's own Enter on a focused button names the button and keeps F120's rule.
- **scroll:** a control moved, or the list of controls changed → done; positions known and nothing moved → failed;
  no positions (a lane that gives no boxes) → can't tell. Scroll is now verified at all (`loop.VERIFY_KINDS`).
- Guide's own check (`guide_advance.verify`) is unchanged; its tests are untouched.

Cost: a key that only filters a list in place, and typing into a field that formats what it is given, now stop with
`verify_unknown`. Z3's perfect-model run reports how many tasks that costs.

### F226: design note (does verify confirm the right control was acted on?)

`Command.expect` (F120's `ExpectedChangeLike`) has `expected_change`, `match` and `name`. F120's rule reads only the
first. Decision: check the other two in the executor's verify, after a "done", because it is cheap and strict:

- `name` set: the control acted on (the ref's control in the look before) must have that name (case and spacing
  ignored), else "can't tell". This catches a stale ref that now points at another control.
- `match` set: the text must be on the screen after (title, address, page text or a control's name), else "can't tell".
- Neither set (every model command today): checked as before.

The gap that stays: nothing gives a model command an `expect` today. The translator builds commands without one, and
only `profile_data.fill` copies one through. So F226's check bites on recipe and plan steps only. Giving the model's
commands an expectation would be a translator and prompt change (more tokens per Decide, and the model's word on what
should happen), not done here. Checking the name before acting (in Check) would be stricter still; Check already
refuses a ref that isn't on the screen (`no_such_control`), and the driver re-reads the ref at act time.

### F233: open app in the autopilot profile

The driver now sends its own `open_app` action (a tool the profile already has) carrying the terminal's expanded app
launch. `act.run` runs an `open_app` only when it carries exactly that step (verb `launch_app`, op `launch`, read
tier, no change: `act._app_launch`); any other step, or an `open_app` with no step, is still refused
(`driver_only`). The program still starts only through `platform/apps.launch` → `platform/proc.py` (F119). The
profile gained nothing: no `term_*`, file or settings tool (`test_the_autopilot_profile_was_not_widened`).

One change in behaviour: `term_read` was read-only and never asked; `open_app` is reversible, so the gate now asks
(row `out_of_scope`) unless the command is one the user asked for. The driver passes its `user_asked` flag, as it
already does for clicks and typing. `user_asked=True` may be set only where F85's guard allows
(`tests/test_f85_traced.py`), so neither the loop nor `desktop/live_check.py` sets it: check 70's "open Notepad?" card
is answered by the person at the computer (a `confirm` file in the run folder; no answer in 60 s is Cancel; the
runner never says yes by itself, `test_the_live_check_runner_never_says_yes_by_itself`).

**For Z2:** with the loop wired, a command Check already approved still meets the gate in `act()` (the desktop lane's
`open_app`, and any click or type the gate finds out of the task's scope) and can ask a second time. Z2 must decide
how the loop's Check and the gate agree (the task scope from the user's words) without setting `user_asked` outside
F85's list.

The Haiku 5.5 bake-off model is not in `AI_MODELS_AUTOPILOT_PINNABLE` yet: every model in `wrangler.toml` needs a
context-window entry (`test_every_oculiz_ai_model_has_a_window_entry`), and its OpenRouter id and price are unmeasured.

### F234: the desktop tests' profile

`tests/test_desktop_driver.py` runs every click and type test in the driver's default profile (`autopilot`), and
`test_click_and_type_are_gated_in_the_drivers_real_profile` records that each gate check is made for `autopilot`
(it fails with the old `PROFILE = "guide"`). `desktop/live_check.py` uses the default profile everywhere
(`test_the_live_check_runner_acts_in_the_autopilot_profile` reads its source). Nothing else changed in those
tests: all 193 earlier cases pass in the real profile.

## PR Z2: wiring, still off

Branch `uix-z/z2-wiring`, worktree `~/Desktop/Operon-uix-z2`, from origin/main 3346b63 (Z1 merged).

| Item | Status | Proof |
|---|---|---|
| `decide_failed` in the contract | done: `errors.DECIDE_FAILED` with its line; the loop uses it; the contract suite checks a driver's reasons are contract codes and never `decide_failed` | `tests/ui_driver_contract.py` (`test_every_reason_is_a_contract_code_and_never_decides`), on FakeDriver and the desktop recordings |
| Router flag from the setting | done: `session._autopilot_on()` reads `settings.autopilot_enabled()` at each turn into `Request.autopilot` | `tests/test_uix_z2_wiring.py` |
| A routed "autopilot" turn runs the loop | done: `autopilot/turn.py` `run(turn, host)` | `test_on_a_routed_task_runs_the_loop_end_to_end` |
| Off changes nothing | done | `test_off_a_web_task_is_never_routed_to_autopilot_and_nothing_is_made`, `test_off_a_normal_requests_trace_is_unchanged_by_the_wiring`, `test_words_cannot_turn_it_on` |
| Profile switch connected at startup | done: `main._connect_autopilot_profile` (connected, still off) | `tests/test_uix_z2_profile_switch.py` |
| Both rows click-only | kept: a generic settings save drops both keys | same file, and `test_uix_router_settings.py` |
| Cards | done: confirm, plan (field names, never values), choice (the model's `ask`), stuck (hand-offs), all over `act.CONFIRMS`; no answer is the safe answer | `tests/test_uix_z2_cards.py` |
| Activity log | done: one entry per task, `tool: autopilot`, question "(Autopilot task)", task id, state, reason, steps; no words, typed values or page text | `test_on_a_routed_task_runs_the_loop_end_to_end` |
| F235 | fixed: an Ask-tier step (a card the user confirmed) is never retried | `tests/ui_executor/test_uix_z2_ask_no_retry.py` |
| F236 | fixed: a yes on Check's card adds one narrow task-scope rule (`approved`: this gate action on this control's or app's name), so the gate passes that step; `user_asked` is never set | `tests/test_uix_z2_one_card.py` |

### How off stays off

Three locks, each tested: (1) `session._autopilot_on()` is the only thing that sets `Request.autopilot`, from the
click-only setting; (2) the router's autopilot rules need that flag (`test_setting_off_means_nothing_routes_to_autopilot`);
(3) `autopilot/turn.run` reads the setting again and makes nothing when it's off
(`test_turning_it_off_mid_way_stops_before_anything_is_made`). With the setting off, tripwires on the Autopilot
class, the turn, the web driver, the browser launch and the profile file all stay untouched.

### Moved, with reasons

- **Profile values in the loop** (`profile_data.fill` at the typing step, the plan card's field values, the Decide
  prompt's saved-field names): not wired. The loop offers the model no saved fields (`profile_fields=()`), so it can't
  ask for one; a `{profile:…}` text would be refused as a value the user didn't give. A turn-on gate (Z3 checklist).
- **Irreversible clicks can still show two cards (F236's edge).** The gate's row 3 (irreversible always asks) comes
  before scope, so a Submit or Pay click approved on Check's card is asked about again by the gate. Not weakened here:
  a follow-up could pass the card's yes as act()'s `confirmed`, the way escalation's next way does.
- **The web lane doesn't go through act()** (`web/driver.py` acts directly). Check is its gate; the trust gate's rows
  apply to the desktop lane only. A turn-on question for Z3's checklist.
- **No browser download from a turn.** Without an installed browser the turn says so and stops; `install.ensure_browser`
  (which asks first) is a turn-on step.
- **The pause/Stop bar's real state.** The desktop lane's bar is UIX-D's (events `driving`); the web lane's bar is in
  its own window (UIX-B). Nothing new was needed in the overlay for Z2; checked by hand only after turn-on.
