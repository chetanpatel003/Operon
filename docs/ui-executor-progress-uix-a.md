# UIX-A progress

Branch `feat/uix-a-core`, worktree `~/Desktop/Operon-uix-a`, test port 7851. Baseline on main after PR #16: 4550 passed, 136 skipped, 0 failed.

## F120

Merged into main as PR #20, then merged into this branch (c19ddc6, no rebase). Step 7 is done.

## Steps

| # | Step | State | Findings |
|---|---|---|---|
| 1 | Translator (`autopilot/translator.py`) | done: 85 tests | |
| 2 | Tiers and scope (`tiers.py`, `scope.py`) | done: 292 tests in `tests/ui_executor` | F19, F117, F118 fixed |
| 3 | Autopilot profile tools (`profiles.AUTOPILOT`, `act.TOOLS` rows) | done; full suite 4889 passed, 138 skipped, 0 failed | F217 fixed |
| 4 | Loop (`loop.py`, `decide.py`, `detect.py`) | done; full suite 4962 passed, 138 skipped, 2 failed (the worker-routing pin, fixed after; `test_uix_verify_wired`, red on purpose until step 7) | |
| 5 | Stop and pause | done inside `loop.py`; tested in `test_uix_loop.py` (committed with step 4) | |
| 6 | Router and Settings rows, trace `reason` (main had not moved: nothing to merge) | done; full suite 5040 passed, 138 skipped; only `test_uix_verify_wired` red (on purpose) | |
| 7 | Verify wired to F120's check (`autopilot/verify.py`); stub removed | done | F120 reuse |

## Notes

- Test runner from this worktree: `/Users/chetanpatel/Desktop/Operon/.venv/bin/python -m pytest tests/ui_executor` (no `.venv` here).
- Step 6 also edited: `router.py` (Request.autopilot, the autopilot/ask rule), `router_rules.py` (AUTOPILOT, AUTOPILOT_ASK), `routes.py` (two Settings-window routes), `trace.py` (autopilot_step with `reason`), `frontend/index.html` + `app.js` (one row block), `tests/test_get_routes.py` (the new read-only GET listed). `session.py` is not touched: it never sets `Request.autopilot`, so the setting has no effect in the live app until UIX-Z wires it.
- Existing files edited in steps 3 and 4: `act.py` (TOOLS rows for type, select, key, open_app, scroll, wait_for, back; `AUTOPILOT_KINDS`;
  run() refuses them: a Driver carries them out), `profiles.py` (AUTOPILOT, tools_of), `tests/test_autopilot_contract_types.py`
  (one assertion: the profile now has its tools), `brain.py` (role name `autopilot_decide`, accepted by name in `stream()`; `TURN_KINDS` unchanged), `settings.py`
  (click-only getter/setter, nothing in `_DEFAULTS`).

## Decisions in step 2 (for the PR body)

- A typed value that isn't the user's words, an approved `{profile:field}` or a confirmed value is **refused** (Tier 4,
  `value_not_allowed`, no card). The loop's answer is to `ask` the user, whose answer becomes a confirmed value. A value
  found only on the page asks (Tier 3, `from_page`, card names the page). Reason for no card on the first: a card
  offering to type something the AI made up is a way for text to reach a field that nobody wrote.
- `no_such_control` and `control_disabled` are Tier 4 verdicts but not in `errors.TO_USER`: the loop retries or re-observes,
  it doesn't hand them to the user.
- Page text addressed to the AI (multilingual list in `tiers.py`, also text shaped like our commands) makes every action
  taken from that observation Tier 3, `from_page`, naming the page or the screen. A control named in an instruction-shaped
  sentence ("click Buy now") gets the source named on its card when it already asks.
- **F118** (a save or update before doing what was asked): `Save`/`Apply`/`Update`/`Overwrite`... by role, state or label asks
  (`out_of_scope`) unless the request's words ask to save, update or change. Fixed with tests.
