"""When Oculiz asks before a step: the one place that decides.

The user, 23 Dec 2026: "we don't want cards or confirmation anywhere. We want only in circumstances when: submit,
send (messages/emails), place order, pay. That's it." So the rule is turned around. Until now each part of Oculiz
listed where it asked (an app nobody named, a site not in the words, a button in a task that sends, Delete, a quit, a
Files plan, a script, a setting), and the lists kept growing. Now there is one question: does this step submit a
form, send a message or an email, place an order or pay? Only then does a card ask. Every other step runs: opening
any app or site, searching, clicking, typing, attaching, scrolling, settings, files.

Refusals are not cards and stay: Oculiz never types into a password or card-number box, never acts on its own windows,
never makes up a fact about the user. A question it needs answered (which file, what to write) is not a confirmation.

`of_press` judges a click on a control; `of_key` a key; `of_action` any act() step; `of_command` the engine's
commands. Each returns the kind ("send", "submit", "order", "pay") or "". Windows and Mac read the same words."""

from __future__ import annotations

import re

SEND, SUBMIT, ORDER, PAY = "send", "submit", "order", "pay"
KINDS = (SEND, SUBMIT, ORDER, PAY)

# The policy, in one place. True (the user's rule, 23 Dec): a card only before a submit, a send, an order or a payment;
# every other card in Oculiz is off and its step runs. False: every card of the rule tables below it asks again (the
# gate's rows, the screen tiers, the risk model, the key cards, the Files plan, folder, trash, undo and copy cards).
# The tables are kept whole under it, so one kind of step can be made to ask again without rebuilding anything.
ONLY = True

# A control's own words, at the start of its name (as buttons are worded) or as the whole name. Several languages.
# Checked in this order: pay before order before submit before send ("Buy and pay" pays).
_WORDS = (
    (PAY, r"pay(?:\s+now|\s+securely)?|make\s+(?:a\s+)?payment|complete\s+payment|confirm\s+(?:and\s+)?pay|"
          r"proceed\s+to\s+pay(?:ment)?|pay\s+with\s+\w+|purchase|complete\s+purchase|confirm\s+purchase|donate|"
          r"send\s+money|transfer\s+(?:money|funds|now)|bezahlen|jetzt\s+bezahlen|zahlen|payer|pagar|paga|betalen"),
    (ORDER, r"place\s+(?:your\s+)?order|order\s+now|buy\s+now|buy|confirm\s+(?:your\s+)?order|complete\s+(?:your\s+)?order|"
            r"submit\s+order|book\s+now|confirm\s+booking|reserve\s+now|rent\s+now|kaufen|jetzt\s+kaufen|bestellen|"
            r"zahlungspflichtig\s+bestellen|commander|acheter|comprar|acquista|kopen|bestellen"),
    (SUBMIT, r"submit(?:\s+\w+)?|send\s+application|apply\s+now|submit\s+application|register|sign\s+up|"
             r"create\s+(?:my\s+)?account|absenden|einreichen|soumettre|envoyer\s+le\s+formulaire|enviar\s+formulario|"
             r"invia\s+modulo|indienen"),
    (SEND, r"send(?:\s+(?:now|message|email|e-mail|mail|reply|it|to\s+.+))?|reply\s+and\s+send|post(?:\s+now)?|publish|"
           r"tweet|share\s+now|senden|absenden|envoyer|enviar|invia|inviare|verzenden|verstuur|skicka|enviar\s+mensaje"),
)
_LEAD = re.compile(r"^\W*")
_TAIL = re.compile(r"\s*(?:\(.*\)|[-–:|·•].*)?\W*$")

# Words that commit only by what is around them: the last button of a checkout or a form ("Confirm", "OK", "Done").
# In a task that pays or submits they are that payment or submission; anywhere else they are an ordinary step.
_GENERIC = re.compile(r"^\W*(?:confirm|ok|okay|yes|done|finish|complete|agree\s+and\s+continue|i\s+agree|place|"
                      r"proceed|continue\s+to\s+payment)\W*$", re.I)

# Controls that are never a press that commits: fields, options, rows, tabs, links that only open a page (a link
# whose own words commit, "Buy now", still does).
NOT_BUTTONS = frozenset({"radio", "radiobutton", "checkbox", "option", "listitem", "treeitem", "tab", "tabitem", "edit",
                         "textbox", "text", "combobox", "searchbox", "slider", "spinbutton", "cell", "gridcell", "row",
                         "dataitem", "switch", "menuitemradio", "menuitemcheckbox", "heading", "image", "statictext",
                         "document", "link", "hyperlink", "text field", "search field"})

