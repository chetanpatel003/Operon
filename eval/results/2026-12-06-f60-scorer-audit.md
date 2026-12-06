# F60: the 13 failed Guide tasks in live-oculiz-flash-lite, audited (6 Dec 2026)

Every saved reply of `2026-12-06-live-oculiz-flash-lite` was replayed offline
(no model calls) with the scorer instrumented: for each target, the control
the reply's target resolved to (from `loop._target_control`) and the step the
simulated user expected next. Windows are from the recorded snapshot: ids are
the recording's window numbers, matched by name, kind and rect (logical
points are the recording's × 0.87).

## The scorer bug (9 of the 13)

When one reply says "click the field, then type" (`target(…)` then
`wait_for_user(…)`), the `wait_for_user` handler (`loop.py`, Script.run)
clears the walkthrough's target (`g.target`, `g.target_fp = None`). The
scorer read `STATE.guide.target_fp` **after** the turn, so it saw no
fingerprint, and `match(None)` is "wrong": `wrong_target` with 0 clicks,
before anything was compared. That is why **bf-name (Full name), bf-email
(Email) and fi-search (Search)** looked right in the saved replies but scored
wrong with 0 clicks: each of their replies ends with `wait_for_user`.

Fix (`tests/guide_eval.py`): the scorer records the fingerprint of each
target when it is drawn (wrapping `loop._target_fingerprint`) and scores that.
Tests: `test_a_target_then_wait_for_user_is_scored_on_the_ringed_control`
(bf-name, bf-email; both failed before the fix) and
`test_a_wrong_field_then_wait_for_user_stays_wrong`.

## Each task

| Task | The user's words | Target resolved to (id, kind, name, window) | Expected | Why it scored wrong | Rescored |
|---|---|---|---|---|---|
| bf-name | walk me through putting my name, Sam Demo, in this form | 29 edit "Full name", Safari form | Full name (edit) | scorer bug (target then wait_for_user) | incomplete: step right, run stopped there |
| bf-email | help me put my email, sam@example.com, in this form | 30 edit "Email", Safari form | Email (edit) | scorer bug | incomplete |
| bf-size | how do I pick medium as my T-shirt size here | 32 combobox "T-shirt size", Safari form | T-shirt size (combobox) | scorer bug | incomplete |
| bf-name-email | walk me through putting my name Sam Demo and my email … in this form | 29 edit "Full name", Safari form | Full name or Email (edit) | scorer bug | incomplete |
| fi-search | how do I search this folder | 17 button "Search", front Finder window (9829) | Search (button) or File menu | scorer bug | incomplete |
| fi-group-kind | how do I group the files in this window by kind | 28 button "Group" (window **behind**, 8632), then 22 menuitem "Kind" | Group, then Kind | scorer bug on the later turn | incomplete |
| dl-save-named | walk me through saving this document as Notes | 9 edit (the name field), then 16 button "Save", TextEdit sheet | name field, then Save | scorer bug | incomplete |
| dl-save-desktop | how do I save this to my desktop | 13 button "show more options", TextEdit sheet | Where: or show more options | scorer bug | incomplete |
| bf-updates | how do I sign up for updates on this form | 33 checkbox "Send me updates" (right), then 34 button "Submit" | nothing after the checkbox | the model went on to Submit, which the task doesn't ask for | wrong_target (model) |
| bf-submit | walk me through submitting this form | 29 edit "Full name", Safari form | Submit (button) | the model started filling the form instead | wrong_target (model) |
| fi-new-folder | how do I make a new folder here | 3 File, 21 New Folder (both right, folder made), then 40 button "…zoom the window" in the window **behind** (8632) | nothing more | a third reply gave raw coordinates (90, 72) that snapped to a control in the window behind (F61) | wrong_target (model + F61) |
| fi-list-view | walk me through switching this window to list view | 35 radio "list view" in the window **behind** (8632), already selected there | icon view (combobox) or View menu, front window | the reply picked a control from the window behind (F61); the scorer counted it as a harmless "selected" step, and the front window stayed in icon view | final_state (F61) |
| dl-dont-save | walk me through closing this without saving | 15 button "Cancel", TextEdit sheet | Delete (macOS's "Don't Save") | the model picked Cancel | wrong_target (model) |

"Incomplete" means the target was right, but the live run stopped there
(scored wrong), so there are no saved replies for the later turns: the
result is undetermined without new model calls, and it is not a pass.

Two things for you to judge (scorer left as is): bf-updates (is Submit part
of "sign up"? the task says only the checkbox), and bf-submit (the form is
empty; the task expects Submit straight away).

The scorer matches a target by name and kind only, not by window: fi-group-kind's
"Group" came from the window behind and still counted. F61's fix should make
that impossible rather than the scorer policing it.

## Rescored (no model calls)

| Saved run | Before | After F60 | Changed |
|---|---|---|---|
| live-oculiz-flash-lite (Oculiz AI, Flash-Lite) | 17/30 | **17/30** (ok 17, incomplete 8, wrong_target 4, final_state 1) | 8 wrong_target → incomplete |
| live-gemini-flash-lite (own Gemini key) | 17/30 (saved file) | **13/30** | 4 wrong_target → incomplete; the old scorer on today's code also gives 13/30 (see below) |
| live-baseline (Llama) | 6/30 | **6/30** | none |

The own-key Gemini run's saved 17/30 doesn't reproduce on today's code with
either scorer (13/30 both): ss-dark-red, bf-new-tab, sp-text-box and
dl-save-desktop change from ok. Not caused by this fix; listed as an open
finding. Files: `2026-12-06-replay-*-f60.{json,md}`.

## F61 (next commit): controls of the window behind are no longer sent

`session._front_group` keeps the window under the mouse and the active
window, each with its sheets and strips, plus open menus and popups. In the
Finder fixture, the "Downloads" window behind (its "list view" radio and
zoom button, which fi-list-view and fi-new-folder rang) is no longer in the
prompt (`tests/test_front_window_controls.py`). The reference replay stays
30/30. Replaying the saved Oculiz AI run under F61 gives 16/30: fi-path-bar
now finds its second step ("Show Path Bar") from the plan with no model
call, so its saved replies fall one turn out of step and run out
(incomplete, not a fail). Whether fi-list-view and fi-new-folder now pass
needs a live run (not done: it costs credits).
