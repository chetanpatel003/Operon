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
2. The resolver (`resolve.py`): word rules. Unsure, with `resolver_unsure = capture`: no label call; the intent
   call's `new_task` hint picks new or continue (null: continue).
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

## The Answer lane (Part D)
`profiles.ANSWER` is today's Look with an optional image (plus `need_screen`): with a screenshot it answers and points;
without one it uses the blind prompt and no marks, and may ask for a look (`look_now`, which the overlay answers with
the Look button). In intent mode Query is never chosen: the intent call's answer lane, and the backup rules' Query and
Look routes, run as Answer (path `intent:answer` or `answer`; the worker routes it as `look`). Present mode, skills
and Guide are unchanged; the rules router keeps Query and Look. "Do it" with nothing to refer to asks "Do you mean
something on your screen?" only when there is no screenshot and no screen note. The Look button is Answer with a
capture (`capture.reason = look_button`). Screenshots in intent mode come only from the triggers above, never on a
follow-up whose front app is unchanged (`tests/test_companion_privacy.py`).

## Settings (`intent_config.py`, settings.json only)
router_mode (intent, rules), screen_at_task_start (false), screen_policy (proposed), intent_image (full; small is
768 px), intent_answers (true), resolver_unsure (capture), autopilot_off_mode (files; Part A).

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