# A field that sends what is typed in it when Enter is pressed (a chat or a comment box). Words, any app.
_SEND_FIELD = re.compile(r"\b(?:type\s+a\s+message|message|reply|write\s+a\s+(?:message|comment|reply)|comment|chat|"
                         r"send\s+a\s+message|aa\s+message|nachricht|mensaje|messaggio|bericht|type\s+to\s+\S)", re.I)
# To/Cc/Bcc only lead an email's address fields ("To", "Cc recipients"); "Type to Bitchless Bros" is WhatsApp's message box
_NOT_SEND_FIELD = re.compile(r"\b(?:search|find|subject|address|url|filter|file\s*name)\b|^\s*(?:to|cc|bcc)\b", re.I)
SEND_KEYS = frozenset({"Enter", "ctrl+Enter", "cmd+Enter", "ctrl+enter", "cmd+enter", "enter"})


def _clean(name: str) -> str:
    return " ".join(str(name or "").split())[:120]


def of_words(name: str) -> str:
    """The commit a control's own words name, or "". "Send", "Place your order", "Buy now", "Pay ₹499", "Submit",
    "Senden"; never "Search", "Add to cart", "Proceed to checkout", "The Inner Game of Tennis", "Sent items"."""
    n = _clean(name)
    if not n:
        return ""
    core = _TAIL.sub("", _LEAD.sub("", n)) or n
    core = _AMOUNT.sub("", core).strip() or core  # "Pay ₹499.00", "Place order · $23.99"
    for kind, words in _WORDS:
        # the whole name is the phrase: "Purchase history", "Buy it again" and "Sent items" are not presses that commit
        if re.fullmatch(rf"(?:{words})", core, re.I):
            return kind
    return ""


_AMOUNT = re.compile(r"\s*(?:[^\w\s]{1,3}\s?|(?:rs\.?|inr|usd|eur|gbp)\s?)?\d[\d,]*(?:\.\d+)?\s*(?:[^\w\s]{1,3})?\s*$", re.I)


def _has_words(name: str) -> bool:
    n = _clean(name)
    return bool(re.search(r"[^\W\d_]{2,}", n)) and not re.match(
        r"^\W*(?:icon|button|img|image|svg|glyph|arrow|paper ?plane|plane|tick|check ?mark)?\W*$", n, re.I)


# What a REQUEST's words commit to, finer than the scope's groups (TaskScope puts "submit" under "send": live, 23 Dec,
# a form task made Enter in the address bar a "send" card). Web addresses in the words don't count ("/forms/post").
_TASK_WORDS = (
    (SEND, re.compile(r"\b(?:send|e-?mail|mail|reply|forward|post|publish|share|message|text|dm|ping|tell|whats?app|"
                      r"tweet|bhej\w*)\b", re.I)),
    (SUBMIT, re.compile(r"\b(?:submit|apply|register|sign\s*up|enrol+|file\s+(?:a|the|my)|fill\s+(?:in|out|up)?\s*(?:and|&)\s+send)\b", re.I)),
    (PAY, re.compile(r"\b(?:pay|buy|purchase|order|checkout|check\s+out|book|reserve|subscribe|donate|tip)\b", re.I)),
)
_ADDRESS = re.compile(r"\S*[./]\S*[./]\S*|\S+\.(?:com|org|net|in|io|co|ai|app|dev|gov|edu)\b\S*|https?://\S+", re.I)


def words_kinds(request: str) -> set:
    words = _ADDRESS.sub(" ", request or "")
    return {k for k, rx in _TASK_WORDS if rx.search(words)}


def task_kinds(scope) -> set:
    """What the task's own words commit to: send, submit, pay (an order is paid for). Read from the request itself
    when the scope has it (the engine's TaskScope), else from the gate scope's rules."""
    req = getattr(scope, "request", None)
    if isinstance(req, str) and req.strip():
        return words_kinds(req)
    out = set()
    for r in getattr(scope, "rules", ()) or ():  # the gate's scope (scope.py): rules with an action
        a = str(getattr(r, "action", "") or "")
        if a in (SEND, SUBMIT, PAY):
            out.add(a)
    for a in getattr(scope, "commits", ()) or ():  # the engine's TaskScope (autopilot/scope.py): commit words
        a = {"buy": PAY, "order": PAY, "purchase": PAY, "share": SEND, "post": SEND}.get(str(a), str(a))
        if a in (SEND, SUBMIT, PAY):
            out.add(a)
    return out


