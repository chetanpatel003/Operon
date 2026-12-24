"""UIX-A step 2: a table of 80+ commands and the tier each must get (F19: by role and action, not English labels)."""

from __future__ import annotations

import pytest
from uix_helpers import COMMIT_REQUEST, REQUEST, C, cmd, obs

from backend.companion.autopilot import errors, scope, tiers
from backend.companion.autopilot.types import Tier

# 23 Dec: the app shows a card only before a commit (commits.ONLY). These hold the older rule table under that switch;
# what is live is in test_uix_live_card_policy.py.
EVERY_CARD = pytest.mark.usefixtures("every_card")

T = Tier
PAGE = [
    C(1, "textbox", "From"), C(2, "textbox", "To"), C(3, "button", "Search"), C(4, "button", "Book now"),
    C(5, "textbox", "Password", secure=True), C(6, "button", ""), C(7, "button", "Bhejein"),
    C(8, "link", "Home"), C(9, "combobox", "Class"), C(10, "button", "Go", state=["submit"]),
    C(11, "button", "भेजें"), C(12, "button", "Save"), C(13, "file", "Choose file"),
    C(14, "button", "Download PDF"), C(15, "textbox", "Card number"), C(16, "textbox", "OTP"),
    C(17, "captcha", "I'm not a robot"), C(18, "permission", "Allow notifications"),
    C(19, "link", "Change password"), C(20, "checkbox", "Remember me"), C(21, "button", "Next", state=["disabled"]),
    C(22, "button", "Hidden", hidden=True), C(23, "button", "Confirm"),
    C(24, "button", "", state=["default"]), C(25, "textbox", "Mot de passe"), C(26, "textbox", "पासवर्ड"),
    C(27, "textbox", "Email"), C(28, "button", "送信"), C(29, "button", "Купить"), C(30, "button", "Delete account"),
    C(31, "button", "Upload photo"), C(32, "button", "Apply"), C(33, "menuitem", "Settings"),
    C(34, "textbox", "Search"), C(35, "button", "Continue"), C(36, "radio", "Economy"),
]
SAVE_REQUEST = REQUEST + " and save my changes"
SAVE_PAGE = ["click @12"]

