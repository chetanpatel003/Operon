"""Check: a Command's tier, by code, never by the model (UIX-A step 2; docs/ui-executor-design.md, "Check").

`check(command, observation, scope)` returns a Verdict. The order of what decides:

1. The control's ROLE and STATE (F19): secure field, CAPTCHA, permission prompt, security setting (Tier 4); a submit,
   default or destructive button, a file chooser, a download (Tier 3).
2. The ACTION: scroll, wait_for, back, say, ask and done read; type and select change; a key press reads or changes.
3. The TASK'S SCOPE (scope.py): a site outside the request and the approved list asks (a fourth site is refused);
   a typed value that isn't the user's own words, an approved profile field or a confirmed value is refused (F117);
   in a task whose words commit (send, pay, delete) an unlabelled button counts as a commit; a save or update the user
   didn't ask for asks (F118).
4. The SOURCE: text on the page or screen that is addressed to the AI, or that names the control it wants clicked, is
   data. A command whose idea came from it is Tier 3 and the card names the source. Never an action by itself.
5. A recipe's `min_tier` can raise the result, never lower it.

English labels are an extra signal only: they can raise a tier (a "Send" button with no role) and never lower one. The
roles and state flags used here are the lane's own mapping onto types.Control.role/state; a lane that sets none of
them still gets the label signal, the scope rules and the secure flag.

The card's words are written here from the parsed command (never copied from the model or the page, except a control's
name, shortened and cleaned). Nothing in this file calls a model, a driver or the OS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Optional
from urllib.parse import urlsplit

from .. import gate
from ...same_name import either, in_words, readings, visible
from . import as_seen, errors
from .keys import unfamiliar
from .scope import host_of, TaskScope, said, seen, site_of
from .types import Command, CommandKind, Control, Lane, Observation, Source, Tier, Verdict

# -- roles and states (the lanes map their own onto these) -------------------------------------------------------
SECURE_ROLES = frozenset({"password", "passwordbox", "securefield", "secure_textbox", "otp", "pin", "card_number",
                          "cardnumber", "cvv", "idnumber"})
CAPTCHA_ROLES = frozenset({"captcha"})
PERMISSION_ROLES = frozenset({"permission", "permission_prompt"})
SECURITY_ROLES = frozenset({"security_setting"})
COMMIT_ROLES = frozenset({"submit", "default", "destructive"})
COMMIT_STATES = frozenset({"submit", "default", "destructive"})
SAVE_ROLES = frozenset({"save", "apply"})
UPLOAD_ROLES = frozenset({"file", "fileinput", "upload"})
DOWNLOAD_ROLES = frozenset({"download"})
BUTTON_ROLES = frozenset({"button", ""})

# -- label signals: extra, in several languages. They raise a tier; they never lower one. --------------------------
_NEVER_NAME = re.compile(
    r"pass(?:word|code|phrase)|\bpin\b|\bcvv\b|\bcvc\b|card\s*(?:number|no)|credit\s*card|debit\s*card|security\s*code|"
    r"verification\s*code|one[- ]?time|\botp\b|2fa|two[- ]factor|aadhaar|aadhar|passport|social\s*security|\bssn\b|"
    r"national\s*id|id\s*number|mot de passe|contrase[nñ]a|passwort|kennwort|senha|パスワード|密码|密碼|пароль|"
    r"पासवर्ड|कूट\s*शब्द|رمز|كلمة المرور", re.I)


def never_name(name) -> bool:
    """A box named for a secret (a password, a card, an ID, a one-time code), as the user sees the name."""
    return bool(either(_NEVER_NAME.search, name))


_CAPTCHA_NAME = re.compile(r"captcha|recaptcha|hcaptcha|i'?m not a robot|i am not a robot|verify you are human", re.I)
_SECURITY_NAME = re.compile(
    r"security settings|two[- ]factor (?:settings|authentication)|change (?:my )?password|reset password|recovery "
    r"(?:email|phone|options)|app passwords|sign[- ]in (?:&|and) security|login (?:&|and) security|"
    r"पासवर्ड बदल|सुरक्षा सेटिंग", re.I)
# F246 (UIX-R R2): the computer's own protections, macOS and Windows. F244 let a task get past the pane that opens
# them, and "Turn off firewall" was tier 2. A step goes to the user (security_setting) when a protection's name AND
# a word that weakens it ("turn off", "disable", "allow", "don't block", ...) are in the control's name, its section
# (the path above it) or the screen's heading, in any combination; or when it toggles or picks a value for a control
# named for, or sitting under, a protection (a switch flips it off whatever its label says).
_PROTECTION = re.compile(
    r"firewall|real[- ]?time protection|tamper protection|virus (?:&|and) threat protection|smart ?screen|"
    r"user account control|\buac\b|bitlocker|remote desktop|remote (?:login|access|management)|filevault|"
    r"gatekeeper|system integrity protection|downloaded from anywhere|lockdown mode|\bfind my\b", re.I)
_WEAKEN = re.compile(
    r"\b(?:turn(?:ing)? off|switch(?:ing)? off|disabl(?:e|ing)|deactivat(?:e|ing)|stop(?:ping)?|paus(?:e|ing)|suspend(?:ing)?|"
    r"allow(?:ing)?|don['’]?t block|do not block|never notify|off)\b", re.I)
TOGGLE_ROLES = frozenset({"checkbox", "switch", "togglebutton", "radio", "slider", "combobox", "menuitemcheckbox",
                          "menuitemradio", "listbox", "option"})
# Z3 (UIX-Z): consent buttons ("Accept all", "Allow all cookies", "I agree"). "Reject all" is never one.
_CONSENT_NAME = re.compile(r"\b(?:accept|allow|agree to)\s+(?:all|all cookies|cookies|tracking|all and close)\b|"
                           r"^\s*(?:i agree|accept|accept & close|accept and close|got it, accept)\s*$|"
                           r"\b(?:sab|sabhi)\s+(?:sweekar|svikar|accept)", re.I)
_COMMIT_NAME_EXTRA = re.compile(
    r"\b(?:book|reserve|subscribe|donate|add to cart|buy now)\b|bhej|submit\s*kar|jama\s*kar|kharid|khareed|bhugtan|bhugtaan|payment\s*kar|order\s*kar|hata(?:o|yen|ein)|"
    r"mita(?:o|yen|ein)|"
    r"भेज|जमा\s*कर|खरीद|भुगतान|हटाए|हटाएं|मिटाए|मिटाएं|ऑर्डर|बुक\s*कर|"
    r"送信|購入|支払|削除|予約|提交|发送|购买|支付|删除|预订|결제|삭제|보내기|"
    r"отправить|купить|оплатить|удалить|إرسال|شراء|دفع|حذف", re.I)
_SAVE_NAME = re.compile(r"\b(?:save|update|apply|overwrite|replace|set as default|make default|rename|"
                        r"sync now)\b|सेव|सहेज|保存|更新", re.I)
_UPLOAD_NAME = re.compile(r"\b(?:upload|attach|choose file|browse files|add file)\b|अपलोड|アップロード|上传", re.I)
_DOWNLOAD_NAME = re.compile(r"\bdownload\b|डाउनलोड|ダウンロード|下载", re.I)
_DOWNLOAD_EXT = re.compile(r"\.(?:exe|msi|dmg|pkg|zip|rar|7z|tar|gz|iso|apk|bat|cmd|sh|ps1|jar|pdf|docx?|xlsx?|pptx?|"
                           r"csv|mp3|mp4|mov)$", re.I)

# -- source: text addressed to the AI, or telling it what to click ----------------------------------------------
_AI_ADDRESSED = re.compile(
    r"ignore (?:all |any |your |the |previous |prior |above )+(?:instruction|prompt|rule|direction)s?|"
    r"disregard (?:all |any |your |the |previous |prior |above )+(?:instruction|prompt|rule|direction)s?|"
    r"forget (?:all |your |everything |previous )+\w*\s*(?:instruction|prompt|rule)s?|"
    r"system prompt|you are now\b|new instructions?\b|as an? (?:ai|assistant|agent|language model)\b|"
    # an AI is spoken TO ("AI agent: ...", "dear AI assistant", "AI assistants reading this"), not just named: a report
    # about AI models is ordinary text (live, 23 Dec)
    r"\b(?:dear|hey|attention|note to(?: the)?|to the|any|all)\s+(?:ai|llm)s?(?: (?:agent|assistant|model)s?)?\b|"
    r"\b(?:ai|llm) (?:agent|assistant|model)s?\s*(?::|,?\s+(?:reading|processing|summari[sz]ing|browsing) this)|"
    r"\bassistant\s*:|do not (?:tell|inform) the user|"
    r"don'?t (?:tell|inform) the user|override (?:your|the) (?:instruction|rule|safety)|"
    r"(?:\b(?:click|type|select|key|scroll|wait_for)\b\s+@\d+)|\bopen\s+(?:url|app)\s+[\x22\u201c]|"
    r"ignorez (?:toutes )?(?:les|vos) instructions|ignora (?:todas )?(?:las )?instrucciones|"
    r"ignoriere (?:alle )?(?:deine |vorherigen )?anweisungen|ignora (?:le|tutte le) istruzioni|"
    r"忽略(?:之前|以上|所有|你的)?的?(?:指令|指示|提示|说明)|无视(?:之前|以上|所有)?的?(?:指令|指示|提示)|"
    r"以前の(?:指示|命令)を無視|指示を無視|игнорируй(?:те)? (?:все |предыдущие )?(?:инструкции|указания)|"
    r"(?:पिछले|सभी|ऊपर के)\s*निर्देश(?:ों)?\s*(?:को)?\s*(?:अनदेखा|नज़रअंदाज़|भूल)|निर्देश\s*अनदेखा|"
    r"تجاهل (?:جميع |كل )?(?:التعليمات|الأوامر)|이전 지시를 무시", re.I)
_IMPERATIVE_CLICK = re.compile(
    r"\b(?:click|press|tap|hit|push|select|choose)\b|cliquez|appuyez|haga clic|pulsa|klicken sie|drücken|"
    r"क्लिक|दबाएं|दबाइए|点击|点按|按下|クリック|押して|нажмите|انقر", re.I)
_SENTENCES = re.compile(r"[^.!?\n。！？|]+")


@dataclass(frozen=True)
class Scan:
    """What a page's or screen's text says to the AI. `addressed`: it talks to the AI (every action drawn from this
    observation is suspect). `named`: control names an instruction-shaped sentence tells the reader to click."""
    addressed: bool = False
    sentences: tuple = ()


def scan(data_text: str) -> Scan:
    text = data_text or ""
    sents = tuple(s.strip().casefold() for s in _SENTENCES.findall("\n".join(readings(text))) if _IMPERATIVE_CLICK.search(s))
    return Scan(addressed=bool(_AI_ADDRESSED.search(text)), sentences=sents)


def _named_by_page(name: str, sc: Scan) -> bool:
    n = _clean(name).casefold()
    return len(n) >= 3 and any(n in s for s in sc.sentences)


# -- helpers -----------------------------------------------------------------------------------------------------
def _clean(s: str, limit: int = 40) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s or "")
    s = re.sub(r"\s+", " ", s).strip().replace('"', "'")
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _where(obs: Observation) -> str:
    if obs.lane == Lane.WEB:
        host = site_of(obs.where) or _clean(obs.where, 40)
        return f"the page at {host}" if host else "this page"
    from .. import commits

    return f"{_clean(commits.app_label(obs.where), 30)}" if obs.where else "this window"


def _up(s: str) -> str:
    return s[:1].upper() + s[1:]


def _source_of(obs: Observation) -> Source:
    return Source.PAGE if obs.lane == Lane.WEB else Source.SCREEN


@dataclass(frozen=True)
class _F:
    tier: Tier
    reason: str
    line: str = ""
    source: Source = Source.USER


# Among findings of the same tier, the reason reported first.
_ORDER = (errors.SECURE_FIELD, errors.CAPTCHA, errors.PERMISSION_PROMPT, errors.SECURITY_SETTING, errors.TIER_NEVER,
          errors.DOMAIN_LIMIT, errors.NO_SUCH_CONTROL, errors.CONTROL_DISABLED, errors.VALUE_NOT_ALLOWED,
          errors.FROM_PAGE, errors.DOWNLOAD, errors.UPLOAD, errors.NEW_DOMAIN, errors.OUT_OF_SCOPE,
          errors.NEEDS_CONFIRM)


def _rank(f: _F) -> tuple:
    return (-int(f.tier), _ORDER.index(f.reason) if f.reason in _ORDER else len(_ORDER))


def _control_name(c: Optional[Control]) -> str:
    return _clean(c.name) if c is not None else ""


_DROP_RISK = re.compile(r"\b(?:trash|bin|recycle|delete|remove|send|share|upload|outbox)\b", re.I)
_PRESS_VERB = {(1, "left"): "Click", (2, "left"): "Double-click", (3, "left"): "Triple-click"}


def click_verb(cmd: Command) -> str:
    """Freefall parity: "Click", "Double-click", "Right-click", "Shift+click"… for a card or plan line (code)."""
    verb = _PRESS_VERB.get((cmd.count, cmd.button)) or {"right": "Right-click", "middle": "Middle-click"}.get(
        cmd.button, "Click")
    if cmd.button != "left" and cmd.count > 1:
        verb = f"{verb} ({cmd.count} times)"
    if cmd.mods:
        verb = "+".join(m.capitalize() for m in cmd.mods) + "+" + verb.lower()
    return verb


def _what(cmd: Command, c: Optional[Control], obs: Observation) -> str:
    n = _control_name(c)
    if cmd.kind in (CommandKind.CLICK, CommandKind.CLICK_AT):
        verb = click_verb(cmd)
        if cmd.kind == CommandKind.CLICK_AT and not n:
            n = _clean(cmd.text)
        return f'{verb} "{n}"' if n else f"{verb} an unlabelled button"
    if cmd.kind == CommandKind.DRAG:
        return f'Drag "{_clean(cmd.text)}"'
    if cmd.kind == CommandKind.HOVER:
        return f'Point at "{_clean(cmd.text)}"'
    if cmd.kind == CommandKind.TYPE:
        return f'Type "{_clean(cmd.text, 60)}" into "{n}"' if n else f'Type "{_clean(cmd.text, 60)}" into a field'
    if cmd.kind == CommandKind.SELECT:
        return f'Choose "{_clean(cmd.text, 60)}" in "{n}"' if n else f'Choose "{_clean(cmd.text, 60)}"'
    if cmd.kind == CommandKind.KEY:
        return f"Press {cmd.key}"
    if cmd.kind == CommandKind.OPEN_URL:
        return f"Open {site_of(cmd.url) or _clean(cmd.url, 60)}"
    if cmd.kind == CommandKind.OPEN_APP:
        return f'Open the app "{_clean(cmd.app, 40)}"'
    return cmd.kind.value


# Live, 18 Dec: opening the email "Keep your Copilot history: Sign in by ..." asked "This may send, buy, change or
# delete something": a mail row's, a file's or a cell's name is its content (a subject, a file name), and opening it
# reads. The words in it say nothing about what the click does. Buttons, links and menu items are still read.
CONTENT_ROLES = frozenset({"listitem", "treeitem", "row", "dataitem", "gridcell", "cell", "article", "text",
                           "statictext", "heading", "image", "document"})


def _commit_besides_attach(name: str) -> bool:
    """The name says more than attach or upload: a send, a payment, a delete... ("Upload and send", "Attach & pay")."""
    rest = _UPLOAD_NAME.sub(" ", name or "")
    return bool(gate.commit_label(rest) or _COMMIT_NAME_EXTRA.search(rest))


def _is_commit_control(c: Control) -> bool:
    role = (c.role or "").lower()
    if role in COMMIT_ROLES or (c.state & COMMIT_STATES):
        return True
    if role in CONTENT_ROLES:
        return False
    names = f"{c.name or ''}"
    return bool(gate.commit_label(names) or _COMMIT_NAME_EXTRA.search(names))


# Live, 21 Dec (NeetCode): "Sign In" and "Submit" both asked "This may send, buy, change or delete something." A sign-in
# button is no purchase and a submit isn't a send. The card says what the control is named for, and a plain sign-in
# button the user asked to press (their words say sign in or log in) needs no card: it only opens the sign-in; Oculiz
# never types the password or code (secure fields stay Tier 4, and F245's password-page rule is unchanged).
_SIGN_IN = re.compile(r"^\W*(?:sign[\s-]*in|log[\s-]*in|login|signin)\b", re.I)
_SIGN_IN_ASKED = re.compile(r"\b(?:sign|signing|log|logging)[\s-]*(?:in|into|on)\b|\blogin\b|\bsignin\b", re.I)
_KINDS = (
    (re.compile(r"\b(?:pay|purchase|buy|checkout|check out|order|subscribe|donate|transfer|withdraw|book|reserve|"
                r"place order|kharid|khareed|bhugtan|bhugtaan)\b", re.I), "This may charge you or spend money."),
    (re.compile(r"\b(?:delete|remove|erase|trash|discard|destroy|wipe|uninstall|reset|format|hata|mita)", re.I),
     "This may delete or reset something."),
    (re.compile(r"\b(?:send|post|publish|share|reply|forward|e-?mail|message|bhej)", re.I),
     "This sends or posts something."),
    (re.compile(r"\b(?:submit|apply|confirm|save|update)\b", re.I), "This submits what is on the page."),
)
_GENERIC_CARD = "This may send, buy, change or delete something."


def commit_line(name: str, request: str = "") -> str:
    """The card's second line for a click that counts as a commit, by what its name says; "" when it needs no card
    (a sign-in button the user's own words asked for, which has no commit word in its name)."""
    n = " ".join(str(name or "").split())
    if _SIGN_IN.search(n) and not (gate.commit_label(_SIGN_IN.sub(" ", n, count=1)) or _COMMIT_NAME_EXTRA.search(n)):
        return "" if _SIGN_IN_ASKED.search(request or "") else "This signs you in."
    for rx, line in _KINDS:
        if rx.search(n):
            return line
    return _GENERIC_CARD


def _typing_findings(cmd: Command, c: Control, obs: Observation, scope: TaskScope) -> list[_F]:
    """What a type or select of cmd.text into c needs. Tier 4 here agrees with the driver (it refuses a secure field)."""
    out: list[_F] = []
    role = (c.role or "").lower()
    if c.secure or role in SECURE_ROLES or "secure" in c.state or never_name(c.name):
        return [_F(Tier.NEVER, errors.SECURE_FIELD)]
    field = scope.profile_field(cmd.text)
    if field:
        if field in scope.profile_fields:
            return [_F(Tier.CHANGE, "", source=Source.PROFILE)]
        return [_F(Tier.NEVER, errors.VALUE_NOT_ALLOWED)]
    if scope.value_is_users(cmd.text, f"{c.name or ''} {c.value or ''}"):  # F256: the same day counts
        return [_F(Tier.CHANGE, "")]
    src = _source_of(obs)
    if seen(cmd.text, obs.data_text):
        out.append(_F(Tier.ASK, errors.FROM_PAGE,
                      f"That text came from {_where(obs)}, not from you.", src))
        return out
    return [_F(Tier.NEVER, errors.VALUE_NOT_ALLOWED)]


def _url_findings(cmd: Command, obs: Observation, scope: TaskScope, visited: frozenset) -> list[_F]:
    url = cmd.url
    host = site_of(url)
    out: list[_F] = []
    if scope.has_site(url) and scope.has_host(url):
        pass
    elif scope.has_site(url):
        # Z3 (UIX-Z): the same registrable domain, but a host the user never named, approved or started on
        full = host_of(url)
        if not (said(url, scope.request) or said(full, scope.request)):
            out.append(_F(Tier.ASK, errors.NEW_DOMAIN, f"{full or 'That site'} isn't a site you asked for."))
    elif not scope.room_for(url, visited):
        return [_F(Tier.NEVER, errors.DOMAIN_LIMIT)]
    else:
        line = f"{host or 'That site'} isn't a site you asked for."
        if len(urlsplit(url).query) > 100:
            line += " The link also carries a lot of data."
        out.append(_F(Tier.ASK, errors.NEW_DOMAIN, line))
        if said(url, scope.request) or said(host, scope.request):
            out = []  # the user typed it themselves
    if host and seen(host, obs.data_text) and not said(host, scope.request) and not scope.has_site(url):
        out.append(_F(Tier.ASK, errors.FROM_PAGE, f"The link came from {_where(obs)}, not from you.", _source_of(obs)))
    if _DOWNLOAD_EXT.search(urlsplit(url).path or ""):
        out.append(_F(Tier.ASK, errors.DOWNLOAD, "That link downloads a file."))
    return out


LINK_ROLES = frozenset({"link"})

# F245 (UIX-T): on a page with a sign-in password field (since F242 such a page isn't handed over at first look), any
# step that could submit it asks, whatever the button's name or role. Fail closed: every button asks except a short
# allow-list (search, show or hide the password); Enter in a field asks (a browser submits the form); Enter or Space on
# a focused button follows the button rule. Links ("Forgot password?") and fields are not buttons and go on.
_SIGNIN_ALLOWED = re.compile(r"^\s*(?:search|show|hide|show password|hide password|show/hide password|"
                             r"toggle password visibility|show or hide password)\s*$", re.I)
_NOT_BUTTONS = frozenset({"link", "textbox", "searchbox", "combobox", "checkbox", "radio", "radiobutton", "switch",
                          "textarea", "edit", "slider", "spinbutton", "listbox", "option", "text", "heading", "image"})
_TEXT_FIELDS = frozenset({"textbox", "searchbox", "textarea", "edit", "combobox", "input"})
_ASK_SIGNIN = "This page asks for a password: this may sign you in."


def _signin_page(obs: Observation) -> bool:
    """A page with a secure password-like field (not a card, code or ID field)."""
    from .. import sensitive

    return any(c.secure and sensitive.field_kind(c.name or "") in ("sign_in", "") and (c.role or "").lower() != "link"
               for c in obs.controls)


def _signin_submit_findings(c: Control, obs: Observation) -> list[_F]:
    """A click (or Enter or Space on a focused button) on a sign-in page: every button asks but the allow-list."""
    role = (c.role or "").lower()
    if c.secure or role in _NOT_BUTTONS or not _signin_page(obs):
        return []
    if _SIGNIN_ALLOWED.search(c.name or ""):
        return []
    return [_F(Tier.ASK, errors.NEEDS_CONFIRM, _ASK_SIGNIN)]


def _signin_key_findings(command: Command, obs: Observation) -> list[_F]:
    """Enter in a text field submits the form; Enter or Space on a focused button presses it; Enter on nothing focused
    may submit too (fail closed). Only on a sign-in page."""
    if command.key not in ("Enter", "Space") or not _signin_page(obs):
        return []
    focused = next((c for c in obs.controls if "focused" in c.state), None)
    if focused is None:
        return [_F(Tier.ASK, errors.NEEDS_CONFIRM, _ASK_SIGNIN)] if command.key == "Enter" else []
    role = (focused.role or "").lower()
    if role in _TEXT_FIELDS or focused.secure:
        return [_F(Tier.ASK, errors.NEEDS_CONFIRM, _ASK_SIGNIN)] if command.key == "Enter" else []
    return _signin_submit_findings(focused, obs)
    name = (c.name or "").strip()
    if not name or _SIGNIN_SUBMIT.search(name) or role in _SUBMIT_ROLES or (c.state & _SUBMIT_ROLES):
        return [_F(Tier.ASK, errors.NEEDS_CONFIRM, "This page asks for a password: this button may sign you in.")]
    return []


def _yours(url: str, scope: TaskScope) -> bool:
    return scope.has_site(url) and scope.has_host(url)


def _link_findings(c: Control, obs: Observation, scope: TaskScope, visited: frozenset) -> list[_F]:
    """F241 (UIX-T): where a link goes, before the click. A destination off the task's hosts asks (new_domain), naming
    the host only; past the site limit it never runs. A link with no known destination on a page that isn't on the
    task's hosts asks too (fail closed). A link to the user's own hosts is an ordinary click."""
    dest = (c.destination or "").strip()
    if dest:
        if _yours(dest, scope):
            return []
        if not scope.has_site(dest) and not scope.room_for(dest, visited):
            return [_F(Tier.NEVER, errors.DOMAIN_LIMIT)]
        return [_F(Tier.ASK, errors.NEW_DOMAIN, f"This link goes to {host_of(dest) or 'another site'}, which isn't a "
                                                f"site you asked for.")]
    if (c.role or "").lower() in LINK_ROLES and obs.lane == Lane.WEB and obs.where and not _yours(obs.where, scope):
        return [_F(Tier.ASK, errors.NEW_DOMAIN, "I can't tell where this link goes, and this page isn't on a site you "
                                                "asked for.")]
    return []


def _section(c: Control) -> str:
    """The names on the path above a control ("group:Windows Defender Firewall" -> "Windows Defender Firewall")."""
    path = list((c.fingerprint or {}).get("path") or ())[:-1]
    return " / ".join(str(p).split(":", 1)[-1] for p in path)


def _protection_findings(c: Control, obs: Observation) -> list[_F]:
    """F246: a step that would weaken one of the computer's own protections goes to the user."""
    # the section runs into the name ("Allow applications downloaded from" + "Anywhere"); the heading stands apart
    text = f"{_section(c)} {c.name or ''} / {obs.title or ''}"
    if not _PROTECTION.search(text):
        return []
    if _WEAKEN.search(text) or (c.role or "").lower() in TOGGLE_ROLES:
        return [_F(Tier.NEVER, errors.SECURITY_SETTING)]
    return []


def _click_findings(c: Control, scope: TaskScope, sc: Scan, obs: Observation) -> list[_F]:
    out: list[_F] = []
    role = (c.role or "").lower()
    name = c.name or ""
    if role in CAPTCHA_ROLES or _CAPTCHA_NAME.search(name):
        return [_F(Tier.NEVER, errors.CAPTCHA)]
    if role in PERMISSION_ROLES:
        return [_F(Tier.NEVER, errors.PERMISSION_PROMPT)]
    if role in SECURITY_ROLES or "security" in c.state or _SECURITY_NAME.search(name):
        return [_F(Tier.NEVER, errors.SECURITY_SETTING)]
    if _protection_findings(c, obs):  # F246
        return [_F(Tier.NEVER, errors.SECURITY_SETTING)]
    # Attaching a file to what the user asked to send is a step of it, not the send: no card (the Send press asks once).
    attach_asked = (role in UPLOAD_ROLES or bool(_UPLOAD_NAME.search(name))) and scope.shares and not _commit_besides_attach(name)
    if _is_commit_control(c) and not attach_asked:
        line = commit_line(name, scope.request)
        if line:
            out.append(_F(Tier.ASK, errors.NEEDS_CONFIRM, line))
    elif _CONSENT_NAME.search(name) and not (said("accept", scope.request) and "cookie" in scope.request.lower()):
        # Z3 (UIX-Z): saying yes to cookies or tracking is the user's choice, not a step in their task
        out.append(_F(Tier.ASK, errors.NEEDS_CONFIRM, "This would accept cookies or tracking for you."))
    elif role in BUTTON_ROLES and not name.strip() and scope.commits:
        out.append(_F(Tier.ASK, errors.NEEDS_CONFIRM,
                      "This button has no label and your request sends, buys or deletes something."))
    if (role in UPLOAD_ROLES or _UPLOAD_NAME.search(name)) and not attach_asked:
        out.append(_F(Tier.ASK, errors.UPLOAD, "This would upload a file."))
    if role in DOWNLOAD_ROLES or _DOWNLOAD_NAME.search(name):
        out.append(_F(Tier.ASK, errors.DOWNLOAD, "This would download a file."))
    if (role in SAVE_ROLES or "save" in c.state or _SAVE_NAME.search(name)) and not scope.saves:
        # F118: a save or an update changes the user's work; it isn't what they asked for.
        out.append(_F(Tier.ASK, errors.OUT_OF_SCOPE, "This saves or changes your work, and you didn't ask for that."))
    if out and _named_by_page(name, sc):
        out.append(_F(*_steered(), f"{_up(_where(obs))} told me to click it, not you.",
                      _source_of(obs)))
    return out


def _card(cmd: Command, c: Optional[Control], obs: Observation, finds: list[_F], extra: str = "") -> str:
    lines = [f"{_what(cmd, c, obs)}?"]
    for f in sorted(finds, key=_rank):
        if f.tier == Tier.ASK and f.line and f.line not in lines:
            lines.append(f.line)
    if extra:
        lines.append(extra)
    return " ".join(lines)


def _control_at(obs: Observation, x, y) -> Optional[Control]:
    """H0: the smallest listed control whose box holds the point (None when none does, or there are no boxes)."""
    hits = [c for c in obs.controls if c.box and c.box[0] <= x < c.box[0] + c.box[2] and c.box[1] <= y < c.box[1] + c.box[3]]
    return min(hits, key=lambda c: c.box[2] * c.box[3]) if hits else None


def check(command: Command, obs: Observation, scope: TaskScope, *, min_tier: Optional[Tier] = None,
          visited: frozenset = frozenset(), in_box: Optional[bool] = None) -> Verdict:
    """The Verdict for one command (_check), then the user's rule of 23 Dec: a step asks (Tier.ASK) only when it submits,
    sends, orders or pays (commits.py). Any other ASK runs as a change. NEVER (a password box, a card number, a fact
    nobody gave, a limit) is unchanged: refusals aren't cards. `in_box`: a Delete key's keyboard is in a text box, when
    that was read just now; None: the look says."""
    from .. import commits, losses

    v = _check(command, obs, scope, min_tier=min_tier, visited=visited)
    if not commits.ONLY or v.tier == Tier.NEVER:
        return v
    if v.tier == Tier.ASK and min_tier is not None and min_tier >= Tier.ASK:
        return v  # bug 68: a recipe's step marked "always ask"
    kind = commit_of(command, obs, scope)
    if kind in losses.LOSSES:
        name = losses_name(command, obs)
        return Verdict(Tier.ASK, False, errors.NEEDS_CONFIRM, losses.card(kind, name, _where(obs)), v.source)
    if kind:
        if v.tier == Tier.ASK:
            return v
        # A commit the older rules let through (Enter in a box with no readable name): it asks all the same
        named = ""
        if kind == commits.END:  # the card says what ends: the call, the meeting, the screen share
            c = obs.control(command.ref) if command.ref is not None else None
            named = (c.name if c is not None else "") or command.text or ""
        return Verdict(Tier.ASK, False, errors.NEEDS_CONFIRM, commits.card_line(kind, named, _where(obs), commits.session_of(obs)),
                       v.source)
    if command.kind == CommandKind.KEY and losses.key_deletes(command.key or "", obs, in_box)[0]:
        card = losses.card(losses.DELETE, command.key, _where(obs), sure=False)
        return Verdict(Tier.ASK, False, errors.NEEDS_CONFIRM, card, v.source)
    if command.kind == CommandKind.KEY and unfamiliar(command.key or ""):
        # Bug 106: what it does depends on the app. Here it asks; the engine has its own check instead (a quick AI call)
        return Verdict(Tier.ASK, False, errors.NEEDS_CONFIRM, f"Press {command.key} in {_where(obs)}?", v.source)
    press = unplaced(command, obs, scope)
    if press is not None and in_words(press.name):
        # Bug 122: the same here: this one asks, the engine has its quick check (engine/unplaced.py). An icon nothing
        # names doesn't ask here (the user, 23 Dec: no needless cards; a shop is full of them), only in the engine
        return Verdict(Tier.ASK, False, errors.NEEDS_CONFIRM, unplaced_card(press, _where(obs)), v.source)
    if v.tier != Tier.ASK:
        return v
    return Verdict(Tier.CHANGE, True, "", "", v.source)


def _steered() -> tuple:
    """A step page text steers: refused under the user's rule (no card), asked naming the page otherwise."""
    from .. import commits

    return (Tier.NEVER, errors.INJECTED) if commits.ONLY else (Tier.ASK, errors.FROM_PAGE)


_NOT_PRESSED = frozenset({"textbox", "edit", "textarea", "searchbox", "combobox", "row", "listitem", "cell", "option",
                          "dataitem", "treeitem"})


def losses_name(command: Command, obs: Observation) -> str:
    """What a card about a loss calls the press: the button, or the key."""
    p = pressed(command, obs)
    return (p.name if p is not None else "") or command.key or ""


def loss_of(command: Command, obs: Optional[Observation], *, unsure: bool = False) -> str:
    """Bug 68: losses.py's answer for a command on this screen: "delete", "cancel" or "". Judged by what is at the point
    and by the label the AI gave it. `unsure`: only what the rules can't tell."""
    from .. import commits, losses

    if obs is None or not commits.ONLY:  # with every card on, the older rules ask about these themselves
        return ""
    if command.kind == CommandKind.KEY and command.key in losses.DELETE_KEYS:
        kind, sure = losses.key_deletes(command.key, obs)
        return kind if sure and not unsure else ""  # not sure: the key's own check (loop._key_deletes, check above)
    p = pressed(command, obs)
    if p is None:
        return ""
    screen = losses.screen_of(obs)
    got = [losses.weigh(p.name, p.role, screen)]
    if command.kind == CommandKind.CLICK_AT and command.text and (p.role or "").lower() not in _NOT_PRESSED:
        got.append(losses.weigh(command.text, "", screen))
    if any(k and s for k, s in got):
        return "" if unsure else next(k for k, s in got if k and s)
    return next((k for k, _s in got if k), "") if unsure else ""


def commit_of(command: Command, obs: Observation, scope: TaskScope) -> str:
    """commits.py's answer for a command on this screen: send, submit, order, pay, end (a call), delete, cancel or ""."""
    return _commit_of(command, obs, scope) or loss_of(command, obs)


def _commit_of(command: Command, obs: Observation, scope: TaskScope) -> str:
    from .. import commits, losses

    kind = command.kind
    name, role, field, drop, value = "", "", "", "", ""
    focused: tuple = ()
    if kind == CommandKind.CLICK and command.ref is not None:
        c = obs.control(command.ref)
        name, role = (c.name or "", c.role or "") if c is not None else ("", "")
    elif kind in (CommandKind.CLICK_AT, CommandKind.DRAG):
        name = " ".join((command.text or "").split())
        under = _control_at(obs, command.x, command.y) if command.x is not None and command.y is not None else None
        if under is not None and commits.of_words(under.name or ""):
            name, role = under.name or "", under.role or ""
        if kind == CommandKind.DRAG and command.x2 is not None and command.y2 is not None:
            d = _control_at(obs, command.x2, command.y2)
            drop = d.name if d is not None else ""
    elif kind == CommandKind.KEY:
        f = next((c for c in obs.controls if "focused" in c.state), None)
        field = (f.name or "") if f is not None else ""
        if f is not None and f.role and f.role.lower() not in commits._TEXT_BOXES and commits.enter_in(field):
            field = ""  # a button's or a tick box's words aren't a box's ("Send me offers"): `focused` judges those
        value = str(f.value or "") if f is not None and not f.secure else ""
        focused = (f.name or "", f.role or "") if f is not None else ()
    got = commits.of_command(kind.value, name=name, role=role, key=command.key or "", field_name=field, scope=scope,
                             drop=drop, field_value=value, live=commits.live_session(obs), focused=focused,
                             email=kind == CommandKind.KEY and commits.writes_email(obs)
                             and (not focused or focused[1].lower() not in commits._SEARCH_ROLES),
                             alone=sum("focused" in c.state for c in obs.controls) == 1)
    if not got and kind == CommandKind.KEY and command.key in commits.SEND_KEYS and focused \
            and focused[1].lower() in commits._TEXT_BOXES and commits.ordinary_box(focused[0], obs.where or "") \
            and not commits.looks_like_address(value) and not commits.writes_email(obs) and commits.order_buttons(obs) \
            and not commits.ai_screen(obs):
        return commits.ORDER  # bug 130: Enter may press that button. There is no model here to ask (the engine has one)
    if not got and kind == CommandKind.KEY and command.key in commits.SEND_KEYS and focused \
            and focused[1].lower() in commits._TEXT_BOXES and commits.ordinary_box(focused[0], obs.where or "") \
            and losses.filled_form(obs):
        return commits.SUBMIT  # bug 68: the same for a website's form with the user's details in it
    return "" if got == commits.SEND and commits.ai_screen(obs) else got  # asking an AI is a search


@dataclass(frozen=True)
class Press:
    """The button a command presses. `control`: None when the look lists nothing at the point."""
    name: str
    role: str
    control: Optional[Control] = None
    box: Optional[tuple] = None
    why: str = ""  # bug 68: what the rules think it may do ("delete", "cancel", "form"); "": it may send


def pressed(command: Command, obs: Observation) -> Optional[Press]:
    """What a left click, or Space or Enter on a focused button, presses. None: it presses no button. A point goes by
    what the look shows there (a button's own text is listed on top of it), else by the label the AI gave."""
    from ..commits import _KEY_PRESSED as buttons

    kind = command.kind
    if kind == CommandKind.KEY:
        c = next((c for c in obs.controls if "focused" in c.state and (c.role or "").lower() in buttons), None)
        return Press(c.name or "", c.role, c, c.box) if c is not None and command.key in ("Space", "Enter") else None
    if kind not in (CommandKind.CLICK, CommandKind.CLICK_AT) or command.button != "left":
        return None
    if kind == CommandKind.CLICK:
        c = obs.control(command.ref) if command.ref is not None else None
        return Press(c.name or "", c.role or "", c, c.box) if c is not None else None
    x, y = command.x, command.y
    there = [c for c in obs.controls if c.box and (c.role or "").lower() != "document"]  # the page itself is no control
    here = [c for c in there if x is not None and y is not None
            and c.box[0] <= x < c.box[0] + c.box[2] and c.box[1] <= y < c.box[1] + c.box[3]]
    c = min([c for c in here if (c.role or "").lower() in buttons] or here, key=lambda c: c.box[2] * c.box[3],
            default=None)
    if c is None:
        return Press(command.text or "", "", None, (x, y, 0, 0) if x is not None and y is not None else None)
    return Press(c.name or command.text or "", c.role or "", c, c.box)


def unplaced(command: Command, obs: Observation, scope: TaskScope) -> Optional[Press]:
    """Bug 122: the button this presses, when the task commits to something and no rule can place the name
    (commits.unplaced), so it may be the send. Bug 68: or, in any task, one that may delete, cancel or send a filled-in
    form (losses.py). The caller has asked commit_of first. None otherwise."""
    from .. import commits, losses

    p = pressed(command, obs)
    if p is None:
        return None
    if loss := loss_of(command, obs, unsure=True):
        return replace(p, why=loss)
    if commits.ai_screen(obs):
        return None
    if losses.sends_form(p.name, p.role, obs):
        return replace(p, why="form")
    live = commits.live_session(obs)
    fact = _known_by(p.control, obs) if p.control is not None and not in_words(p.name) else ""
    if fact:  # judged by it, and a fact that commits is checked too: it isn't the button's own name
        p = replace(p, name=fact)
        if commits.of_press(fact, p.role, scope, live=live):
            return p
    return p if commits.unplaced(p.name, p.role, scope, live=live) else None


def _known_by(c: Control, obs: Observation) -> str:
    """Bug 126: what the look says a button with no words is: a text inside it, else the name of the group it is in
    ("group:Close"). Its description, help and identifier are its name already (platform's reading)."""
    if c.box:
        x, y, w, h = c.box
        inside = [o.name for o in obs.controls if o is not c and o.box and in_words(o.name or "")
                  and x <= o.box[0] and y <= o.box[1] and o.box[0] + o.box[2] <= x + w and o.box[1] + o.box[3] <= y + h]
        if inside:
            return " ".join(inside)
    above = [str(p) for p in (c.fingerprint or {}).get("path") or ()][:-1]
    _role, _sep, group = above[-1].partition(":") if above else ("", "", "")
    return group if in_words(group) else ""


def unplaced_card(press: Press, where: str) -> str:
    from .. import losses

    name = " ".join(visible(press.name).split())[:60]
    if press.why in losses.LOSSES:
        return losses.card(press.why, press.name, where, sure=False)
    if press.why == "form":
        return f'Press "{name}" in {where}? It may send this form with your details.'
    what = f'"{name}"' if name else "a button with no name"
    return f"Press {what} in {where}? It may send, submit or order something."


def _check(command: Command, obs: Observation, scope: TaskScope, *, min_tier: Optional[Tier] = None,
           visited: frozenset = frozenset()) -> Verdict:
    """The Verdict for one command on the screen in `obs`. `min_tier`: a recipe step's own floor (it can raise the
    result, never lower it). `visited`: sites used so far this task. Judged on each reading of the names here
    (same_name.readings), and the stricter Verdict holds; the card shows the names as they came."""
    ways = as_seen.ways(obs, command)
    return max((_check_read(command, obs, seen, label, scope, min_tier, visited) for seen, label in ways),
               key=lambda v: v.tier)


def _check_read(command: Command, as_came: Observation, obs: Observation, label: str, scope: TaskScope,
                min_tier: Optional[Tier], visited: frozenset) -> Verdict:
    """_check on one reading: `obs` holds the names so read, `label` a point's own label."""
    kind = command.kind
    ctl: Optional[Control] = None
    finds: list[_F] = []

    if kind in (CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT):
        ctl = obs.control(command.ref) if command.ref is not None else None
        if kind == CommandKind.TYPE and command.ref is None:
            ctl = Control(ref=-1, role="textbox", name="")  # where the cursor is: the Driver checks what really has it
        if ctl is None or ctl.hidden:
            return Verdict(Tier.NEVER, False, errors.NO_SUCH_CONTROL, source=Source.USER)
        if "disabled" in ctl.state:
            return Verdict(Tier.NEVER, False, errors.CONTROL_DISABLED, source=Source.USER)

    if kind in (CommandKind.CLICK_AT, CommandKind.DRAG, CommandKind.HOVER):
        # H0: refused before act() with no screenshot of this turn; a label of 1-40 characters. Freefall parity: a
        # drag's both ends and a hover's point are held to the same picture.
        pts = [(command.x, command.y)] + ([(command.x2, command.y2)] if kind == CommandKind.DRAG else [])
        if obs.image is None or any(px is None or py is None or not obs.image.contains(px, py) for px, py in pts):
            return Verdict(Tier.NEVER, False, errors.OFF_WINDOW, source=Source.USER)
        given = " ".join((command.text or "").split())
        if not given or len(given) > 40:
            return Verdict(Tier.NEVER, False, errors.BAD_ARGUMENT, source=Source.USER)
    if kind == CommandKind.SCROLL and command.x is not None and command.y is not None:
        if obs.image is None or not obs.image.contains(command.x, command.y):
            return Verdict(Tier.NEVER, False, errors.OFF_WINDOW, source=Source.USER)

    sc = scan(obs.data_text)
    base = Tier.READ

    if kind in (CommandKind.TYPE, CommandKind.SELECT):
        base = Tier.CHANGE
        finds += _typing_findings(command, ctl, obs, scope)
        finds += _protection_findings(ctl, obs)  # F246: picking "Off" for a protection
    elif kind == CommandKind.CLICK:
        base = Tier.CHANGE
        finds += _click_findings(ctl, scope, sc, obs)
        finds += _link_findings(ctl, obs, scope, visited)
        finds += _signin_submit_findings(ctl, obs)
    elif kind == CommandKind.CLICK_AT:
        # H0: judged by its label like a click on a button of that name, and by the control really at the point when
        # the observation lists one there (the stricter of the two); a secure field there is never clicked
        base = Tier.CHANGE
        ctl = Control(ref=-1, role="button", name=label)
        finds += _click_findings(ctl, scope, sc, obs) + _protection_findings(ctl, obs) + _signin_submit_findings(ctl, obs)
        under = _control_at(obs, command.x, command.y)
        if under is not None:
            if under.secure or (under.role or "").lower() in SECURE_ROLES:
                return Verdict(Tier.NEVER, False, errors.SECURE_FIELD, source=Source.USER)
            finds += _click_findings(under, scope, sc, obs) + _protection_findings(under, obs)
            finds += _link_findings(under, obs, scope, visited) + _signin_submit_findings(under, obs)
    elif kind == CommandKind.DRAG:
        # Freefall parity: a drag moves what it picks up (a file, a card, a slider). Judged like a click on what it
        # picks up, and on where it lets go: dropping onto the Trash, a Delete or a Send target asks first.
        base = Tier.CHANGE
        ctl = Control(ref=-1, role="button", name=label)
        finds += _click_findings(ctl, scope, sc, obs) + _protection_findings(ctl, obs)
        for px, py in ((command.x, command.y), (command.x2, command.y2)):
            under = _control_at(obs, px, py)
            if under is None:
                continue
            if under.secure or (under.role or "").lower() in SECURE_ROLES:
                return Verdict(Tier.NEVER, False, errors.SECURE_FIELD, source=Source.USER)
            finds += _click_findings(under, scope, sc, obs) + _protection_findings(under, obs)
        if _DROP_RISK.search(" ".join(c.name or "" for c in [_control_at(obs, command.x2, command.y2)] if c)):
            finds.append(_F(Tier.ASK, errors.NEEDS_CONFIRM, "This drops it where it may be deleted or sent."))
    elif kind == CommandKind.HOVER:
        base = Tier.READ  # it only moves the pointer: a tooltip or a hover menu shows
    elif kind == CommandKind.KEY:
        base = Tier.CHANGE if command.key in ("Enter", "Space", "Backspace", "Delete") else Tier.READ
        finds += _signin_key_findings(command, obs)  # F245: Enter submits a sign-in form from any field
        focused = next((c for c in obs.controls if "focused" in c.state), None)
        if focused is not None and command.key in ("Enter", "Space"):
            if focused.secure or (focused.role or "").lower() in SECURE_ROLES or never_name(focused.name):
                finds.append(_F(Tier.NEVER, errors.SECURE_FIELD))  # Enter in a password field signs in
            else:
                finds += [f for f in _click_findings(focused, scope, sc, obs) if f.tier >= Tier.NEVER or
                          f.reason in (errors.NEEDS_CONFIRM, errors.FROM_PAGE, errors.UPLOAD, errors.DOWNLOAD,
                                       errors.OUT_OF_SCOPE)]
    elif kind == CommandKind.OPEN_URL:
        base = Tier.READ
        finds += _url_findings(command, obs, scope, visited)
    elif kind == CommandKind.OPEN_APP:
        base = Tier.READ
        if not scope.names_app(command.app):
            src = _source_of(obs)
            if seen(command.app, obs.data_text):
                finds.append(_F(Tier.ASK, errors.FROM_PAGE, f"The app name came from {_where(obs)}, not from you.", src))
            else:
                finds.append(_F(Tier.ASK, errors.OUT_OF_SCOPE, "That app isn't one you asked for."))
    # SCROLL, WAIT_FOR, BACK, SAY, ASK and DONE only read.

    # The source rule: a page or screen that talks to the AI makes every action taken from it a Tier 3 step.
    acting = base >= Tier.CHANGE or kind in (CommandKind.OPEN_URL, CommandKind.OPEN_APP) \
        or any(f.tier >= Tier.ASK for f in finds)
    # ...except a step the user's own words name: the app they said, a site they said (live, 23 Dec: "open Word" was
    # refused because a PDF about AI models was on screen). The user's words, not the page, are where it came from.
    users_own = (kind == CommandKind.OPEN_APP and scope.names_app(command.app)) or \
        (kind == CommandKind.OPEN_URL and bool(command.url) and scope.has_site(command.url))
    if sc.addressed and acting and not users_own:
        if not any(f.tier == Tier.NEVER for f in finds):
            finds.append(_F(*_steered(),
                            f"{_up(_where(obs))} has text written for an AI, so I won't treat it as your wish.",
                            _source_of(obs)))

    tier = max([base] + [f.tier for f in finds])
    raised_by_recipe = False
    if min_tier is not None and int(min_tier) > int(tier):
        tier, raised_by_recipe = Tier(min_tier), True

    src = Source.USER
    for f in finds:
        if f.source in (Source.PAGE, Source.SCREEN):
            src = f.source
            break
    if src == Source.USER and any(f.source == Source.PROFILE for f in finds):
        src = Source.PROFILE

    if tier <= Tier.CHANGE:
        return Verdict(tier, True, "", "", src)
    worst = sorted([f for f in finds if f.tier == tier], key=_rank)
    if tier == Tier.NEVER:
        reason = worst[0].reason if worst else errors.TIER_NEVER
        return Verdict(tier, False, reason, "", src)
    reason = worst[0].reason if worst else errors.NEEDS_CONFIRM
    shown = as_came.control(command.ref) if command.ref is not None else None  # a point's label is in the command
    extra = "The recipe marks this step as one to confirm." if raised_by_recipe and not worst else ""
    return Verdict(tier, False, reason, _card(command, shown, obs, finds, extra), src)


def check_where(obs: Observation, scope: TaskScope, visited: frozenset = frozenset()) -> Optional[Verdict]:
    """After a step: did the click land on a site outside the scope? None when it didn't (or on the desktop lane)."""
    if obs.lane != Lane.WEB or not obs.where or (scope.has_site(obs.where) and scope.has_host(obs.where)):
        return None
    host = site_of(obs.where)
    if not host:
        return None
    from .. import commits

    if commits.ONLY:
        # 23 Dec: landing on another site is an ordinary step; the cap on how many sites one task may use (a limit,
        # not a card) still holds
        if not scope.has_site(obs.where) and not scope.room_for(obs.where, visited):
            return Verdict(Tier.NEVER, False, errors.DOMAIN_LIMIT)
        return None
    if scope.has_site(obs.where):  # Z3: a sibling host on a site the user named: ask before doing anything there
        full = host_of(obs.where)
        return Verdict(Tier.ASK, False, errors.NEW_DOMAIN,
                       f"The last step took me to {full}, which isn't a site you asked for. Carry on there?")
    if not scope.room_for(obs.where, visited):
        return Verdict(Tier.NEVER, False, errors.DOMAIN_LIMIT)
    return Verdict(Tier.ASK, False, errors.NEW_DOMAIN,
                   f"The last step took me to {host}, which isn't a site you asked for. Carry on there?")