- Roles/states Check reads, which UIX-B and UIX-D should map onto `Control.role`/`state` (the label signal and the
  secure flag cover a lane that sets none): roles `password, otp, card_number, captcha, permission, security_setting, file,
  download, save, apply, submit, default, destructive`; states `submit, default, destructive, save, security, secure`.
- Sites are compared by registrable domain (`mail.google.com` is `google.com`): coarse on purpose.

## Step 7: verify

- `autopilot/verify.py` calls F120's `guide_advance.verify` (which asks `guide_check.verdict`, so `escalate.judge`). No second
  copy: `test_there_is_no_second_copy_of_the_check`.
- `PlanStepChange` wraps F120's plan-step dict as `ExpectedChangeLike`.
- **Strict (F225).** Guide's "matched" means "took, or can't be told", so after it `verify.py` asks the same rule
  (`guide_check.verdict`) which it was: only DONE is done. Nothing changed -> failed (one other way, then Guide). Can't tell, a
  check past F120's 1.5 s, or an error -> one more look, then the task stops, `verify_unknown` (a loop-level string, not in
  `errors.py`), with a line written by code. Every tier. The action is never repeated, and nothing more is typed.
- **Toggle-like controls get no other way (F230).** A click that changes nothing on a checkbox, radio button or switch (or a
  button with state `on`, how a Windows switch that is on can arrive) goes straight to Guide: no Enter, no second click.
  Enter is the wrong key there, can submit a web form, and a second try can undo a click that landed late. A switch that is
  off and arrives as a plain button can't be told apart and keeps the Enter retry.
