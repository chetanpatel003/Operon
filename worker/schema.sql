-- Oculiz server database (Cloudflare D1). Small on purpose: who someone is,
-- their sign-in tokens, and how much of the free allowance they've used.

CREATE TABLE IF NOT EXISTS accounts (
  id          TEXT PRIMARY KEY,           -- random id; also their Composio user id suffix
  google_sub  TEXT UNIQUE,                -- Google's stable id for the person
  email       TEXT,
  name        TEXT,
  plan        TEXT NOT NULL DEFAULT 'free',
  created_at  INTEGER NOT NULL,
  composio_session     TEXT,              -- reused Composio session (they last a while)
  composio_session_at  INTEGER,
  pw_hash     TEXT,                       -- email accounts: sha256(salt, scrypt(password) from the app)
  pw_salt     TEXT,
  recovery_hash TEXT,                     -- sha256 of the one-time recovery code
  profile     TEXT                        -- JSON: name, nickname, dob, use_type, goals, onboarded_at
);
CREATE INDEX IF NOT EXISTS accounts_email ON accounts(email);

-- Sign-in tokens the desktop app holds. Only a SHA-256 hash is stored.
CREATE TABLE IF NOT EXISTS tokens (
  token_hash  TEXT PRIMARY KEY,
  account_id  TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  created_at  INTEGER NOT NULL,
  last_used   INTEGER
);
CREATE INDEX IF NOT EXISTS tokens_account ON tokens(account_id);

-- Google sign-in in flight: state -> where to send the browser back to.
CREATE TABLE IF NOT EXISTS signin_states (
  state       TEXT PRIMARY KEY,
  return_url  TEXT NOT NULL,
  created_at  INTEGER NOT NULL
);

-- One-time hand-over codes: the browser brings a ref to the desktop app,
-- which swaps it for the token (so the token never sits in a URL).
CREATE TABLE IF NOT EXISTS signin_refs (
  ref         TEXT PRIMARY KEY,
  token       TEXT NOT NULL,
  created_at  INTEGER NOT NULL
);

-- Usage counters: per account per period (day "2026-11-29" or month "2026-11") per kind.
CREATE TABLE IF NOT EXISTS usage (
  account_id  TEXT NOT NULL,
  period      TEXT NOT NULL,
  kind        TEXT NOT NULL,              -- ai_ask | app_action | app_connect
  count       REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (account_id, period, kind)
);

-- Whole-service counters (protects the budget if many people sign up at once).
CREATE TABLE IF NOT EXISTS global_usage (
  period      TEXT NOT NULL,
  kind        TEXT NOT NULL,
  count       REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (period, kind)
);

-- Website waitlist (oculiz.com). One row per email.
CREATE TABLE IF NOT EXISTS waitlist (
  email TEXT PRIMARY KEY,
  created_at INTEGER NOT NULL,
  name TEXT, wants TEXT,
  source TEXT, platform TEXT, device TEXT, referrer TEXT, campaign TEXT,
  city TEXT, region TEXT, country TEXT, timezone TEXT,
  welcomed_at INTEGER, welcome_tries INTEGER DEFAULT 0, welcome_claimed_at INTEGER, welcome_error TEXT, sheet_synced_at INTEGER
);

-- Welcome email (see src/mail.js). Existing databases: the ALTERs below are run once by hand.
-- ALTER TABLE waitlist ADD COLUMN welcomed_at INTEGER;
-- ALTER TABLE waitlist ADD COLUMN welcome_tries INTEGER DEFAULT 0;
-- ALTER TABLE waitlist ADD COLUMN welcome_claimed_at INTEGER;
-- ALTER TABLE waitlist ADD COLUMN welcome_error TEXT;
-- ALTER TABLE waitlist ADD COLUMN sheet_synced_at INTEGER;