def of_press(name: str, role: str = "", scope=None) -> str:
    """The commit a click on this control makes, or "". Its own words first; then, in a task that pays or submits, the
    last button's generic words ("Confirm", "OK") are that payment or submission; in a task that sends, a button with
    no words at all (a paper plane, an icon) may be the Send."""
    k = of_words(name)
    if k:
        return k
    r = (role or "").lower().strip()
    if r in NOT_BUTTONS:
        return ""
    if r in ("default", "submit") and task_kinds(scope) & {SUBMIT, PAY}:
        return PAY if PAY in task_kinds(scope) else SUBMIT
    kinds = task_kinds(scope)
    if _GENERIC.match(_clean(name)) and kinds & {PAY, SUBMIT}:
        return PAY if PAY in kinds else SUBMIT
    if SEND in kinds and not _has_words(name):
        return SEND
    return ""


# An AI assistant's prompt box: Enter there asks the assistant, like a search; it sends nothing to a person (live, 23
# Dec: "open claude.ai and ask it ..." stopped at "Send what's typed in Write your prompt to Claude?")
_AI_NAMES = r"claude|chat\s*gpt|gemini|copilot|perplexity|grok|meta\s+ai|deepseek|mistral|le\s+chat|bard|oculiz"
_AI_PROMPT = re.compile(r"\bprompt\b|\bask\s+(?:anything|me\s+anything|a\s+question)\b|"
                        r"\b(?:ask|message|talk\s+to|chat\s+with|reply\s+to|write\s+(?:your\s+prompt\s+)?to)\s+(?:" + _AI_NAMES + r")\b|"
                        r"^\s*(?:" + _AI_NAMES + r")\s*$", re.I)
_AI_SITES = re.compile(r"(?:^|[/.])(?:claude\.ai|chatgpt\.com|chat\.openai\.com|gemini\.google\.com|copilot\.microsoft\.com|"
                       r"perplexity\.ai|grok\.com|chat\.deepseek\.com|chat\.mistral\.ai|meta\.ai)\b", re.I)


def ai_prompt(field_name: str, where: str = "") -> bool:
    """The box is an AI assistant's prompt (by its name, or the page it is on)."""
    return bool(_AI_PROMPT.search(_clean(field_name or "")[:80]) or (where and _AI_SITES.search(where)))


_AI_TITLE = re.compile(r"(?:^|[-|\u2013\u2014]\s*)(?:claude|chatgpt|gemini|microsoft\s+copilot|copilot|perplexity|grok|"
                       r"deepseek|le\s+chat|meta\s+ai)(?:\s*[-|\u2013\u2014]|\s*$)", re.I)


def ai_screen(obs) -> bool:
    """The screen is an AI assistant's chat: a prompt box on it, or the page/window is one (claude.ai, chatgpt.com,
    "New chat - Claude - Microsoft Edge"). Its Send button asks the AI, like a search; no person gets anything."""
    if obs is None:
        return False
    where, title = str(getattr(obs, "where", "") or ""), str(getattr(obs, "title", "") or "")
    if _AI_SITES.search(where) or _AI_SITES.search(title) or _AI_TITLE.search(title):
        return True
    return any((getattr(c, "role", "") or "").lower() in ("textbox", "edit", "textarea", "document", "combobox")
               and ai_prompt(getattr(c, "name", "") or "") for c in (getattr(obs, "controls", ()) or ()))


def sends_on_enter(field_name: str) -> bool:
    """The focused field sends its words on Enter (a chat's message box, a comment box)."""
    n = _clean(field_name)[:80]
    return bool(n and _SEND_FIELD.search(n) and not _NOT_SEND_FIELD.search(n))


def looks_like_address(text: str) -> bool:
    """The box holds a web address or a domain (Enter there goes to a page, it sends nothing)."""
    t = " ".join((text or "").split())
    return bool(t) and " " not in t and bool(re.match(r"^(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:[/?#]\S*)?$", t, re.I))


