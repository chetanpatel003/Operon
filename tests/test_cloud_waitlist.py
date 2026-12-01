"""cloud/waitlist.py — referral-ranked queue, rewards, leaderboard, anti-gaming.
Driven through the real HTTP routes (TestClient) against a throwaway SQLite
file, so ranking SQL, validation and rate limits are all exercised together.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cloud import config, db, waitlist


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "wl.db")
    monkeypatch.delenv("OCULIZ_SMTP_HOST", raising=False)
    monkeypatch.delenv("OCULIZ_SMTP_FROM", raising=False)
    monkeypatch.delenv("OCULIZ_WAITLIST_TIERS", raising=False)
    monkeypatch.setattr(waitlist, "TRUST_PROXY", True)  # lets tests pick the client IP
    waitlist._joins_by_ip.clear()
    db.init()
    waitlist.init()
    app = FastAPI()
    app.include_router(waitlist.router)
    return TestClient(app)


_ip_counter = {"n": 0}


def join(client, email, ref=None, ip=None, name=None):
    _ip_counter["n"] += 1
    headers = {"x-forwarded-for": ip or f"10.0.0.{_ip_counter['n']}"}
    body = {"email": email}
    if ref:
        body["ref"] = ref
    if name:
        body["name"] = name
    r = client.post("/waitlist/join", json=body, headers=headers)
    return r


def test_members_queue_in_join_order(client):
    a = join(client, "a@example.com").json()
    b = join(client, "b@example.com").json()
    assert (a["position"], b["position"]) == (1, 2)
    assert a["total"] == 1 and client.get(f"/waitlist/member/{b['code']}").json()["total"] == 2
    assert a["code"] != b["code"] and len(a["code"]) == 7


def test_same_inbox_cannot_join_twice_even_with_gmail_tricks(client):
    first = join(client, "Jane.Doe@gmail.com").json()
    again = join(client, "janedoe+promo@gmail.com").json()
    assert again["code"] == first["code"]
    assert client.get("/waitlist/stats").json()["total"] == 1
    assert "token" not in again  # the secret is only ever handed out on creation


def test_each_confirmed_referral_moves_you_up_ten_places(client):
    people = [join(client, f"p{i}@example.com").json() for i in range(1, 16)]  # ids 1..15
    last = people[-1]
    assert last["position"] == 15
    # A friend joins through p15's link: p15 jumps ahead by 10, the friend starts 5 ahead.
    friend = join(client, "friend@example.com", ref=last["code"]).json()
    me = client.get(f"/waitlist/member/{last['code']}").json()
    assert me["referrals"] == 1
    assert me["position"] == 5  # exactly ten places up, even though it lands on another member's key
    assert friend["position"] == 13  # joined 16th; the head start moves them past the three members whose keys are 12-14
    assert friend["position"] < 16


def test_leaderboard_orders_by_referrals_and_never_exposes_emails(client):
    a = join(client, "alpha@example.com").json()
    b = join(client, "bravo@example.com", name="Bravo B.").json()
    join(client, "c1@example.com", ref=a["code"])
    join(client, "c2@example.com", ref=a["code"])
    join(client, "c3@example.com", ref=b["code"])
    lb = client.get("/waitlist/leaderboard").json()
    assert [e["referrals"] for e in lb["entries"]] == [2, 1]
    assert lb["entries"][0]["name"] == "al•••a"      # masked, not the email
    assert lb["entries"][1]["name"] == "Bravo B."                      # chosen display name
    assert "@" not in str(lb)


def test_referral_credit_withheld_after_two_signups_from_one_ip(client):
    ref = join(client, "referrer@example.com").json()
    for i in range(4):
        join(client, f"farm{i}@example.com", ref=ref["code"], ip="203.0.113.9")
    me = client.get(f"/waitlist/member/{ref['code']}").json()
    assert me["referrals"] == waitlist.MAX_SAME_IP_PER_REFERRER  # extras joined, but earned nothing
    assert client.get("/waitlist/stats").json()["total"] == 5


def test_disposable_and_invalid_emails_are_rejected(client):
    assert join(client, "x@mailinator.com").status_code == 422
    assert join(client, "not-an-email").status_code == 422
    assert client.get("/waitlist/stats").json()["total"] == 0


def test_joins_are_rate_limited_per_ip(client):
    codes = [join(client, f"r{i}@example.com", ip="198.51.100.4").status_code for i in range(waitlist.JOINS_PER_IP_PER_HOUR + 2)]
    assert codes[: waitlist.JOINS_PER_IP_PER_HOUR] == [200] * waitlist.JOINS_PER_IP_PER_HOUR
    assert codes[-1] == 429


def test_no_rewards_by_default_but_tiers_can_be_configured(client, monkeypatch):
    ref = join(client, "star@example.com").json()
    assert ref["next_tier"] is None and ref["unlocked"] == []
    monkeypatch.setenv("OCULIZ_WAITLIST_TIERS", '[{"at":1,"title":"Badge"},{"at":3,"title":"Wave one"}]')
    for i in range(3):
        join(client, f"f{i}@example.com", ref=ref["code"])
    me = client.get(f"/waitlist/member/{ref['code']}").json()
    assert [t["at"] for t in me["unlocked"]] == [1, 3]
    assert me["next_tier"] is None


def test_with_email_confirmation_on_only_confirmed_friends_count(client, monkeypatch):
    sent = []
    monkeypatch.setenv("OCULIZ_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("OCULIZ_SMTP_FROM", "hello@oculiz.test")
    monkeypatch.setattr(waitlist, "send_email", lambda to, subject, text: sent.append((to, text)))

    ref = join(client, "ref@example.com").json()
    friend = join(client, "friend@example.com", ref=ref["code"]).json()
    assert client.get(f"/waitlist/member/{ref['code']}").json()["referrals"] == 0  # not confirmed yet
    assert friend["verified"] is False and len(sent) == 2

    token = sent[1][1].split("/?verify=")[1].split()[0]
    confirmed = client.post("/waitlist/verify", json={"token": token})
    assert confirmed.status_code == 200 and confirmed.json()["token"]  # the link doubles as a login
    assert client.get(f"/waitlist/member/{ref['code']}").json()["referrals"] == 1
    assert client.post("/waitlist/verify", json={"token": "nope"}).status_code == 404


def test_only_the_owner_can_edit_their_profile(client):
    me = join(client, "me@example.com").json()
    denied = client.post("/waitlist/profile", json={"code": me["code"], "token": "wrong", "name": "Hacker"})
    assert denied.status_code == 403
    ok = client.post("/waitlist/profile", json={"code": me["code"], "token": me["token"], "name": "Me <script>", "interests": ["Coding"]})
    assert ok.status_code == 200 and ok.json()["name"] == "Me script"  # markup characters stripped
