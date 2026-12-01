"""Pre-launch waitlist: a referral-ranked queue and a public
leaderboard. Powers the oculiz.com signup page (site/js/waitlist.js).

How ranking works (simple enough to explain to a member in one sentence):
every member gets a queue key of
    join_order - 10 * (confirmed referrals) - (5 if they joined via a link)
and the lowest key is first in line. So each friend who joins and confirms
their email moves you up ten places, and a friend who arrives through your
link starts five places ahead. Ties go to whoever joined first.

Anti-gaming (public leaderboards get gamed; see PRO_TIER-style notes in
cloud/README.md):
  - a referral only counts once the friend has confirmed their email
    (needs SMTP configured; without it, confirmation is skipped and the
    other layers below are the only defence)
  - disposable-email domains are rejected; gmail dots and +tags are
    normalised so one inbox can't sign up repeatedly
  - joins are rate-limited per IP, and a referrer can't earn credit for more
    than MAX_SAME_IP_PER_REFERRER signups from one IP (households and
    offices are fine, farms are not)
  - the leaderboard shows masked names, never emails

No prompt/chat content or anything beyond email, optional display name and
optional "what will you use it for" answers is stored.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import smtplib
import sqlite3
import time
from collections import defaultdict, deque
from email.message import EmailMessage

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from . import config, db

POINTS_PER_REFERRAL = 10
REFEREE_BONUS = 5
MAX_SAME_IP_PER_REFERRER = 2
JOINS_PER_IP_PER_HOUR = 8

# Optional milestone perks. Empty by default: the site promises no rewards, only
# a better place in the queue. To add some later, set
# OCULIZ_WAITLIST_TIERS='[{"at":3,"title":"..."}]'.
DEFAULT_TIERS: list[dict] = []

SITE_URL = (os.environ.get("OCULIZ_SITE_URL") or "https://oculiz.com").rstrip("/")
TRUST_PROXY = os.environ.get("OCULIZ_TRUST_PROXY") == "1"
_IP_SALT = os.environ.get("OCULIZ_WAITLIST_SALT", "oculiz-waitlist-dev-salt")

DISPOSABLE_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.net", "10minutemail.com", "tempmail.com",
    "temp-mail.org", "yopmail.com", "trashmail.com", "sharklasers.com", "getnada.com", "throwawaymail.com",
    "maildrop.cc", "dispostable.com", "fakeinbox.com", "mintemail.com", "mailnesia.com", "emailondeck.com",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS wl_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_norm TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,          -- public: appears in referral links
    token TEXT NOT NULL,                -- secret: lets the member edit their profile
    name TEXT,                          -- optional public display name
    referrer_id INTEGER REFERENCES wl_members(id),
    bonus INTEGER NOT NULL DEFAULT 0,   -- head start for arriving through a link
    suspect INTEGER NOT NULL DEFAULT 0, -- referral credit withheld by anti-gaming rules
    ip_hash TEXT,
    verified INTEGER NOT NULL DEFAULT 0,
    verify_token TEXT,
    interests TEXT,                     -- JSON list from the optional second step
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wl_referrer ON wl_members(referrer_id);
"""

# Every member's live queue key and confirmed-referral count, in one CTE.
_KEYED = """
WITH cnt AS (
    SELECT referrer_id AS rid, COUNT(*) AS n FROM wl_members
    WHERE referrer_id IS NOT NULL AND verified = 1 AND suspect = 0
    GROUP BY referrer_id
), keyed AS (
    SELECT m.*, COALESCE(c.n, 0) AS refs,
           m.id - :ppr * COALESCE(c.n, 0) - m.bonus AS k
    FROM wl_members m LEFT JOIN cnt c ON c.rid = m.id
)
"""

_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_joins_by_ip: dict[str, deque] = defaultdict(deque)


def init() -> None:
    with db._conn() as conn:
        conn.executescript(_SCHEMA)


def tiers() -> list[dict]:
    raw = os.environ.get("OCULIZ_WAITLIST_TIERS")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and all("at" in t and "title" in t for t in parsed):
                return sorted(parsed, key=lambda t: t["at"])
        except (ValueError, TypeError):
            pass
    return DEFAULT_TIERS


def smtp_configured() -> bool:
    return bool(os.environ.get("OCULIZ_SMTP_HOST") and os.environ.get("OCULIZ_SMTP_FROM"))


def normalize_email(raw: str) -> tuple[str, str]:
    """Returns (display_email, canonical_key). Raises ValueError with a
    message that is safe to show the visitor."""
    email = (raw or "").strip()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    local, domain = email.rsplit("@", 1)
    domain = domain.lower()
    if domain in DISPOSABLE_DOMAINS:
        raise ValueError("Please use a permanent email address (not a disposable one).")
    key_local = local.lower().split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        key_local = key_local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}", f"{key_local}@{domain}"


