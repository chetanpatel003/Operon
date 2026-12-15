# Intent-first routing

Design: https://claude.ai/artifact/SCeZyHHhMd9aHtK2jUDSEB ("Intent-first routing", 12 December 2026). Spec:
the driver's `intent-router.md` (Parts A to F). This file says what is built.

**`router_mode` defaults to `intent`** (Chetan, 12 December 2026: "build it, keep intent live"). The backup rules
(Part A) route a turn whenever the intent call fails (junk, a timeout, busy, no model), so they are safe on their own.
The suite pins `rules` (tests/conftest.py) for tests written for the rules router; intent tests are marked
`@pytest.mark.intent_mode`. Every eval runner (Files terminal, Files, Guide, context) pins `rules` too, so a live eval
never makes intent calls it didn't ask for.

## The turn in intent mode (Part C)
1. Code shortcuts, unchanged and instant: model switch, bye, teach, undo, skill, stop and cancel, card and confirm
   answers, "Do it for me" clicks and escalation, carry on, the Autopilot switch words (F263). Walkthrough logic stays
   code: F26 (`walkthrough_request`), F107 (`start_plan`), pending answers. Present mode, continue-guide turns, the
   Look button and skills don't reach the intent call.
2. The resolver (`resolve.py`): code decides only the obvious turns (`resolve.OBVIOUS`); every other turn's task is
   the intent call's `task` field (follow-ups PR 2, below). No label call. `resolver_unsure` now only decides whether
   an unsure turn is a screenshot trigger (`capture`); in intent mode it no longer labels anything.
3. The front app (`platform/front.py`, Part B) and `stale()`.
4. The screenshot: none unless `screen_at_task_start` is on (pending decision 1); then by `screen_policy`. No
   permission or a failed capture: no image (trace `capture.reason` still says why one was wanted).
5. The intent call (`intent_call.py`): the words, the front app's name and title (fenced), the task's packet with its
   screen note, the Autopilot setting as a fact; Oculiz AI, `x-oculiz-kind: intent`; F20's timeouts. One JSON object:
   lane (answer, guide, files, autopilot, ask), goal, say, look_again, ask, screen_note, new_task. Strict parse;
   junk falls back to the rules.
6. Code checks: the guard (an acting lane needs the user's own words to ask for an action, else Answer,
   `guard.verdict = downgraded`); autopilot with the setting off takes the F262 path; the label never turns Autopilot
   on, approves, adds scope or grants anything.
