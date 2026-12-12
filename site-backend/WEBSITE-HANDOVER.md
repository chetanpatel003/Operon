# oculiz.com: website and waitlist handover (13 Dec 2026)

## What is where
| Part | Where | How it goes live |
|---|---|---|
| Website | `site/` here. It is a copy of what is live; the live repository is `ShahbazAhmad21/oculiz-website` (GitHub Pages, `CNAME` oculiz.com) | A push to that repository's `main` publishes it. A change to `site/` here publishes nothing. |
| Waitlist and welcome email | `worker/src/index.js`, `worker/src/mail.js`, `worker/schema.sql`, `worker/wrangler.toml` | `npx wrangler deploy` in `worker/` |
| Team sheet mirror | `site-backend/waitlist.gs` (Google Apps Script) | Redeployed by hand in the Apps Script editor |

Bump the `?v=` numbers in the HTML when `site/css` or `site/js` change.

## Before you deploy the worker
- This branch joins two things that were apart: the live waitlist and welcome-email code, and the worker changes already on
  `main`. Deploying it ships both. Check that everything on `main` is meant to be live.
- `schema.sql` adds `waitlist.sheet_synced_at`. An existing D1 database needs the `ALTER TABLE` line at the end of that file
  run once. I have not checked whether that has been done, or whether the sheet-retry change is already deployed.
- The secret `ZOHO_SMTP_PASSWORD` (the mailbox app password) is set with `npx wrangler secret put`. It is not in the repository,
  and neither are the other secrets listed at the top of `wrangler.toml`.
- The D1 `waitlist` table is the source of truth; the Google Sheet is a mirror. Five sign-ups from 28 to 30 November are in the
  sheet only. Earlier sign-ups are deliberately not emailed (`welcome_tries = 6`); mark any you import the same way.

## Access you need from the owner
Write access to `ShahbazAhmad21/oculiz-website`, the Cloudflare account (Workers and D1), the Google Sheet and its Apps Script,
the Zoho mailbox, and the oculiz.com DNS.

## Tests
The worker tests load `index.js` as a plain script, so each harness stubs the `./mail.js` import.
`mail.js` has no tests of its own.