def _mask(email: str) -> str:
    local = email.split("@", 1)[0]
    if len(local) <= 2:
        return local[:1] + "•••"
    return local[:2] + "•••" + local[-1]


def _clean_name(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = re.sub(r"[^\w .\-]", "", name, flags=re.UNICODE).strip()[:24]
    return cleaned or None


def hash_ip(ip: str) -> str:
    return hashlib.sha256((_IP_SALT + (ip or "unknown")).encode()).hexdigest()[:24]


def _rate_ok(ip_hash: str) -> bool:
    now = time.time()
    q = _joins_by_ip[ip_hash]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= JOINS_PER_IP_PER_HOUR:
        return False
    q.append(now)
    return True


def _new_code(conn: sqlite3.Connection) -> str:
    while True:
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(7))
        if not conn.execute("SELECT 1 FROM wl_members WHERE code = ?", (code,)).fetchone():
            return code


def _view(conn: sqlite3.Connection, code: str, *, token: str | None = None, created: bool = False) -> dict | None:
    row = conn.execute(
        # Ties: more referrals first, then earlier join. Without the referral
        # tie-break a referrer landing exactly on someone's key would lose the
        # tie and gain 9 places instead of the promised 10.
        _KEYED + "SELECT me.*, (SELECT COUNT(*) FROM keyed o WHERE o.k < me.k OR (o.k = me.k AND "
        "(o.refs > me.refs OR (o.refs = me.refs AND o.id < me.id)))) + 1 AS position "
        "FROM keyed me WHERE me.code = :code",
        {"ppr": POINTS_PER_REFERRAL, "code": code},
    ).fetchone()
    if row is None:
        return None
    total = conn.execute("SELECT COUNT(*) FROM wl_members").fetchone()[0]
    refs = row["refs"]
    ladder = tiers()
    nxt = next((t for t in ladder if refs < t["at"]), None)
    view = {
        "code": row["code"],
        "name": row["name"] or _mask(row["email"]),
        "position": row["position"],
        "total": total,
        "referrals": refs,
        "verified": bool(row["verified"]),
        "created": created,
        "tiers": ladder,
        "unlocked": [t for t in ladder if refs >= t["at"]],
        "next_tier": ({**nxt, "remaining": nxt["at"] - refs} if nxt else None),
        "points_per_referral": POINTS_PER_REFERRAL,
        "referee_bonus": REFEREE_BONUS,
    }
    if token:
        view["token"] = token
    return view


def join(email: str, ref: str | None, name: str | None, ip_hash: str) -> tuple[dict, bool, dict | None]:
    """Returns (member_view, was_created, verification_email_job_or_None)."""
    display, key = normalize_email(email)
    with db._conn() as conn:
        existing = conn.execute("SELECT code FROM wl_members WHERE email_norm = ?", (key,)).fetchone()
        if existing:
            return _view(conn, existing["code"]), False, None

        referrer_id, suspect, bonus = None, 0, 0
        if ref:
            referrer = conn.execute("SELECT id FROM wl_members WHERE code = ?", (ref.strip().upper(),)).fetchone()
            if referrer:
                referrer_id = referrer["id"]
                same_ip = conn.execute(
                    "SELECT COUNT(*) FROM wl_members WHERE referrer_id = ? AND ip_hash = ?", (referrer_id, ip_hash)
                ).fetchone()[0]
                suspect = 1 if same_ip >= MAX_SAME_IP_PER_REFERRER else 0
                bonus = 0 if suspect else REFEREE_BONUS

        needs_verify = smtp_configured()
        code, token, verify_token = _new_code(conn), secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        try:
            conn.execute(
                "INSERT INTO wl_members (email_norm, email, code, token, name, referrer_id, bonus, suspect, ip_hash, "
                "verified, verify_token, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, display, code, token, _clean_name(name), referrer_id, bonus, suspect, ip_hash,
                 0 if needs_verify else 1, verify_token, time.time()),
            )
        except sqlite3.IntegrityError:  # lost a race with a concurrent identical signup
            existing = conn.execute("SELECT code FROM wl_members WHERE email_norm = ?", (key,)).fetchone()
            return _view(conn, existing["code"]), False, None
        view = _view(conn, code, token=token, created=True)
    job = {"email": display, "verify_token": verify_token, "code": code} if needs_verify else None
    return view, True, job


def member(code: str) -> dict | None:
    with db._conn() as conn:
        return _view(conn, (code or "").strip().upper())