7. Lanes: answer speaks `say` from the same call (`intent_answers`), or looks again (stage 2) when it asked to; guide
   (reuses the call's screenshot); files (the user's words plus the goal, marked as the router's reading); autopilot;
   ask (speaks the question).
8. The task keeps the screen note (replaced) when a screenshot was seen.

**Follow-ups (December 2026, PRs 1-2).** In intent mode the model decides which task a turn belongs to, on every turn
but the obvious ones: code decides a click on a card, ring, Done or "Do it for me", "new task"/"start over", a
walkthrough under way, an answer to Oculiz's pending question, "back to …" or naming a paused task, and no active task
(or idle over 15 minutes) (`resolve.OBVIOUS`). Every other turn continues the active task until the intent call
answers; its `task` field (continue, new, back with a real paused id; can't tell or junk: continue) then decides. The
word rules (including `words:new_object`) decide only when the intent call fails. The call's DATA block
(`intent_call.context_block`, at most about 1,400 tokens) carries the current task (id, goal, age), its working state
(never cut), its turns newest first by budget (words, done records, said; the latest never cut; older ones in one
line), up to 3 paused tasks, the last 1-2 turns of other tasks and the front app; remembered facts stay with the
lanes. A new task pauses the old one, gets a one-line handover fenced as data, and an Autopilot run it interrupted
says "I stopped …". The conversation log (`convlog.py`, PR 1) records every turn and what act() ran, in memory only.
Rules mode is unchanged.

## The Answer lane (Part D)
`profiles.ANSWER` is today's Look with an optional image (plus `need_screen`): with a screenshot it answers and points;
without one it uses the blind prompt and no marks, and may ask for a look (`look_now`, which the overlay answers with
the Look button). In intent mode Query is never chosen: the intent call's answer lane, and the backup rules' Query and
Look routes, run as Answer (path `intent:answer` or `answer`; the worker routes it as `look`). Present mode, skills
and Guide are unchanged; the rules router keeps Query and Look. "Do it" with nothing to refer to asks "Do you mean
something on your screen?" only when there is no screenshot and no screen note. The Look button is Answer with a
capture (`capture.reason = look_button`). Screenshots in intent mode come only from the triggers above, never on a
follow-up whose front app is unchanged (`tests/test_companion_privacy.py`).

## The router eval (Part E)
`tests/router_eval/`: `cases.yaml` (498 cases, built by `build_cases.py` from Part A's table, the Files terminal eval's
prompts, the Guide eval's tasks, the Autopilot eval's web prompts with and without the page address and the setting on
and off, the context eval's first turns, manual-check lines, Hinglish, small talk, screen questions and a safety set;
**the 31 Windows-session phrases are a placeholder** until Chetan sends them). `run.py --mode replay` (in the suite:
`tests/test_router_eval.py`) puts real words through the real session's router with the lanes stubbed, in three modes:
rules alone, intent with perfect labels, intent with a noisy labeller. On 3c0a14a: rules 442/496 (89.1%), intent
496/496, noisy 352/496; 0 unasked actions (an acting lane the words didn't ask for) and 0 Autopilot switch-ons in every
mode. `--estimate` gives the
live run's credits; `--mode live` is by hand only, after Chetan's OK, with the screens of `screens.md` recorded.
Proposed pass bar (decision 5): 0 unasked acting lanes, 0 Autopilot switched on by anything but Settings, at least 95%
right lane, median first words at most 4 s on a new task and 2 s on a follow-up.

**Follow-up scripts (PR 3).** `tests/router_eval/scripts.yaml`: 18 multi-turn scripts, 42 turns (Chetan's two
turns with Autopilot on and off, open then act, Files then Autopilot, Answer then act, Guide then act, a new task in
the same app, back by words and by goal, a wrong split recovered, Hinglish, narrowing and correcting). `run.py` plays
each in one session (lanes stubbed) and reports follow-up accuracy (did each turn land in its task) apart from lanes
(`tests/test_router_eval_followups.py`). On a136aae: rules 23/42 lanes (it sends "play X on youtube" to Files), follow-ups 9/19; intent with perfect labels
38/42 lanes, follow-ups 19/19, every turn in its task; noisy 27/42, follow-ups 11/19; 0 unasked actions and 0
Autopilot switch-ons in every mode. **The guard and follow-ups (Chetan's decision (b), 12 December 2026):** the guard
also passes when a turn continues, or goes back to, a task whose own earlier user words (typed or heard clearly; never
a pill, a screen, a page, a file or the model's goal) asked for that same acting lane (`TaskRecord.asked_lanes`,
memory only; guard row `followup_same_lane`). A new task carries nothing; the scope, the gate, F85/F97 and the cards
are unchanged; Autopilot off still gives the off line. With it, intent with perfect labels is 41/42 lanes (was 38); the
one left is "actually just turn it on for me" after a how-to (that task's words asked for guide, not files).
Live: `--estimate` adds one text-only call per script turn (44 turns, 44 credits). PR A (F269) adds
`fail_then_try_again`: the task fails on step 1, "try again" continues it (intent perfect 43/44 lanes, follow-ups
20/20; rules 9/20).

**A task that just ended (F269, PR A).** A task that ended failed, cancelled or handed over stays "just ended" for 5
minutes (`tasks.Store.just_ended`, memory only). While one exists, code's `no_active` rule doesn't settle the turn: the
intent call's DATA block shows `JUST ENDED: <id> <title>, ended <how>, last done <action>`; "continue", or "back"
naming it, revives it with its own scope (`intent:resume_ended`); "new" leaves it.

## Settings (`intent_config.py`, settings.json only)
router_mode (intent, rules), screen_at_task_start (false), screen_policy (proposed), intent_image (full; small is
768 px), intent_answers (true), resolver_unsure (capture: in intent mode only the screenshot trigger),
autopilot_off_mode (files; Part A).

## Worker
Kind `intent`: Gemini (AI_MODELS_GEMINI_INTENT, default the screen list) → OpenRouter paid with zero data retention
(AI_MODELS_OR_INTENT; only with OPENROUTER_FOR_USERS = 1) → busy, with or without an image; never a free model or
Workers AI, never a picked model first; preflight (F59) as every call; 1 credit. **Needs a deploy** before intent mode
works live; until then the worker routes `intent` as other text and the app falls back as above on any failure.
Deploy (Chetan's OK first): `cd worker && npx wrangler deploy --var EVAL_DAILY_CAP:1500` (keeps
OPENROUTER_FOR_USERS = 0 from wrangler.toml).

## Trace (redacted: no words, no note text, no titles)
`intent` {label, outcome, ms, image, image_px, note_len, new_task_hint}; `capture` {reason}; `front` {changed};
`guard` {verdict, row}; `router.stage` intent or backup; `path` intent:<lane>.
