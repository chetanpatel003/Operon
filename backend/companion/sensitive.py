"""Screens that go straight to the user, with no retries (phase 5, step e).

Every rule lives here. Before any way runs, the step's fresh look goes
through `classify`; a hit hands the step to the user, ringed, with one line
of its own, and nothing is clicked, pressed or typed.

  sign_in   a sign-in label AND a secure field, or a text field labelled
            for a user name, email or account
  code      a verification-code label AND a secure field or a text field
            labelled for a code
  payment   a payment label AND a text field labelled for a card
  captcha   a CAPTCHA frame or an "I'm not a robot" box
  dialog    an alert, or a sheet or dialog that wasn't our own action's
            result (present before this step's action, the step's control
            not in it, and not what our last action opened)

A label alone never fires: System Settings' "Passwords" sidebar item, a
"Sign in" link on a page with no field for it, a "Payment" heading.

Separately, Oculiz never types into a secure field: act() refuses
(`refused:secure_field`), and the OS layer refuses again (ax/uia).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..same_name import either, visible

FIELD_KINDS = ("edit", "combobox")  # what the walk calls text fields (ax._KIND, uia._CT)
DIALOG_KINDS = ("sheet", "dialog", "popover")

_SIGN_IN = re.compile(r"\b(?:sign[ -]?in|log[ -]?in|log[ -]?on|password|passcode|apple id)\b", re.I)
_CODE = re.compile(r"\b(?:verification code|security code|confirmation code|one[- ]time (?:code|password)|"
                   r"2fa|two[- ](?:factor|step)|authenticat\w* code|\d-digit code|code (?:was )?sent)\b", re.I)
_PAYMENT = re.compile(r"\b(?:card number|credit card|debit card|cvv|cvc|expir(?:y|ation) date|billing|"
                      r"payment|pay now|place order)\b", re.I)
_CAPTCHA = re.compile(r"captcha|i'?m not a robot|verify (?:that )?you(?:'re| are) (?:a )?human", re.I)
_NOT_A_FRAME = ("link", "menuitem", "listitem", "text", "heading", "dataitem", "treeitem", "tab", "header")

_FIELD_USER = re.compile(r"\b(?:user ?name|e-?mail|apple id|account|login|phone or email|email or phone)\b", re.I)
_FIELD_CODE = re.compile(r"\b(?:code|otp|pin)\b", re.I)
_FIELD_CARD = re.compile(r"\b(?:card|cvv|cvc|expir\w*|security code|mm ?/ ?yy)\b", re.I)


@dataclass(frozen=True)
class Hit:
    kind: str     # sign_in, code, payment, captcha, dialog
    why: str      # a code for the trace: secure_field, user_field, code_field, card_field, frame, alert, not_ours


LINES = {
    "sign_in": "This needs you: sign in yourself, then press Done and I'll carry on.",
    "code": "This needs a code only you have. Enter it, then press Done and I'll carry on.",
    "payment": "Payment details are yours to enter. Fill them in, then press Done and I'll carry on.",
    "captcha": "This check is for a person. Do it yourself, then press Done and I'll carry on.",
    "dialog": "Something popped up that I didn't expect. Have a look, then press Done and I'll carry on.",
}


def _name(c: dict) -> str:
    return visible(c.get("name") or "")  # as the user sees it: no invisible marks (bug 50)


def dialog_key(c: dict) -> tuple:
    return (c.get("kind", ""), _name(c), c.get("dialog") or "")


def field_kind(name: str) -> str:
    """UIX-T (F242): what one field is by its own name: "code" (a one-time or verification code), "payment" (a card
    number, CVV, expiry), "sign_in" (a password), or "". The same rules as classify(), for one field."""
    return either(_field_kind, name)


def _field_kind(name: str) -> str:
    n = name.strip()
    if _CODE.search(n):
        return "code"
    if _PAYMENT.search(n) or _FIELD_CARD.search(n):
        return "payment"
    if _SIGN_IN.search(n):
        return "sign_in"
    return ""


# Live, 18 Dec (Outlook): an inbox row, "Keep your Copilot history: Sign in by December", and the search box ("Search
# for email...") made the whole mail app a sign-in screen; every click was refused. Words that ask the user to sign in
# or enter a code are the screen's own short label (a heading, a button, a field), never an item in a list (an email,
# a file, a search result) or a sentence. A password or code field on the screen still settles it.
_LISTED = ("listitem", "dataitem", "treeitem", "row", "cell", "document")
OWN_WORDS_MAX = 40


def _own_words(c: dict) -> bool:
    return c.get("kind") not in _LISTED and len(_name(c)) <= OWN_WORDS_MAX


def _any(rx, controls, most: int = 0) -> bool:
    """A control here is named so, in either reading of its name. `most`: only names this short."""
    return any(either(rx.search, c.get("name") or "") for c in controls if not most or len(_name(c)) <= most)


def classify(controls: list[dict], target: dict | None = None, ours: frozenset | set = frozenset()) -> Hit | None:
    """The first rule the look fires, or None. `target`: the step's control
    as found now; `ours`: dialog_keys of what our own last action opened."""
    own = [c for c in controls if _own_words(c)]
    fields = [c for c in controls if c.get("kind") in FIELD_KINDS and not c.get("password")]
    secure = any(c.get("password") for c in controls)

    if any(c.get("dialog") == "alert" for c in controls):
        return Hit("dialog", "alert")
    # A CAPTCHA frame or box: its own short name, never a sentence that mentions one.
    if _any(_CAPTCHA, [c for c in controls if c.get("kind") not in _NOT_A_FRAME], most=40):
        return Hit("captcha", "frame")
    if _any(_CODE, controls):
        if secure:
            return Hit("code", "secure_field")
        if _any(_FIELD_CODE, fields) and _any(_CODE, own):
            return Hit("code", "code_field")
    if _any(_SIGN_IN, controls):
        if secure:
            return Hit("sign_in", "secure_field")
        if _any(_FIELD_USER, fields) and _any(_SIGN_IN, own):
            return Hit("sign_in", "user_field")
    if _any(_PAYMENT, controls) and _any(_FIELD_CARD, fields):
        return Hit("payment", "card_field")
    dialogs = [c for c in controls if c.get("dialog") in DIALOG_KINDS]
    if dialogs and not (target and target.get("dialog") in DIALOG_KINDS):
        if any(dialog_key(c) not in ours for c in dialogs):
            return Hit("dialog", "not_ours")
    return None


def dialogs_of(controls: list[dict]) -> frozenset:
    """The dialog items in a look (what our action opened, when it's done)."""
    return frozenset(dialog_key(c) for c in controls if c.get("dialog") in DIALOG_KINDS)