def verify(verify_token: str) -> dict | None:
    with db._conn() as conn:
        row = conn.execute("SELECT code, token FROM wl_members WHERE verify_token = ?", (verify_token,)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE wl_members SET verified = 1 WHERE verify_token = ?", (verify_token,))
        # The link only ever reaches the inbox owner, so it doubles as a login
        # on a new device: hand back the profile token.
        return _view(conn, row["code"], token=row["token"])


def update_profile(code: str, token: str, name: str | None, interests: list[str] | None) -> dict | None:
    with db._conn() as conn:
        row = conn.execute("SELECT token FROM wl_members WHERE code = ?", ((code or "").strip().upper(),)).fetchone()
        if row is None or not secrets.compare_digest(row["token"], token or ""):
            return None
        if name is not None:
            conn.execute("UPDATE wl_members SET name = ? WHERE code = ?", (_clean_name(name), code.strip().upper()))
        if interests is not None:
            clean = [str(i)[:40] for i in interests][:8]
            conn.execute("UPDATE wl_members SET interests = ? WHERE code = ?", (json.dumps(clean), code.strip().upper()))
        return _view(conn, code.strip().upper())


def leaderboard(limit: int = 10) -> list[dict]:
    with db._conn() as conn:
        rows = conn.execute(
            _KEYED + "SELECT code, name, email, refs FROM keyed WHERE refs > 0 ORDER BY refs DESC, id ASC LIMIT :n",
            {"ppr": POINTS_PER_REFERRAL, "n": max(1, min(limit, 50))},
        ).fetchall()
    # `code` is already public (it's in every referral link); it lets a member's own row be marked "You".
    return [
        {"rank": i + 1, "code": r["code"], "name": r["name"] or _mask(r["email"]), "referrals": r["refs"]}
        for i, r in enumerate(rows)
    ]


def stats() -> dict:
    with db._conn() as conn:
        return {"total": conn.execute("SELECT COUNT(*) FROM wl_members").fetchone()[0]}


# --- Email ----------------------------------------------------------------------

def send_email(to: str, subject: str, text: str) -> None:
    host = os.environ.get("OCULIZ_SMTP_HOST")
    if not host:
        return
    msg = EmailMessage()
    msg["From"] = os.environ["OCULIZ_SMTP_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    port = int(os.environ.get("OCULIZ_SMTP_PORT", "587"))
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.starttls()
        with server:
            user = os.environ.get("OCULIZ_SMTP_USER")
            if user:
                server.login(user, os.environ.get("OCULIZ_SMTP_PASSWORD", ""))
            server.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:  # never fail a signup because mail is down
        print(f"[waitlist] could not send email to {to}: {e}")


def _send_verification(job: dict) -> None:
    link = f"{SITE_URL}/?verify={job['verify_token']}"
    send_email(
        job["email"],
        "Confirm your spot on the Oculiz waitlist",
        "You're on the Oculiz waitlist.\n\n"
        f"Confirm your email to lock in your spot (and so referrals you earn count):\n{link}\n\n"
        f"Your personal link to move up the list: {SITE_URL}/?ref={job['code']}\n\n"
        "If you didn't sign up, ignore this email.",
    )


# --- HTTP -----------------------------------------------------------------------

router = APIRouter(prefix="/waitlist", tags=["waitlist"])


def _client_ip(request: Request) -> str:
    if TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class JoinBody(BaseModel):
    email: str
    ref: str | None = None
    name: str | None = None


class VerifyBody(BaseModel):
    token: str


class ProfileBody(BaseModel):
    code: str
    token: str
    name: str | None = None
    interests: list[str] | None = None


@router.post("/join")
def join_route(body: JoinBody, request: Request, background: BackgroundTasks) -> dict:
    ip_hash = hash_ip(_client_ip(request))
    if not _rate_ok(ip_hash):
        raise HTTPException(429, "Too many signups from this network just now. Please try again later.")
    try:
        view, _created, job = join(body.email, body.ref, body.name, ip_hash)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if job:
        background.add_task(_send_verification, job)
    return view


@router.get("/member/{code}")
def member_route(code: str) -> dict:
    view = member(code)
    if view is None:
        raise HTTPException(404, "Unknown member")
    return view


@router.post("/verify")
def verify_route(body: VerifyBody) -> dict:
    view = verify(body.token)
    if view is None:
        raise HTTPException(404, "That confirmation link isn't valid.")
    return view


@router.post("/profile")
def profile_route(body: ProfileBody) -> dict:
    view = update_profile(body.code, body.token, body.name, body.interests)
    if view is None:
        raise HTTPException(403, "Not allowed")
    return view


@router.get("/leaderboard")
def leaderboard_route(limit: int = 10) -> dict:
    return {"entries": leaderboard(limit), **stats()}


@router.get("/stats")
def stats_route() -> dict:
    return stats()
