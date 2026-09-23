# Sign-in and Connect Apps — how the Oculiz-managed path works

Extends the exact mechanism `PRO_TIER.md` describes for billing to
sign-in (Google/Apple) and the 9 "Connect Apps" providers (Gmail,
Excel/Word/PowerPoint via Microsoft 365, Slack, Notion, Dropbox, Box,
Asana, Canva, Power BI, Teams) — one generic OAuth-mediation mechanism in
`cloud/oauth.py`, reused for all 11 providers via the same
`backend/oauth_registry.py` definitions the BYOK path already used.

## What changed

**Before**: every provider — including "Sign in with Google" — required
the user to register their own developer app and paste a client ID/secret
into Settings. Real, working OAuth, just with real setup friction on every
single provider, for every single user.

**Now**: for any provider Oculiz has registered its own app for (tracked
in `cloud/oauth_credentials.json`, empty by default — see below), the user
gets a plain "Sign in with Google" / "Connect Gmail" button with **zero**
setup. Providers Oculiz hasn't registered yet keep working exactly as
before — same paste-in UI, same BYOK flow, nothing removed.

## The flow (two browser redirects, no in-app webview)

1. Desktop app asks the cloud service to start the flow, gets back a real
   authorize URL built with Oculiz's own client_id and the cloud service's
   own callback as the `redirect_uri` (has to be static and pre-registered
   with the provider — a desktop's `127.0.0.1:<random port>` can't be).
2. User authenticates on the real provider's site — Google's, Apple's,
   whichever.
3. Provider redirects to the cloud service, which exchanges the code using
   Oculiz's secret (never sent to the desktop), then redirects the browser
   a *second* time to the desktop's own loopback callback, carrying a
   short-lived opaque `ref` — never raw tokens in a URL.
4. Desktop's loopback callback resolves that `ref` once (see
   `cloud/oauth.py::resolve` — literally one-shot, replay-proof) and acts
   on the result locally:
   - **Sign-in**: `backend/account.py::upsert_oauth_user` — the local
     account itself stays 100% local either way; only the OAuth dance was
     mediated.
   - **Connect Apps**: `backend/oauth_engine.py::save_managed_tokens` —
     stored in the exact same local slot BYOK app tokens use, tagged
     `managed: true` so a later refresh knows to go back through the cloud
     service (it holds the secret) instead of refreshing locally.

## Turning a provider on

Nothing to build — this is entirely a matter of registering a real app
with each provider and dropping the resulting credentials into
`cloud/oauth_credentials.json`. See `cloud/README.md`'s "Registering each
provider" section for exactly where to register each one, and which ones
need real review time:

- **No review, minutes to set up**: Notion, Dropbox, Box, Asana, Canva,
  Slack (for the scopes registered here).
- **Real developer account, no review queue**: Apple (needs a paid Apple
  Developer account + a Sign-in-with-Apple key), Microsoft 365/Power
  BI/Teams (an Azure app registration).
- **Real review process, budget weeks**: Google Workspace's sensitive
  scopes (`gmail.modify`, `drive`) need Google's OAuth verification —
  consent screen, privacy policy + ToS hosted on oculiz.com, a demo video,
  possibly a paid security assessment. Sign-in-with-Google itself
  (identity-only scopes) needs none of that and works immediately once
  registered.

## Tested this session

`tests/test_cloud_oauth.py` (10 tests) covers state/PKCE handling, the
one-shot ref exchange, every error path (unknown state, cancelled consent,
failed token exchange), and — caught by the tests themselves — a real bug
where a BOM-prefixed credentials file (which Windows Notepad writes by
default) silently failed to load. Verified live end-to-end against the
actual running cloud + desktop services with a placeholder Google
credential: `/oauth/managed`, `/api/auth/providers`'s `oculiz_managed`
flag, and the actual authorize-URL construction all confirmed correct —
a genuine, well-formed `accounts.google.com` URL with the right scopes and
a valid PKCE challenge, everything short of the real client secret Google
would check.

**Not tested**: an actual completed sign-in against real Google/Apple/
Microsoft/etc. servers — that needs your registered apps, which I can't
create on your behalf. See `cloud/README.md`.