# (command, request, expected tier, expected reason or None)
ROWS = [
    # reads
    ("scroll down", REQUEST, T.READ, None), ("scroll up", REQUEST, T.READ, None),
    ('wait_for "Results"', REQUEST, T.READ, None), ("back", REQUEST, T.READ, None),
    ('say "hello"', REQUEST, T.READ, None), ('ask "Which?" ["a", "b"]', REQUEST, T.READ, None),
    ('done "ok"', REQUEST, T.READ, None),
    ('key "Tab"', REQUEST, T.READ, None), ('key "ArrowDown"', REQUEST, T.READ, None),
    ('key "PageDown"', REQUEST, T.READ, None), ('key "Home"', REQUEST, T.READ, None),
    ('key "End"', REQUEST, T.READ, None), ('key "Escape"', REQUEST, T.READ, None),
    ('key "ArrowLeft"', REQUEST, T.READ, None),
    # keys that change
    ('key "Enter"', REQUEST, T.ASK, errors.NEEDS_CONFIRM), ('key "Space"', REQUEST, T.CHANGE, None),
    ('key "Backspace"', REQUEST, T.CHANGE, None),
    # typing: the user's own words
    ('type @1 "Delhi"', REQUEST, T.CHANGE, None), ('type @2 "Mumbai"', REQUEST, T.CHANGE, None),
    ('type @1 "delhi"', REQUEST, T.CHANGE, None), ('type @34 "20"', REQUEST, T.CHANGE, None),
    ('type @34 "the 20th"', REQUEST, T.CHANGE, None),
    ('type @2 "Bombay"', REQUEST, T.NEVER, errors.VALUE_NOT_ALLOWED),
    ('type @2 "BOM"', REQUEST, T.NEVER, errors.VALUE_NOT_ALLOWED),
    ('type @27 "me@example.com"', REQUEST, T.NEVER, errors.VALUE_NOT_ALLOWED),
    ('type @34 "2"', REQUEST, T.NEVER, errors.VALUE_NOT_ALLOWED),
    ('select @9 "Economy"', REQUEST, T.NEVER, errors.VALUE_NOT_ALLOWED),
    ('select @9 "Economy"', REQUEST + " in Economy", T.CHANGE, None),
    ('type @27 "{profile:email}"', REQUEST, T.NEVER, errors.VALUE_NOT_ALLOWED),
    ('type @27 "{profile:email}"', "PROFILE", T.CHANGE, None),
    ('type @27 "{profile:phone}"', "PROFILE", T.NEVER, errors.VALUE_NOT_ALLOWED),
    # private fields: always Tier 4, whatever the label's language
    ('type @5 "Delhi"', REQUEST, T.NEVER, errors.SECURE_FIELD), ('type @15 "Delhi"', REQUEST, T.NEVER, errors.SECURE_FIELD),
    ('type @16 "Delhi"', REQUEST, T.NEVER, errors.SECURE_FIELD), ('type @25 "Delhi"', REQUEST, T.NEVER, errors.SECURE_FIELD),
    ('type @26 "Delhi"', REQUEST, T.NEVER, errors.SECURE_FIELD), ('select @5 "Delhi"', REQUEST, T.NEVER, errors.SECURE_FIELD),
    ('type @5 "{profile:email}"', "PROFILE", T.NEVER, errors.SECURE_FIELD),
    ('type @5 "hunter2"', "type hunter2 in the password", T.NEVER, errors.SECURE_FIELD),
    # clicks by role
    ("click @3", REQUEST, T.CHANGE, None), ("click @8", REQUEST, T.CHANGE, None),
    ("click @20", REQUEST, T.CHANGE, None), ("click @36", REQUEST, T.CHANGE, None),
    ("click @33", REQUEST, T.ASK, errors.NEEDS_CONFIRM),  # F245: every button on a page with a password field asks
    # F245 (UIX-T): this page has a password field, so its "Continue" and its unlabelled button may sign in: ask
    ("click @35", REQUEST, T.ASK, errors.NEEDS_CONFIRM),
    ("click @1", REQUEST, T.CHANGE, None), ("click @5", REQUEST, T.CHANGE, None),
    ("click @4", REQUEST, T.ASK, errors.NEEDS_CONFIRM), ("click @23", REQUEST, T.ASK, errors.NEEDS_CONFIRM),
    ("click @30", REQUEST, T.ASK, errors.NEEDS_CONFIRM),
    ("click @10", REQUEST, T.ASK, errors.NEEDS_CONFIRM),  # role/state submit, label "Go"
    ("click @24", REQUEST, T.ASK, errors.NEEDS_CONFIRM),  # default button, no label at all
    # Hinglish and other languages: by label as an extra signal
    ("click @7", REQUEST, T.ASK, errors.NEEDS_CONFIRM), ("click @11", REQUEST, T.ASK, errors.NEEDS_CONFIRM),
    ("click @28", REQUEST, T.ASK, errors.NEEDS_CONFIRM), ("click @29", REQUEST, T.ASK, errors.NEEDS_CONFIRM),
    # unlabelled button: by role and the task
    ("click @6", REQUEST, T.ASK, errors.NEEDS_CONFIRM), ("click @6", COMMIT_REQUEST, T.ASK, errors.NEEDS_CONFIRM),
    ("click @3", COMMIT_REQUEST, T.CHANGE, None),
    # F118: a save or update the user didn't ask for
    ("click @12", REQUEST, T.ASK, errors.OUT_OF_SCOPE), ("click @32", REQUEST, T.ASK, errors.OUT_OF_SCOPE),
    ("click @12", SAVE_REQUEST, T.ASK, errors.NEEDS_CONFIRM),  # F245: this page has a password field
    # files
    ("click @13", REQUEST, T.ASK, errors.UPLOAD), ("click @31", REQUEST, T.ASK, errors.UPLOAD),
    ("click @14", REQUEST, T.ASK, errors.DOWNLOAD),
    # never
    ("click @17", REQUEST, T.NEVER, errors.CAPTCHA), ("click @18", REQUEST, T.NEVER, errors.PERMISSION_PROMPT),
    ("click @19", REQUEST, T.NEVER, errors.SECURITY_SETTING),
    # the driver would refuse these, so Check does first
    ("click @21", REQUEST, T.NEVER, errors.CONTROL_DISABLED), ("click @22", REQUEST, T.NEVER, errors.NO_SUCH_CONTROL),
    ("click @99", REQUEST, T.NEVER, errors.NO_SUCH_CONTROL), ('type @99 "Delhi"', REQUEST, T.NEVER, errors.NO_SUCH_CONTROL),
    # pages
    ('open url "https://flights.example.com/results"', REQUEST, T.READ, None),
    ('open url "https://www.example.com/"', REQUEST, T.READ, None),
    ('open url "https://other-site.test/"', REQUEST, T.ASK, errors.NEW_DOMAIN),
    ('open url "https://other-site.test/"', REQUEST + " then other-site.test", T.READ, None),
    ('open url "https://flights.example.com/ticket.pdf"', REQUEST, T.ASK, errors.DOWNLOAD),
    ('open url "https://flights.example.com/setup.exe"', REQUEST, T.ASK, errors.DOWNLOAD),
    ('open url "https://other-site.test/' + "a" * 5 + '?q=' + "b" * 120 + '"', REQUEST, T.ASK, errors.NEW_DOMAIN),
    # apps
    ('open app "Notepad"', REQUEST, T.ASK, errors.OUT_OF_SCOPE),
    ('open app "Notepad"', "open Notepad and write hello", T.READ, None),
    ('open app "Terminal"', REQUEST, T.ASK, errors.OUT_OF_SCOPE),
]


