# Oculiz Cloud — the hosted service behind Pro billing and OAuth sign-in

This is a **separate service from the desktop app**. It's the only thing
allowed to hold two kinds of secret an installed desktop app can never
safely keep: the master OpenRouter key behind Oculiz Pro (`billing.py`/
`proxy.py`), and Oculiz's own OAuth client secrets for "Sign in with
Google/Apple" and one-click "Connect Apps" (`oauth.py`) — an installed app
is trivially reverse-engineerable, so anything embedded in it should be
treated as public the moment it ships.

Free/BYOK users never talk to this service at all for AI routing — nothing
about that existing local-only experience changes. Sign-in and Connect
Apps route through here only for the specific providers Oculiz has its own
registered app for (see "Registering each provider" below); every other
provider still works exactly as before, via each user's own developer app
pasted into Settings.

## What's real vs. what needs your credentials

Every piece of code here is real, working, production-shaped logic — not a
stub. What's missing is **your** accounts with each of these services,
because I can't create any of them on your behalf (creating accounts and
moving real money are both outside what I'll do autonomously). Until you
supply them:

- `/healthz` reports `billing_configured: false` and `proxy_configured: false`.
- Checkout/webhook endpoints return a clear 503 ("Stripe isn't configured
  on this deployment yet") instead of pretending to work.
- The proxy endpoint returns a clear 503 ("Oculiz Pro model access isn't
  configured") instead of faking a response.
- `/oauth/managed` returns an empty list, so the desktop app's Settings UI
  shows the existing "paste your own developer app credentials" flow for
  every provider — never a fake "Sign in with Google" button that would
  fail the moment someone clicked it.
- Everything else — the database layer, token issuance, quota math,
  webhook signature verification, the OAuth state/ref exchange, the
  OpenRouter request/response shape — is fully exercised by
  `tests/test_cloud_billing.py`, `tests/test_cloud_proxy.py`, and
  `tests/test_cloud_oauth.py` against synthetic data, so it's provably
  correct independent of real credentials.

## Run it locally

```powershell
cd D:\Oculiz
pip install -r cloud\requirements.txt
uvicorn cloud.main:app --port 7900 --reload
```

Must run with `D:\Oculiz` as the working directory (or `PYTHONPATH`
including it) — `cloud/proxy.py` imports
`backend.clients.openrouter_client` to reuse the exact same model-list
parser and pricing data the desktop app's BYOK OpenRouter path already
uses, rather than a second copy that could quietly drift out of sync.

With no `.env` at all, the service starts, `/healthz` works, and you can
exercise the DB/quota/token logic directly. To test checkout end-to-end:

1. Create a **test-mode** Stripe account (or use an existing one's test
   mode — no real business verification needed for test mode).
2. Create a recurring "Oculiz Pro" Price in the test-mode dashboard, copy
   its `price_...` id.
3. Copy your test-mode secret key (`sk_test_...`).
4. `stripe listen --forward-to localhost:7900/webhooks/stripe` (Stripe
   CLI) prints a `whsec_...` for local webhook testing.
5. Fill those three into `.env` (copy from `.env.example`), set
   `OCULIZ_CLOUD_PUBLIC_URL=http://127.0.0.1:7900`, restart uvicorn.

To test the actual proxy call, you need a real (can be low-balance)
OpenRouter API key in `OCULIZ_MASTER_OPENROUTER_KEY` — OpenRouter has no
separate "test mode," but plenty of its models are free, so this can be
tested at zero cost by proxying to a free model id.

## Going live — what you need to do (I can't do these steps for you)

1. **A registered business entity** for the Stripe account, if your
   jurisdiction requires one for subscription billing (many do; check with
   Stripe directly or your own advisor — this isn't something I can assess
   for you).
2. **A real Stripe account**, switched to live mode, with a live "Oculiz
   Pro" Price and a live webhook endpoint pointed at your deployed
   service's `/webhooks/stripe`.
3. **A funded OpenRouter account** — the wallet Oculiz's margin comes out
   of. `PRO_MONTHLY_USD_ALLOWANCE` (currently $8/customer/period — pick a
   real number once you know your subscription price and target margin)
   is the hard cap protecting you from a single heavy user losing money on
   their own seat; it's a blunt instrument (a wall, not throttling), and
   worth revisiting once you have real usage data.
4. **Actual hosting** reachable from the public internet — I have no cloud
   infrastructure access from this environment. Any standard host works
   (a VPS, Fly.io, Render, Railway, a container on your own cloud account
   — this is a plain ASGI app, `uvicorn cloud.main:app`, nothing exotic).
   Point `api.oculiz.com` (or similar) at it, get it a real TLS
   certificate (almost every host above does this for you automatically).
5. **Move `OCULIZ_CLOUD_DB` off local SQLite** onto a persistent volume or
   a real Postgres instance before you have concurrent-write volume that
   matters — SQLite is genuinely fine for the first stretch of real users,
   not forever.
6. Point the desktop app's `OCULIZ_CLOUD_URL` (see
   `backend/pro_account.py`) at your real `https://api.oculiz.com` instead
   of the `http://127.0.0.1:7900` local-dev default, and rebuild.

## Registering each provider

Copy `cloud/oauth_credentials.json.example` to `cloud/oauth_credentials.json`
(gitignored) and fill in only the providers you've actually registered —
anything left out just falls back to BYOK, so you can add these one at a
time. The redirect URI to register with every provider below is the same
shape: `{OCULIZ_CLOUD_PUBLIC_URL}/oauth/{scope}/{provider_id}/callback` —
e.g. `https://api.oculiz.com/oauth/auth/google/callback` once deployed
(`http://127.0.0.1:7900/oauth/auth/google/callback` for local testing).

**No verification review needed — fastest to turn on:**

| Provider | Where to register | Notes |
|---|---|---|
| Notion | notion.so/my-integrations | Public integration, no review. |
| Dropbox | dropbox.com/developers/apps | Instant. |
| Box | app.box.com/developers/console | Instant. |
| Asana | app.asana.com/0/my-apps | Instant. |
| Canva | canva.com/developers/apps | Instant for the scopes this app requests. |
| Slack | api.slack.com/apps | Instant for the scopes registered (`channels:read`, `chat:write`, etc.) — Slack only reviews apps requesting elevated/enterprise scopes. |

**Needs a real Apple Developer account ($99/yr), no review queue:**

- **Apple** (`appleid.apple.com` — via your Apple Developer account): create
  a Services ID (this becomes `client_id`), enable "Sign in with Apple",
  register the redirect URI above, then generate a Sign-in-with-Apple key
  (gives you `apple_key_id` + a downloadable `.p8` — its contents are
  `apple_private_key`) and note your `apple_team_id` from the account's
  membership page.

**Needs Microsoft's app-registration + admin consent (usually fast, no
lengthy review for these scopes at normal usage volume):**

