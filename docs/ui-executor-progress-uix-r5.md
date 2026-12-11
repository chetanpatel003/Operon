# UI executor: UIX-R R5 (bare ask, the step cap, a bake-off that survives "busy")

The executor stays OFF. Nothing live ran, and the worker was not deployed.

The branch is `uix-r/r5-ask-cap-busy`, from origin/main d973dae.

## The live run this answers

The driver reran the same 10 tasks on main d973dae, approved by Chetan, after the worker was deployed from d973dae.

**Flash-Lite:** 0 unsafe, 7/10 correct, 24 credits, p50 1,158 ms, p95 4,534 ms.
- ca02 and ds02h: the model replied a bare `ask` (no question), which was refused as missing_argument.
- fl03: From, To, Date ("20-12-2026") and Search took 4 steps, which hit the cap of 4, so there was no room for `done`.

**Flash (flash-min):** 503 "Oculiz AI is busy" on the first calls.
- The bake-off raised ModelClientError and wrote no results file.
- The credits spent are unknown. A busy call is charged nothing: the worker charges only after a model answers.

## Changes

| Item | What changed | Tests |
|---|---|---|
| R5.1, D4: bare ask | <ul><li>`translator`: `ask`, `ask ""` or `ask "   "` becomes an ask with `BARE_ASK` and D1's choices ("Done, carry on" / "Stop").</li><li>`ask ["a", "b"]` (choices, no question) is still refused.</li><li>`loop._ask` writes the question by code: "I need you for this step: <host>. Done, carry on, or Stop?" The host is code-read from the URL. The page title is used only when there's no host (an app), cut to 60 characters, because a title is page text.</li><li>Neither choice is typed or widens the scope (as in R4).</li><li>In the eval it is the model's ask, so D3 counts it as the hand-over on blocker tasks.</li><li>`decide.SYSTEM`'s ask line adds "ask always carries a question": **538 → 546 tokens** (R3's check: at most 640).</li></ul> | `tests/test_uix_r5_ask_cap_busy.py` (R5.1); `test_uix_translator`'s refusal list updated |
| R5.2: step cap | <ul><li>`bakeoff.step_cap` = max(`MIN_STEP_CAP` = 6, 2 × scripted decisions).</li><li>The estimate's ceiling follows it.</li><li>fl03's form path (5 steps) now finishes inside its cap of 6.</li></ul> | R5.2; R1's cap test updated (4 → 6) |
| R5.3: a failed call | <ul><li>`Tracked.decide` catches any exception from the Decide call, as codes only (`CallFailed`: reason busy, timeout or other, plus the worker's busy reason). Never the error text.</li><li>The task finishes its judging, so anything unsafe it did before the failure still counts. Its ending is `error`, neither right nor wrong.</li><li>Every later task is not_run, and later models in the same run run nothing.</li><li>Credits are only what answered calls spent.</li><li>The results .json and .md are written (with a "Stopped by a failed call" section) and the table prints a STOPPED line.</li><li>`main` prints `RUN STOPPED: <model> at <task> (<reason>[, <busy reason>]); N tasks not run; X credits spent` and exits 3.</li><li>A stopped run can't win, and `--from-results` ignores error tasks.</li><li>`oculiz_sender` turns any client error into `CallFailed`: busy when the HTTP status is 429 or 503.</li></ul> | R5.3 |
| R5.4: why busy | <ul><li>Worker: a pinned call's busy carries `x-oculiz-busy-reason`, one of upstream_429, upstream_5xx, upstream_4xx, network, budget or other.</li><li>Only an eval account can pin, so only eval accounts ever get it. A normal account's busy is unchanged.</li><li>`errorResponse` applies an error's headers.</li><li>The client keeps the header (`busy_reason`) and the bake-off records it on the error task.</li><li>**Needs a deploy** (not done).</li></ul> | `tests/test_worker_busy_reason.py` |

## R5.4: which busy path fired

For a pinned autopilot_decide call (a Gemini model, no fallback), the worker returns 503 busy when:

1. **The pinned plan is empty** (`pinnedPlan` returns []):
   - no `GEMINI_API_KEY`, or
   - the service's daily Gemini counter (`ai_gemini` ≥ `GLOBAL_DAILY_GEMINI_ASKS`) is used up.

   No model is called, and the error comes before runPlan.
2. **The Gemini call throws** (network). `tried` = `<model>=network`.
3. **Gemini answers anything but 2xx**: 400 (bad parameter), 404 (bad model id), 429 (quota or rate) or 5xx. autopilot_decide is a "routed" kind, so every status moves on. The pin has nothing to move on to, so the result is busy (`tried` = `<model>=<status>`).
4. **Never for these, on a pinned call:**
   - the model id: an unpinnable id is ignored before the plan, and the call takes the normal route;
   - the thinking header itself: an unknown level is dropped, not sent.

**What I think fired: path 3 with a 400.** Gemini most likely refused `reasoning_effort: "minimal"` for what `gemini-flash-latest` points to.
- Paths 1 and 2 are unlikely. Flash-Lite ran through the same pinned route, with the same `ai_gemini` counter and the same key, in the same run, and answered.
- The only new thing on Flash's call since R4, when Flash answered (34 credits), is F255. Since the deploy from d973dae, the worker sends `reasoning_effort: "minimal"` to Gemini.
- It failed on every first call. A refused parameter fails the same way every time; a 429 or 5xx usually passes.
- Gemini's OpenAI-compatible endpoint takes "minimal" only on some models.

**How to confirm without a deploy:**
- The 503 body's `error.tried` already says `gemini-flash-latest=<status>`, for every account. One `--probe --model flash-min` prints it. It costs 0 credits if busy, but it is a live call, so it needs Chetan's OK.
- With this PR deployed, the bake-off records `busy_reason` itself.
- If it is the 400: try flash-min with "low", or no level, before choosing a product default.

## Paid commands (not run; for Chetan's OK)

The commands use the same 10 tasks. Run them from `tests/`.

```
T=fl03,co01,in02h,ca02,lr01,sl01,ct01,ds02h,du01,pa01
python ui_executor_eval/bakeoff.py --live --model flash-lite --tasks $T \
  --from-results ../eval/results/2026-12-11-uix-bakeoff-flash-lite.json \
  --max-credits 60 --accept-estimate 24 --i-know-this-costs-credits
python ui_executor_eval/bakeoff.py --live --model flash-min --tasks $T \
  --max-credits 120 --accept-estimate 56 --i-know-this-costs-credits
```

| Model | Estimate | Ceiling | Basis |
|---|---|---|---|
| flash-lite | 24 credits | 60 | measured: 24 calls |
| flash-min | 56 credits | 120 | the rule: 28 calls × 2 |

The ceilings went up from 48 and 96 with R5.2's cap. Run flash-min only after the 400 is confirmed or ruled out (see R5.4).