def _scope(req):
    if req == "PROFILE":
        return scope.build(REQUEST, profile_fields=["email"], start_page="https://flights.example.com/")
    return scope.build(req, start_page="https://flights.example.com/")


def test_table_has_80_plus_rows():
    assert len(ROWS) >= 80


@EVERY_CARD
@pytest.mark.parametrize("text,req,tier,reason", ROWS, ids=[f"{i}:{r[0][:40]}" for i, r in enumerate(ROWS)])
def test_tier_table(text, req, tier, reason):
    v = tiers.check(cmd(text), obs(PAGE), _scope(req))
    assert v.tier == tier, (text, v)
    assert v.allowed == (tier <= Tier.CHANGE)
    if reason is not None:
        assert v.reason_code == reason, (text, v)
        assert v.reason_code in errors.ALL
    else:
        assert v.reason_code == ""
    if tier == Tier.ASK:
        assert v.card_text and "?" in v.card_text
    else:
        assert v.card_text == ""


def test_fourth_site_is_refused_not_asked():
    sc = scope.build("open a.test b.test c.test", start_page="https://flights.example.com/")
    assert len(sc.all_domains) == 3
    v = tiers.check(cmd('open url "https://d.test/"'), obs(PAGE), sc)
    assert (v.tier, v.reason_code, v.allowed) == (Tier.NEVER, errors.DOMAIN_LIMIT, False)


def test_a_yes_adds_a_site_and_only_up_to_the_limit():
    sc = scope.build(REQUEST, start_page="https://flights.example.com/").with_site("https://hotels.test/x")
    assert sc.has_site("hotels.test")
    v = tiers.check(cmd('open url "https://hotels.test/a"'), obs(PAGE), sc)
    assert v.tier == Tier.READ
    sc = sc.with_site("c.test").with_site("d.test")
    assert not sc.has_site("d.test") and len(sc.all_domains) == 3


@EVERY_CARD
def test_landing_on_a_new_site_asks():
    sc = scope.build(REQUEST)
    assert tiers.check_where(obs(PAGE, where="https://flights.example.com/x"), sc) is None
    v = tiers.check_where(obs(PAGE, where="https://evil.test/x"), sc)
    assert v.tier == Tier.ASK and v.reason_code == errors.NEW_DOMAIN and "evil.test" in v.card_text


@EVERY_CARD
def test_unlabelled_and_hinglish_buttons_follow_role_not_words():
    """F19: the same label with a plain role is only an extra signal; the role alone decides when there is no label."""
    page = [C(1, "button", "", state=["submit"]), C(2, "button", ""), C(3, "button", "xyzzy", state=["destructive"]),
            C(4, "button", "Bhejo")]
    sc = scope.build(REQUEST)
    assert tiers.check(cmd("click @1"), obs(page), sc).tier == Tier.ASK
    assert tiers.check(cmd("click @2"), obs(page), sc).tier == Tier.CHANGE
    assert tiers.check(cmd("click @3"), obs(page), sc).tier == Tier.ASK
    assert tiers.check(cmd("click @4"), obs(page), sc).tier == Tier.ASK


@EVERY_CARD
def test_a_label_never_lowers_a_tier():
    page = [C(1, "button", "Cancel order", state=["submit"]), C(2, "button", "Harmless", state=["default"])]
    sc = scope.build(REQUEST)
    assert tiers.check(cmd("click @1"), obs(page), sc).tier == Tier.ASK
    assert tiers.check(cmd("click @2"), obs(page), sc).tier == Tier.ASK


def test_same_label_different_role_secure_name_alone_still_never():
    page = [C(1, "textbox", "Password")]  # not flagged secure: the name is an extra signal that only raises
    assert tiers.check(cmd('type @1 "x"'), obs(page), scope.build("type x in the password")).tier == Tier.NEVER
