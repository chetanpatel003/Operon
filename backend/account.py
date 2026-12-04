"""Oculiz's local account system.

There is no Oculiz server — this app runs entirely on the user's own PC, so
"signing in" doesn't mean authenticating against a remote user database. It
means:
  - "Continue with email": a real local account, password hashed with
    scrypt (a memory-hard KDF, stdlib `hashlib.scrypt` — no extra
    dependency) and stored in a local SQLite file. Nothing leaves this PC.
  - "Continue with Google" / "Continue with Apple": a real OAuth sign-in
    against that provider (see oauth_engine.py), used only to establish who
    you are (name, email, avatar) — Oculiz never sees your Google/Apple
    password, and requests only identity scopes (openid/email/profile),
    never Gmail/Drive/etc access (that's the separate "Connect Apps" flow).

Session tokens are opaque random strings, stored locally alongside the user
record — there's no remote server to issue or verify a JWT against, so a
signed-token format would add complexity without adding any real security
here.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from pathlib import Path

from .paths import data_dir

def db_path() -> Path:
    """Resolved when called (F6), so a data dir set after import is honoured."""
    return data_dir() / "account.db"

SESSION_LIFETIME_S = 30 * 24 * 3600  # 30 days


def _conn() -> sqlite3.Connection:
    data_dir().mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path())
    conn.execute(
        """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT,
            display_name TEXT,
            avatar_url TEXT,
            provider TEXT NOT NULL DEFAULT 'local',
            created_at REAL NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )"""
    )
    return conn


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, _ = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(_hash_password(password, bytes.fromhex(salt_hex)), stored)


def _issue_session(user_id: int, email: str, display_name: str, avatar_url: str | None) -> dict:
    token = secrets.token_urlsafe(32)
    now = time.time()
    conn = _conn()
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token, user_id, now, now + SESSION_LIFETIME_S),
    )
    conn.commit()
    conn.close()
    return {
        "token": token,
        "user": {"id": user_id, "email": email, "display_name": display_name, "avatar_url": avatar_url},
    }


def register(email: str, password: str, display_name: str | None = None) -> dict:
    email = email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise ValueError("enter a valid email address")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")

    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, display_name, provider, created_at) VALUES (?, ?, ?, 'local', ?)",
            (email, _hash_password(password), display_name or email.split("@")[0], time.time()),
        )
        conn.commit()
        user_id = cur.lastrowid
    except sqlite3.IntegrityError:
        conn.close()
        raise ValueError("an account with this email already exists — try signing in instead")
    conn.close()
    return _issue_session(user_id, email, display_name or email.split("@")[0], None)


def login(email: str, password: str) -> dict:
    email = email.strip().lower()
    conn = _conn()
    row = conn.execute(
        "SELECT id, password_hash, display_name, avatar_url FROM users WHERE email = ?", (email,)
    ).fetchone()
    conn.close()
    if not row or not row[1] or not _verify_password(password, row[1]):
        raise ValueError("incorrect email or password")
    return _issue_session(row[0], email, row[2], row[3])


def upsert_oauth_user(email: str, display_name: str, avatar_url: str | None, provider: str) -> dict:
    """Called after a successful Google/Apple sign-in with the identity that
    provider vouched for. Creates the local account on first sign-in,
    otherwise just refreshes the profile fields and logs in."""
    email = email.strip().lower()
    conn = _conn()
    row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if row:
        user_id = row[0]
        conn.execute(
            "UPDATE users SET display_name = ?, avatar_url = ? WHERE id = ?", (display_name, avatar_url, user_id)
        )
    else:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, display_name, avatar_url, provider, created_at) "
            "VALUES (?, NULL, ?, ?, ?, ?)",
            (email, display_name, avatar_url, provider, time.time()),
        )
        user_id = cur.lastrowid
    conn.commit()
    conn.close()
    return _issue_session(user_id, email, display_name, avatar_url)


def get_session_user(token: str) -> dict | None:
    conn = _conn()
    row = conn.execute(
        """SELECT u.id, u.email, u.display_name, u.avatar_url, s.expires_at
           FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token = ?""",
        (token,),
    ).fetchone()
    conn.close()
    if not row or row[4] < time.time():
        return None
    return {"id": row[0], "email": row[1], "display_name": row[2], "avatar_url": row[3]}


def logout(token: str) -> None:
    conn = _conn()
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()
    conn.close()