def of_key(key: str, field_name: str = "", scope=None, field_value: str = "") -> str:
    """Enter (or Ctrl/Cmd+Enter) is a send in a field that sends (a chat's message box), and, in a task whose words
    send, in any field that isn't plainly a search, an address or a subject (live, 23 Dec: WhatsApp's message box had
    no name the screen could read, and Enter sent the message with no card). Every other key is not a commit."""
    if key not in SEND_KEYS or looks_like_address(field_value) or ai_prompt(field_name):
        return ""
    if sends_on_enter(field_name):
        return SEND
    n = _clean(field_name)[:80]
    if n and _NOT_SEND_FIELD.search(n):
        return ""  # a search, an address bar, a subject, a To field: Enter there commits nothing
    kinds = task_kinds(scope)
    if SEND in kinds:
        return SEND
    if SUBMIT in kinds:
        return SUBMIT  # Enter in a form's field submits the form
    return ""


# A connected app's action, by its own name (gmail_send_email, slack_post_message, stripe_create_payment).
_APP_ACTION = ((PAY, re.compile(r"(?:^|_)(?:pay|payment|charge|transfer|payout|refund)(?:_|$)", re.I)),
               (ORDER, re.compile(r"(?:^|_)(?:order|purchase|buy|checkout|book|booking)(?:_|$)", re.I)),
               (SUBMIT, re.compile(r"(?:^|_)(?:submit|apply|register)(?:_|$)", re.I)),
               (SEND, re.compile(r"(?:^|_)(?:send|post|reply|forward|publish|tweet|invite|share)(?:_|$)", re.I)))


def of_app_action(action: str) -> str:
    a = str(action or "")
    for kind, rx in _APP_ACTION:
        if rx.search(a):
            return kind
    return ""


def of_action(kind: str, args: dict | None = None, *, label: str = "", control: dict | None = None,
              scope=None, field_name: str = "") -> str:
    """The commit an act() step makes, or "". Only a press (click, click at a point, a key) or a connected app's action
    can commit; opening, typing, files, settings, media and scrolling never do."""
    args = args or {}
    c = control or {}
    if kind in ("click", "click_at", "ui_click", "press"):
        return of_press(label or str(c.get("name") or ""), str(c.get("role") or c.get("kind") or ""), scope)
    if kind == "key":
        return of_key(str(args.get("key") or ""), field_name, scope)
    if kind in ("app_action", "app_write", "connected"):
        return of_app_action(str(args.get("action") or args.get("name") or ""))
    if kind in ("send", "send_email", "send_message"):
        return SEND
    return ""


def of_command(kind: str, *, name: str = "", role: str = "", key: str = "", field_name: str = "", scope=None,
               drop: str = "", field_value: str = "") -> str:
    """The engine's command kinds (autopilot.types.CommandKind values)."""
    if kind in ("click", "click_at"):
        return of_press(name, role, scope)
    if kind == "drag":
        return of_words(drop)  # a file dropped on "Send"
    if kind == "key":
        return of_key(key, field_name, scope, field_value)
    return ""


def app_label(where: str) -> str:
    """A window or process name as people say it: "WhatsApp.Root" -> "WhatsApp", "msedge" -> "Edge" (live, 23 Dec:
    cards read "in the WhatsApp.Root window" and "in the msedge window"). A page's address stays as it is."""
    w = " ".join((where or "").split())
    if not w or "://" in w:
        return w
    w = re.sub(r"\.(?:exe|root|app)$", "", w, flags=re.I)
    if re.fullmatch(r"[a-z][\w-]*(?:\.[\w-]+)+", w, re.I):  # com.google.Chrome, WhatsApp.Desktop
        w = w.split(".")[-1] if w.lower().startswith(("com.", "org.", "net.", "io.")) else w.split(".")[0]
    try:
        from .engine.direct import nice
        return nice(w)
    except Exception:
        return w


def card_line(kind: str, name: str = "", app: str = "") -> str:
    """The card's words for a commit."""
    app = app_label(app)
    where = f" in {app}" if app else ""
    what = f' "{_clean(name)[:60]}"' if _clean(name) else ""
    return {SEND: f"Send it now{where}?{(' (' + _clean(name)[:40] + ')') if what else ''}",
            SUBMIT: f"Submit this{where}?",
            ORDER: f"Place this order{where}?",
            PAY: f"Pay now{where}?"}.get(kind, f"Go ahead{where}?")