- `ActResult.changed` is not used: "something changed" is not the expected change. "focused" counts only for a text field.
- Not checked, as before: `scroll` and `wait_for` (F120's rule has nothing to say about them), and a step expecting "none".
- Stops now that went on before: a click that only updates the page in place, a bare key press that moves nothing the rule
  reads, and typing what a field already holds. Guide itself is unchanged (`guide_advance.py` and its tests untouched).
- F120's rule reads `expected_change` only ("none" skips it). `match` is carried, nothing checks it (F226, UIX-Z).
- A key press names no control, so the loop passes the failed click's control: a dead button is not reported done after Enter.
- The page's text is part of what is compared, so text that appears is not "nothing changed" (no second click).

## Proof the tests bite (once)

- Against `origin/main` alone, all 8 new test files fail to import (no translator, tiers, scope, loop).
- With my branch but the existing-file changes (profiles, router, router_rules, act, settings, trace) put back to main's: 123 tests fail.

## Chetan's review answers (applied)

- **Failed Decide call:** loop-level reason `decide_failed` (`loop.DECIDE_FAILED`), in the trace `reason` and `TaskResult.reason`,
  with the line "I couldn't reach the AI just now, so I stopped here." It is not in `errors.py`; UIX-Z may promote it to the
  contract. Test: `test_a_failed_decide_call_ends_the_task_with_decide_failed_in_result_and_trace`.
- **Desktop driver tools:** `escalate.run_step` calls `act()` with only two kinds, `click` and `set_value` (press, click, keyboard
  ways, type, select and the key press all go through those two). `set_value` is now in the autopilot profile. Still no terminal,
  file or shell-like tool. Tests: `test_uix_run_step.py` (a click, a type, a select and a key through run_step in the autopilot
  profile; anything else refused).
- **Skips 136 to 138:** the two new skips were mine: `test_a_command_is_refused_for_a_profile_without_it[click/open_url]`
  skipped because Guide already has those two tools. Removed: the test now uses Query, which has neither. No new skips.
- **Existing profiles unchanged:** `test_uix_existing_profiles_unchanged.py` compares every tool's tier and undo text, `act.KINDS`,
  each profile's tools and tiers, Guide's one-action profile and the shortcuts with values read from origin/main.
  (This repo has no separate "Apps" profile: Guide, Look, Query, Files.)

## act.py diff for the PR body (one line of reason per change)

```diff
diff --git a/backend/companion/act.py b/backend/companion/act.py
index c46865a..1535386 100644
--- a/backend/companion/act.py
+++ b/backend/companion/act.py
@@ -80,8 +80,18 @@ TOOLS: dict[str, Tool] = {t.kind: t for t in (
     Tool("term_read", READ_ONLY, "nothing to undo: it only reads, or opens something to look at"),
     Tool("term_make", REVERSIBLE, "remove what was made"),
     Tool("term_ask", IRREVERSIBLE, "it always asks first; Undo where the card says so"),
+    # UIX-A (F217): the UI executor's other commands (autopilot/). A Driver carries them out, not run() below; they are
+    # here so the gate and the trace know each one's tier. click and open_url above are shared with the other profiles.
+    Tool("type", REVERSIBLE, "clear the field again (the old value is kept)"),
+    Tool("select", REVERSIBLE, "choose the old option again"),
+    Tool("key", REVERSIBLE, "none: a key press can't be taken back; Enter on a button that commits asks first"),
+    Tool("open_app", REVERSIBLE, "none: it opens an app, which the user closes"),
+    Tool("scroll", READ_ONLY, "nothing to undo: it only moves the view"),
+    Tool("wait_for", READ_ONLY, "nothing to undo: it only waits and reads"),
+    Tool("back", READ_ONLY, "nothing to undo: it goes back one page"),
 )}
-KINDS = tuple(k for k in TOOLS if k != "look")  # the actions act() runs
+AUTOPILOT_KINDS = ("type", "select", "key", "open_app", "scroll", "wait_for", "back")  # a Driver runs these
+KINDS = tuple(k for k in TOOLS if k != "look" and k not in AUTOPILOT_KINDS)  # the actions act() runs
 FILE_READS = ("list", "stat", "search", "read_text", "size")
 FILE_CHANGES = ("move", "rename", "copy_file", "make_folder", "trash", "write_text", "empty_trash")
 FILE_KINDS = FILE_READS + FILE_CHANGES
@@ -611,6 +621,9 @@ async def run(turn, host, action: Action, tier: str) -> Result:
         res = await _files(turn, action, tier)
     elif action.kind in TERM_KINDS:
         res = await _terminal(turn, action, tier)
+    elif action.kind in AUTOPILOT_KINDS:  # a Driver's (autopilot/loop.py); never run by the shell or the overlay
+        res = Result("refused", {"reason": "driver_only"})
+        turn.tr.step(action.kind, {}, "refused:driver_only", tier=tier)
     elif action.kind == "setting":
         res = await _setting(turn, action, tier)
     elif action.kind == "click":
```

- Seven `Tool` rows (type, select, key, open_app, scroll, wait_for, back): `act()` and the gate look every tool up in `TOOLS` for its
  tier, so the autopilot profile's commands need rows; click, open_url and set_value are shared and unchanged.
- `AUTOPILOT_KINDS` and the `KINDS` filter: `KINDS` ("the actions act() runs") stays exactly as on main, so the existing
  `test_gate_tools` equality and everything that reads `KINDS` are untouched.
- The `run()` branch: a Driver, not the shell or the overlay, carries these out; if one ever reaches `run()` it is refused and
  traced instead of raising `ValueError`.

## For UIX-Z (requirements before any live use)

- **F227, worker route for `autopilot_decide` (hard gate before live use).** The worker (`worker/src/index.js routePlan`) doesn't know
  `x-oculiz-kind: autopilot_decide`; it falls into the generic text branch, whose first choice is free OpenRouter models. That
  branch must not see a page's text. Add a route first (Gemini then paid, zero-data-retention OpenRouter, never free or Workers
  AI), with a `tests/test_worker_routing.py` case. UIX-A did not touch the worker.
- Set `router.Request.autopilot` from `settings.autopilot_enabled()` in `session.py` (nothing sets it today).
- Connect UIX-C's profile switch: `autopilot.switches.connect_profile(profile_data)`.
- Build the real `Host` (cards, plan card, hand-offs, Guide ring, carry-on) and `DidSink` (`terminal/did.add`); `loop.TurnTraceSink`
  already writes the trace.
- Maybe promote `decide_failed` into `errors.py`.
- `match` in a plan step: decide whether anything should check it (F120's rule doesn't).
