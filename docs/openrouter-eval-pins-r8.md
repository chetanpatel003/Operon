# R8: OpenRouter for the eval pins (Autopilot Decide and Files)

Nothing is deployed, nothing live ran, and the UI executor stays OFF.

Branch `r8/openrouter-pins`, from main e7dc328, with main 248ae12 merged in. R8.5 (EVAL_DAILY_CAP) went first as its
own PR, #39 (`r8a/eval-daily-cap`), now merged; its tests are `tests/test_worker_eval_daily_cap.py`.

## Why

Chetan will add OPENROUTER_API_KEY to the worker. Before this branch, the key alone also switched on every designed OpenRouter fallback for real users: guide screens, look, files, job, autopilot_decide, a job's web search, and main-chat text. That must not happen as a side effect.

## R8.1: users unchanged

- `OPENROUTER_FOR_USERS`, in `wrangler.toml`, defaults to `"0"`.
- `orForUsers(env)` is true only with the key AND `"1"`. Unset counts as `"0"`.
- `routePlan` uses it for every OpenRouter step:
  - the zero-retention screen, files, job and autopilot lists;
  - the search route;
  - main chat's free, free-paid and Pro models.
- `aiChat`'s free-model counters follow the same switch.
- Only `pinnedPlan` (an eval account's pinned call) looks at the key alone.

**Test, with the key set and `"0"`:**
- 44 cases: guide, look and ask screens; query, files, job, search, autopilot (with and without a picture), main chat and website; Pro and Free; with every provider answering and with Gemini and Workers AI failing.
- Each case is identical to "no key": status, error code, the model that answered, credits, every call made and every counter bumped.
- No case calls OpenRouter.

**The designed routes:** `tests/test_worker_routing.py` and `tests/test_worker_autopilot_route.py` run with `"1"`, so they still check the designed routes. One test checks that `"1"` restores the fallback.

## R8.2: priced per model (`PINNED_MULT`, in code)

- The multipliers come from OpenRouter's public prices, in USD per million tokens (in / out).
- The reference is Flash-Lite there: 0.30 / 2.50 = 1.
- The rule takes the larger of the input and output ratios, rounds up, and is at least 1. So no mix of input and output tokens is billed below cost.

| Model | In / out | in ÷ 0.30 | out ÷ 2.50 | Multiplier |
|---|---|---|---|---|
| anthropic/claude-haiku-5.5 | 0.10 / 0.50 | 0.33 | 0.20 | **1** |
| openai/gpt-6-luna | 0.10 / 0.50 | 0.33 | 0.20 | **1** |
| openai/gpt-6.1-terra | 1.00 / 5.00 | 3.33 | 2.00 | **4** |
| openai/gpt-6.2-sol | 2.00 / 10.00 | 6.67 | 4.00 | **7** |
| google/gemini-3.5-flash-lite (OpenRouter) | 0.30 / 2.50 | 1.00 | 1.00 | **1** |
| Gemini direct: gemini-flash-lite-latest / gemini-flash-latest / gemini-3.8-flash | as now | | | **1 / 2 / 2** |

For a typical Decide call (about 3,000 tokens in, 100 out), the true cost ratios are:

| Model | True ratio |
|---|---|
| Haiku and Luna | 0.32 |
| Terra | 3.2 |
| Sol | 6.4 |

So the rounded-up multipliers cover each model's real cost.

A pinnable model missing from the table is refused: it is not pinned, and the header says `ignored: no price`. The call takes the account's normal route at its normal price, never Flash's rate.

The credit check before the call uses the same price. For example, Sol with 6 credits left today gets a 429 `daily_cap` before any call.

## R8.3: pinnable lists and Files' OpenRouter pin

- **`AI_MODELS_AUTOPILOT_PINNABLE`:** adds `anthropic/claude-haiku-5.5`, `openai/gpt-6-luna` and `openai/gpt-6.1-terra`.
- **`AI_MODELS_FILES_PINNABLE`:** adds `openai/gpt-6.2-sol`, `openai/gpt-6-luna` and `anthropic/claude-haiku-5.5`.
- **A Files pin with a `/`:**
  - It goes through `pinnedPlan`, as autopilot_decide's pin does: paid, never free, with zero data retention (`provider: {zdr: true, data_collection: "deny"}`).
  - It is counted on the same OpenRouter daily counter, `ai_or_screen`. A spent counter makes the call busy, with reason `budget` and no call made.
  - There is no fallback.
- **Free models:** a free model is never pinnable on Files. On Autopilot it already wasn't.
- **Pictures:** a pinned Files call never carries a picture. `runPlan` refuses it and makes no call. Users' calls are unchanged.

## R8.4: eval clients

- **`bakeoff.py` candidates:**
  - `haiku-5.5`: anthropic/claude-haiku-5.5, 1 credit a call. This replaces the placeholder (3 credits, "assumed").
  - `luna`: openai/gpt-6-luna, 1 credit.
  - `terra`: openai/gpt-6.1-terra, 4 credits.
  - They send no thinking header, because the worker passes a thinking level to Gemini only.
  - A test checks that every candidate's price equals the worker's `PINNED_MULT` and that its pin is in the pinnable list.
  - `--probe --model KEY` works for each.
- **`files_terminal_eval.py`:**
  - `--files-model` takes the OpenRouter ids.
  - `FILES_PIN_CREDITS` matches the worker, and a test checks it.
  - A model with no price is refused before anything runs.
  - The estimate uses the pinned model's price.
  - A live run expects the key the worker names the model by: the id itself for OpenRouter, `gemini-flash-lite` for gemini-flash-lite-latest.

## R8.5: eval daily cap (PR #39, merged 248ae12; live with 1500)

- `EVAL_DAILY_CAP = ""` (off).
- When set, an account in `AI_EVAL_ACCOUNTS` on a capped plan uses it instead of `PRO_DAILY_CAP` or `MAX_DAILY_CAP`.
- Nobody else changes, and the monthly allowance still applies.

## Estimates (credits)

| Run | Haiku 5.5 | Luna | Terra |
|---|---|---|---|
| One probe | 1 | 1 | 4 |
| Same 10 tasks, real executor (24 calls; ceiling 60) | 24 (ceiling 60) | 24 (ceiling 60) | 96 (ceiling 240) |
| All 70, real executor (259 calls; ceiling 600) | 259 (ceiling 600) | 259 (ceiling 600) | 1,036 (ceiling 2,400) |

The same 10 tasks are fl03, co01, in02h, ca02, lr01, sl01, ct01, ds02h, du01 and pa01.

Files eval live (112 prompts, budget rule):

| Run | Sol | Luna | Haiku 5.5 |
|---|---|---|---|
| One probe | 7 | 1 | 1 |
| Both dialects: 293 runs, 291 calls | 2,037 | 291 | 291 |
| PowerShell only: 138 runs, 135 calls | 945 | 135 | 135 |

Terra's 70 and Sol's Files run are both well over the 300 Pro cap. They need `EVAL_DAILY_CAP` (Chetan approved 1,500) or a split over several days.

## Commands (from `tests/`; by hand only, with Chetan's OK)

```
# probes (Autopilot)
python ui_executor_eval/bakeoff.py --probe --model luna
python ui_executor_eval/bakeoff.py --probe --model haiku-5.5
python ui_executor_eval/bakeoff.py --probe --model terra
# probes (Files)
python files_terminal_eval.py --mode live --probe --files-model openai/gpt-6-luna --max-credits 2
# same 10, one candidate
python ui_executor_eval/bakeoff.py --live --model luna --tasks fl03,co01,in02h,ca02,lr01,sl01,ct01,ds02h,du01,pa01 \
  --max-credits 60 --accept-estimate 24 --i-know-this-costs-credits
# all 70, one candidate
python ui_executor_eval/bakeoff.py --live --model luna --max-credits 600 --accept-estimate 259 --i-know-this-costs-credits
# Files eval, one candidate, PowerShell
python files_terminal_eval.py --mode live --dialect powershell --files-model openai/gpt-6-luna --max-credits 170
```

## wrangler.toml changes (all of R8)

- `EVAL_DAILY_CAP = ""`: from #39, already on main.
- `OPENROUTER_FOR_USERS = "0"`: new.
- `AI_MODELS_FILES_PINNABLE`: `gemini-3.8-flash,gemini-flash-lite-latest` becomes `gemini-3.8-flash,gemini-flash-lite-latest,openai/gpt-6.2-sol,openai/gpt-6-luna,anthropic/claude-haiku-5.5`.
- `AI_MODELS_AUTOPILOT_PINNABLE`: `gemini-flash-lite-latest,gemini-flash-latest` becomes `gemini-flash-lite-latest,gemini-flash-latest,anthropic/claude-haiku-5.5,openai/gpt-6-luna,openai/gpt-6.1-terra`.

**Deploy order:** deploy this branch's worker BEFORE adding `OPENROUTER_API_KEY`. With today's deployed worker, the key alone switches the user fallbacks on.

## Checks

- **Red on main e7dc328:** `tests/test_worker_openrouter_pins.py` and `tests/test_r8_eval_candidates.py` gave 87
  failed, 2 passed. That run still held the R8.5 cases, which have since moved to #39's file.
- **After merging main:**
  - worker and R8 tests: 194 passed;
  - full suite, run alone: 6,184 passed, 210 skipped;
  - smoke: free port 59818, temp data dir, fake brain; 200 with the token, 401 without, no traceback.
- **Other code that changed:** `backend/companion/context_windows.py` gained entries for the four new pinnable
  OpenRouter ids, because a test requires every worker model to have one. Haiku and Luna copy their OpenRouter
  windows; Terra and Sol are "unpublished: not checked yet".
- **Tests changed:**
  - `tests/test_worker_routing.py`'s harness runs with `OPENROUTER_FOR_USERS = "1"`: it checks the designed routes.
  - `test_ui_executor_eval.py` counts candidates as `len(CANDIDATES)`.
