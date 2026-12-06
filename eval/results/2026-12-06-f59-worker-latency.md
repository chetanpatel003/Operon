# F59: where Oculiz AI's worker adds time on a screen turn (6 Dec 2026)

Measured from the Mac in India against the deployed worker (companion/p7-files),
with the script in the session's scratchpad: free requests that stop at each
stage (12 rounds, interleaved, one kept-alive connection), then 6 real screen
turns (Gemini Flash-Lite, a 1440×900 JPEG, 67 KB; 6 credits). No code changed.

Requests from here land at Cloudflare's **Marseille** site (cf-ray `MRS`).

| Stage | How it was isolated | p50 | Adds |
|---|---|---|---|
| Edge round trip | `GET /healthz` (no D1) | 198 ms | 198 ms |
| Sign-in (`identify`: sha256 + 1 D1 read) | POST with a bad token → 401 | 359 ms | +161 ms |
| Sign-in + credits (`creditState`: 2 D1 reads in a row on Pro) | `GET /ai/status` | 677 ms | +318 ms (2 × ~160) |
| Budget counters (`usedGlobal`, 2 reads in a row) | `GET /ai/v1/models` | 512 ms | +314 ms (2 × ~160) |
| Body upload, 300 KB vs 1 KB | POST that isn't JSON → 400 after `readJson` | 814 vs 356 ms | +458 ms (range 529–2197) |
| New HTTPS connection | fresh client + `/healthz` | 1535 ms (min 429, one 25 s) | +230 ms to +1.3 s |
| Real screen turn, fresh connection | `x-oculiz-kind: guide`, short answer | 2.2–2.6 s to first token | — |

Each D1 query costs about 160 ms from Marseille, so the database is far from
that site. On a screen turn the worker waits on four D1 round trips one after
another before it calls Gemini: `identify` (1), `creditState` (2 on Pro, 1 on
Free), then the four budget counters (in parallel, 1). That is about
**640 ms** before the model starts. Writes (`bump`, `spendCredits`, the token's
`last_used`) run in `waitUntil` and add nothing.

**Streaming vs buffering:** the worker passes Gemini's body straight through
(`new Response(r.body)`), so it doesn't buffer. Gemini's OpenAI-compatible
stream sent a 150-word answer 130 ms after its first token. Guide replies are
short, so streaming isn't where the time goes.

**The app's side:** `OculizAIClient` makes a new `AsyncOpenAI` client for
every call, so every turn opens a new TLS connection to Marseille: at least
about 430 ms, and much more when the network is slow (that is where the 1.5 s
p50 and the 25 s outlier come from).

Rough budget for a 2.4 s screen turn: connection 0.4–1.3 s, edge 0.2 s, D1
0.64 s, image upload ~0.1 s, Gemini (Marseille → Google) the rest.

## Proposed fix (not done; for the next phase)

1. **Take D1 off the critical path:** start the Gemini call at once and check
   sign-in, credits and budgets alongside it; if a check fails, abort the
   model call and answer 401/429 as now. Saves about 640 ms. The credit check
   then can't stop one call already sent; spending stays exact, since credits
   are charged after the answer as today.
2. **Or at least one round trip, not four:** one `env.DB.batch` with the token
   and account, the period and daily credit counts and the four budget
   counters (D1 runs a batch in one round trip). Saves about 480 ms with no
   change in behaviour.
3. **Keep one connection in the app:** reuse a single HTTP client (keep-alive)
   for Oculiz AI across turns, and open it when the talk key goes down. Saves
   0.4–1.3 s on most turns.
4. **Where D1 lives:** with D1 read replication (Sessions API), the reads in 1
   and 2 are served near the worker. Worth trying after 1–3.
5. **The Marseille routing** is how Cloudflare's network routes this
   connection to a workers.dev address; a custom domain or a paid Cloudflare
   feature could change it. Not code; listed so it's on record.

Expected: 1 + 3 bring a Guide turn's first token from ~2.4 s to ~1.2–1.5 s
from here, close to the 1.7 s first line measured with a direct Gemini key.

## Done (6 Dec 2026, later): fixes 2 and 3

- **Worker: one D1 round trip.** `preflight()` reads the account by token,
  its day and month credit counts and the budget counters in one
  `env.DB.batch`; `aiChat` and `/ai/status` use it. Every check still
  happens before any model call (no token, an unknown token or no credits
  never reach a model: `tests/test_worker_preflight.py`). The body uploads
  while that round trip runs. In the D1 stub, the reads before the model
  went from 7 (Pro; 6 on Free), four round trips in a row, to 1.
  Expected: about 480 ms off every Oculiz AI call from here. The free check
  after the deploy: `GET /ai/status` (it was 677 ms p50; it should be
  about 360 ms).
- **App: one kept-alive connection** (`backend/clients/oculiz_conn.py`),
  opened when the talk key goes down or the type box opens. Measured free
  (`GET /ai/status` at turn start, 12 interleaved rounds, the deployed
  worker): new connection per turn p50 1359 ms (921–4954); warmed shared
  connection p50 922 ms (810–2106). About 440 ms off at the median, and the
  slow tail mostly gone.
- Not done: fix 1 (checks alongside the model call), by your rule that no
  unauthenticated caller may reach Gemini.
