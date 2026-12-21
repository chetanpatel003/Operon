"""Live, 21 Dec (NeetCode): "Sign In" and "Submit" both asked "This may send, buy, change or delete something."
The card now says what the control is for, and a plain sign-in button the user asked to press needs no card."""

from __future__ import annotations

import pytest

from backend.companion.autopilot import tiers


@pytest.mark.parametrize("name,line", [
    ("Submit", "This submits what is on the page."),
    ("Pay now", "This may charge you or spend money."),
    ("Place order", "This may charge you or spend money."),
    ("Delete account", "This may delete or reset something."),
    ("Send", "This sends or posts something."),
    ("Post", "This sends or posts something."),
    ("Save changes", "This submits what is on the page."),
    ("Okay", tiers._GENERIC_CARD),
    ("", tiers._GENERIC_CARD),
])
def test_the_card_says_what_the_control_is_for(name, line):
    assert tiers.commit_line(name, "do the thing") == line


def test_a_sign_in_button_is_no_purchase():
    assert tiers.commit_line("Sign In", "open neetcode") == "This signs you in."
    assert tiers.commit_line("Log in", "") == "This signs you in."


def test_a_sign_in_button_the_user_asked_for_needs_no_card():
    for words in ("sign in to neetcode", "log in", "okay, signing in", "login to github"):
        assert tiers.commit_line("Sign In", words) == "", words


def test_a_sign_in_name_with_a_commit_word_still_asks_about_the_commit():
    assert tiers.commit_line("Sign in and pay", "sign in") == "This may charge you or spend money."
    assert tiers.commit_line("Log in & send", "log in") == "This sends or posts something."
