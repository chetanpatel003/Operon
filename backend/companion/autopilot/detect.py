"""Screens and pages that go straight to the user (UIX-A step 4): sign-in, two-factor, CAPTCHA, payment, an unexpected
dialog. Never tried, never retried (errors.TO_USER).

The phase 5 detector (companion/sensitive.py `classify`) does the work: its rules are not copied. This file maps an
Observation's controls onto the dicts that detector reads, and adds what a page has that a desktop window doesn't:

- a control's ROLE says so (captcha, otp, password, an alert or modal dialog), not only its words;
- the page's address and title (a /login or /signin path) with a text field for it;
- the page's own text asking for a code, or for a card, next to a field for it.

A label alone never fires (same rule as the detector): a "Sign in" link on a page with no field for it is only a link.
"""

from __future__ import annotations

import re
from typing import Optional

from .. import sensitive
from . import errors
from .tiers import CAPTCHA_ROLES, SECURE_ROLES
from .types import Control, Lane, Observation

_TEXT_ROLES = frozenset({"textbox", "searchbox", "textarea", "edit", "combobox", "input", ""})
_DIALOG_ROLES = {"alertdialog": "alert", "alert": "alert", "dialog": "dialog", "modal": "dialog", "sheet": "sheet",
                 "popover": "popover"}
_LOGIN_URL = re.compile(r"/(?:log-?in|sign-?in|signin|sso|auth(?:enticate)?|session/new)(?:[/?#.]|$)", re.I)
_PAGE_CODE = re.compile(r"\b(?:enter|type)\b[^.\n]{0,40}\b(?:code|otp)\b|\b\d-digit code\b|code (?:was |we )?sent|\bsent (?:you |us )?(?:a |the )?(?:\w+ )?code\b|"
                        r"one[- ]time (?:code|password)", re.I)
_PAGE_CAPTCHA = re.compile(r"verify (?:that )?you(?:'re| are) (?:a )?(?:human|person|not a robot)|"
                           r"i'?m not a robot|are you a robot", re.I)
# Z3 (UIX-Z): an app or site asking for a permission, shown as words and Allow / Don't allow buttons (a role that says
# so is tiers' PERMISSION_ROLES). Both are needed: words alone, or an "Allow" button alone, never fire.
_PAGE_PERMISSION = re.compile(r"\b(?:would like|wants|is asking|asks)\s+(?:to\s+)?(?:access|use|control|record|track|"
                              r"send you notifications|know your location)\b|\bwants access\b|"
                              r"\ballow\b[^.\n]{0,40}\bto (?:access|use|control)\b", re.I)
_PERMISSION_BUTTON = re.compile(r"^\s*(?:allow|don'?t allow|deny|block|always allow|allow once|ok)\s*$", re.I)
_FIELD_NAME_USER = re.compile(r"e-?mail|user ?name|phone|mobile|account|login|user id", re.I)

_CODES = {  # what sensitive.classify finds; detect's own page rules return their codes directly
"sign_in": errors.SIGN_IN, "code": errors.TWO_FACTOR, "payment": errors.PAYMENT,
          "captcha": errors.CAPTCHA, "dialog": errors.UNEXPECTED_DIALOG}


def _as_dict(c: Control) -> dict:
    role = (c.role or "").lower()
    d: dict = {"name": c.name or "", "kind": "edit" if role in _TEXT_ROLES else role,
               "password": bool(c.secure or role in SECURE_ROLES)}
    if role in _DIALOG_ROLES:
        d["dialog"] = _DIALOG_ROLES[role]
    return d


def dialog_keys(obs: Observation) -> frozenset:
    """The dialogs showing now (so a dialog our own last action opened isn't "unexpected")."""
    return sensitive.dialogs_of([_as_dict(c) for c in obs.controls])


def classify(obs: Observation, *, target: Optional[Control] = None, ours: frozenset = frozenset()) -> str:
    """An errors code (sign_in, two_factor, captcha, payment, unexpected_dialog) when the screen goes to the user,
    else "". `ours`: dialog keys our own last action opened."""
    dicts = [_as_dict(c) for c in obs.controls]
    # A role that says CAPTCHA is one, whatever the words.
    if any((c.role or "").lower() in CAPTCHA_ROLES for c in obs.controls):
        return errors.CAPTCHA
    hit = sensitive.classify(dicts, _as_dict(target) if target is not None else None, ours)
    login_url = bool(obs.where and _LOGIN_URL.search(obs.where))
    if hit is not None and hit.kind == "sign_in" and hit.why == "user_field" and obs.lane == Lane.WEB \
            and not any(d["password"] for d in dicts) and not login_url:
        hit = None  # a page's "Log in" link beside a contact form's Email field is not a sign-in screen
    if hit is not None:
        return _CODES[hit.kind]
    # Page-level rules: what the controls alone can't say.
    fields = [c for c in obs.controls if _as_dict(c)["kind"] == "edit" and not c.secure]
    text = f"{obs.title}\n{obs.data_text[:2000]}"
    if _PAGE_CAPTCHA.search(text) and any((c.role or "").lower() == "checkbox" for c in obs.controls):
        return errors.CAPTCHA
    if _PAGE_CODE.search(text) and any(re.search(r"code|otp|pin", c.name or "", re.I) or c.secure for c in fields):
        return errors.TWO_FACTOR
    if _PAGE_PERMISSION.search(text) and sum(1 for c in obs.controls if _PERMISSION_BUTTON.search(c.name or "")) >= 2:
        return errors.PERMISSION_PROMPT
    if login_url and (
            any(c.secure for c in obs.controls) or any(_FIELD_NAME_USER.search(c.name or "") for c in fields)):
        return errors.SIGN_IN
    return ""
