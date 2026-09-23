# Oculiz Pro — how it works

Two tiers, and Free users are completely unaffected by any of this:

- **Free (BYOK)** — unchanged. Your own API keys, stored in the OS
  keychain, requests go straight from your machine to the provider. No
  Oculiz server involved at all.
- **Pro** — pay Oculiz, get Claude/GPT/Gemini/Grok/Llama/and more without
  managing any provider key yourself. This *does* talk to a real Oculiz
  server, because the alternative — embedding a master key in the desktop
  app — would leak it to every installed copy within hours.

## The pieces

```
D:\Oculiz\
  cloud/          The hosted service (separate deployable, NOT run on a
                   user's machine). Holds the master OpenRouter key, Stripe
                   billing, per-customer usage metering. See cloud/README.md
                   for exactly what's real vs. what needs your credentials.

  backend/
    pro_account.py            Local Pro-token storage (OS keychain) + calls
                               to the cloud service (checkout, status).
    clients/oculiz_pro_client.py   A normal ModelClient, like every BYOK
                               provider — calls the cloud proxy instead of a
                               provider directly. The router treats it
                               identically to any other connected tool.
    main.py                    /api/pro/checkout/start, /api/pro/callback,
                               /api/pro/status, /api/pro/disconnect.
    capability_registry.py     "oculiz_pro" tool entry; connected only when
                               a locally-stored Pro token resolves to an
                               active subscription (cached 60s).

  frontend/
    Settings → Oculiz Pro panel: upgrade button (Free), usage bar + disconnect
    (Pro). index.html / app.js / style.css.
```

## The upgrade flow

Same loopback pattern every OAuth "Connect App" in this codebase already
uses — no in-app webview, no pasted tokens:

1. User clicks "Upgrade to Oculiz Pro" → desktop app calls the cloud
   service, gets a Stripe Checkout URL, opens it in the system browser.
2. User pays. Stripe redirects the browser to
   `http://127.0.0.1:7842/api/pro/callback?session_id=...` — the desktop
   app's own loopback address, not a public URL.
3. The desktop app's callback asks the cloud service to verify that
   session was genuinely paid and exchanges it for a Pro bearer token,
   which it stores in the OS keychain (service `oculiz_pro`) exactly like
   every other credential in this app.
4. From then on, `OculizProClient` presents that token on every proxied
   request; the cloud service checks subscription status + this period's
   usage before ever spending Oculiz's own money calling a model.

## Where the router puts it

`FALLBACK_ORDER` in `backend/capability_registry.py`: a user's own BYOK
keys first (free to Oculiz, respects what they're already paying for
directly), then Oculiz Pro, then local Ollama last. A Pro subscriber who
also has their own Claude key keeps using that key for Claude-shaped
requests — Oculiz Pro only spends the subscription's margin when there's
no cheaper option already connected.

## What's genuinely tested vs. what needs your credentials

Tested this session, with a real (not mocked) end-to-end run: cloud
service booted locally, a fake-but-structurally-real Pro customer seeded
directly in its database (bypassing Stripe, which needs your account), its
token stored in the real local Windows keychain, and confirmed through the
actual running desktop backend that `/api/pro/status`, `/api/capabilities`,
and the router's manual-override path all correctly show Oculiz Pro
connected with real usage numbers and a real live OpenRouter model list.
20 automated tests (`tests/test_cloud_db.py`, `tests/test_cloud_billing.py`,
`tests/test_cloud_proxy.py`) cover the DB layer, Stripe webhook signature
verification (valid + forged), and the quota-enforcement gate.

**Not tested, because I don't have the credentials**: an actual Stripe
Checkout payment completing for real, and an actual OpenRouter completion
through Oculiz's own funded key (the proxy correctly refuses with a clear
503 without one — see `cloud/config.py::proxy_configured()`). See
`cloud/README.md`'s "Going live" section for exactly what you need to
supply.

## Privacy

The cloud service stores customer id/email, subscription status, and
per-request **usage metadata only** (model id, token counts, computed
cost) for quota enforcement — never prompt or response content. See
`cloud/db.py`'s schema comments and `cloud/README.md`'s "Data this service
stores" section.