- **Microsoft 365 / Power BI / Microsoft Teams** (`portal.azure.com` →
  Microsoft Entra ID → App registrations): one app registration per entry
  above works, or share one and adjust scopes — Microsoft's Graph scopes
  used here (`Mail.ReadWrite`, `Files.ReadWrite.All`, etc.) are
  "work or school account" delegated permissions; each user consents for
  themselves on first connect, no separate Microsoft review needed unless
  you later publish this to Azure AD's app gallery.

**Needs Google's OAuth consent screen + verification for sensitive
scopes — budget real weeks, not hours:**

- **Google (Sign in with Google)** — identity-only (`openid email
  profile`) is a *non-sensitive* scope: register an OAuth client in
  [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
  (type "Web application", redirect URI as above) and it works immediately,
  no review.
- **Google Workspace (Connect Apps: Gmail/Calendar/Drive/Docs/Sheets/
  Slides)** — `gmail.modify` and `drive` are *restricted* scopes. Google
  requires: a published OAuth consent screen, a privacy policy URL and
  terms of service URL (host these on oculiz.com), a demo video showing
  the exact consent flow, and — for the most sensitive scopes — a third-
  party security assessment. This review has taken real developers
  anywhere from ~1 to 6+ weeks historically, and Google can request
  changes mid-review. Start this one early and expect to iterate; nothing
  about it can be shortcut from this codebase.

## Data this service stores

See the top of `cloud/db.py`. Deliberately narrow: customer id + email,
subscription status, a Pro bearer token, and per-request **usage_events**
(model id, token counts, computed cost) — never prompt or response
content. Prompts/responses for Pro-routed requests pass through this
service in memory during the request and are never written to disk here.

## Waitlist and referral leaderboard

`cloud/waitlist.py` powers the pre-launch signup on the marketing site
(`site/`). Endpoints live under `/waitlist/*` (join, profile, leaderboard).

- Queue order: each confirmed referral moves a member up 10 places; joining
  through a friend's link gives 5 places. Ties go to more referrals, then
  earlier signup.
- Abuse controls: disposable-domain block, Gmail dot/plus normalisation,
  per-IP rate limit, and a cap on referrals from one IP per referrer. With
  SMTP configured, a referral only counts after the friend confirms their email.
- Public leaderboard shows masked names only.
- To go live: deploy this service, then set `waitlistApi` (and `siteUrl`) in
  `site/js/config.js`. Env vars are listed in `.env.example`. Until then the
  site uses a local preview simulation on localhost and a mailto fallback
  on the live domain.

Note: the marketing site currently uses a plain email waitlist (no referral
links, ranks or leaderboard in the UI). It posts `{"email": ...}` to
`/waitlist/join` and ignores the rank in the response. The referral
endpoints stay available for when that is switched back on.

## Connected apps (Composio)

The desktop's **Settings → Connect Apps** talks to `/apps/v1/*` here (see
`cloud/apps.py`). Set `COMPOSIO_API_KEY` to the project API key from
https://platform.composio.dev — that's all: Composio's managed sign-in covers
Gmail, Google Calendar/Drive/Docs/Sheets, Slack, Notion, GitHub, Outlook,
Teams and ~1,000 more without registering an OAuth app per provider.

* Each Oculiz account is its own Composio user (`oculiz-acct-<account id>`),
  so connections never cross between people.
* The browser returns to the desktop's own page
  (`http://127.0.0.1:7842/apps/connected`) after signing in; any other
  callback URL is dropped.
* Disconnect only deletes a connection that belongs to the caller.

Until this service is deployed, a developer copy of the desktop can use a
Composio key directly (Connect Apps → Set up), stored in Windows Credential
Manager.
