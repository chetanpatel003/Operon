"""Environment-driven configuration for the Oculiz cloud service.

Nothing here is hardcoded — every secret and plan parameter comes from the
environment, so the exact same code runs in local dev (against Stripe test
mode) and in a real deployment (against Stripe live mode) with no code
changes, only different env values. See .env.example for the full list.
"""

from __future__ import annotations

import os
from pathlib import Path


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


# --- Stripe -----------------------------------------------------------------
# Test-mode keys (sk_test_..., whsec_..., price_...) are safe to use for
# everything in this service — nothing here distinguishes test vs live mode
# except which keys you hand it. STRIPE_SECRET_KEY unset means billing is
# disabled (checkout/webhook endpoints return a clear "not configured" error
# instead of pretending to work — see billing.py).
STRIPE_SECRET_KEY = _env("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = _env("STRIPE_WEBHOOK_SECRET")
STRIPE_PRICE_ID = _env("STRIPE_PRICE_ID")  # the recurring "Oculiz Pro" price

# --- The master model-access key --------------------------------------------
# Oculiz's own OpenRouter key, funded by subscription revenue. Never sent to
# any client — only ever used server-side in proxy.py. Unset means the proxy
# endpoint refuses every request with a clear "Pro model access isn't
# configured yet" error rather than silently failing or faking a response.
OCULIZ_MASTER_OPENROUTER_KEY = _env("OCULIZ_MASTER_OPENROUTER_KEY")

# --- Plan / quota -------------------------------------------------------------
# Hard cap, not metered overage billing: simpler to reason about and
# guarantees Oculiz can never lose money on a single Pro seat in a period,
# at the cost of Pro users occasionally hitting a wall before the period
# resets. Revisit once real usage data exists (see PRO_TIER.md).
PRO_MONTHLY_USD_ALLOWANCE = _env_float("PRO_MONTHLY_USD_ALLOWANCE", 8.0)

# --- Storage ------------------------------------------------------------------
# SQLite for now — genuinely fine at this stage (single small writer, no
# concurrent-write contention worth worrying about yet) and needs no
# separate service to run locally. DB_PATH should point at a persistent
# volume in any real deployment; defaults to a file next to this module for
# local dev.
DB_PATH = Path(_env("OCULIZ_CLOUD_DB", str(Path(__file__).resolve().parent / "oculiz_cloud.db")))

# Public base URL of this service itself (used to build the Stripe Checkout
# success/cancel URLs). Defaults to local dev.
PUBLIC_BASE_URL = _env("OCULIZ_CLOUD_PUBLIC_URL", "http://127.0.0.1:7900")


def billing_configured() -> bool:
    return bool(STRIPE_SECRET_KEY and STRIPE_PRICE_ID)


def proxy_configured() -> bool:
    return bool(OCULIZ_MASTER_OPENROUTER_KEY)
