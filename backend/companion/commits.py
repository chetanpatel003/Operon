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
commands. Each returns the kind ("send", "submit", "order", "pay", "end") or "". Windows and Mac read the same words.

Bug 10 (live, 23 Dec: "send the link for shahbaz on whatsapp" pressed WhatsApp's "leave call" with no card): ending a
live session with other people (leaving or ending a call, a meeting, a live stream; stopping a screen share) is one
more kind, END. It can't be undone and the others notice. Unlike a send it asks only when the task's own words didn't
ask for it ("hang up the call" runs; a click on "Leave call" in a task about a link asks)."""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar

from ..same_name import both, either, in_words, readings, visible

SEND, SUBMIT, ORDER, PAY, END = "send", "submit", "order", "pay", "end"
KINDS = (SEND, SUBMIT, ORDER, PAY, END)
ASKS = frozenset({SEND, SUBMIT, ORDER, PAY})  # what a request can commit to; ending a call asks only on a call's screen
# Bug 68: two more kinds of press that ask, whatever the user's words asked. They need the screen: losses.py judges them.

# END's words. What a live session is called, and the verbs that leave or end one. A bare "Leave", "End" or "Hang up"
# is an END only on a screen that is a live session (live_session); "Leave page" or "Exit" on a form never is.
_SESSION = (r"(?:(?:video|voice|audio|group|conference)\s+)?(?:call|meeting|huddle|webinar|conference|"
            r"live(?:\s*(?:stream|video|broadcast))?|stream|broadcast)")
_END_VERB = r"(?:end|leave|exit|quit|hang\s*up|disconnect(?:\s+from)?)"
_END_BARE = re.compile(rf"{_END_VERB}(?:\s+for\s+(?:all|everyone))?(?:\s+now)?", re.I)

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
    (END, rf"{_END_VERB}\s+(?:the\s+|this\s+|my\s+)?{_SESSION}(?:\s+for\s+(?:all|everyone))?|hang\s*up|"
          rf"end\s+for\s+(?:all|everyone)|stop\s+(?:sharing|presenting|streaming|broadcasting|screen\s*shar(?:e|ing))|"
          rf"end\s+screen\s*share"),
)
# The same commits in the languages Check's label signals read (autopilot/tiers._COMMIT_NAME_EXTRA, whose words these
# are, less the deletes): the 23 Dec rule read European words only, so "भुगतान करें", "送信" and "Купить" ran with no
# card. Hindi and Hinglish put the verb last ("संदेश भेजें", "abhi kharidein"), so there the name must END in a request
# form of it: "भुगतान इतिहास" (payment history) and "Bheje gaye" (sent) commit nothing. The others are the whole name.
# A Devanagari vowel sign isn't a \w, so \W* after a stem reads its endings (भेजें, भेजो).
_HI_KAR = r"\s*कर\W*(?:ए\W*|द\W*)?"
_HI_ASK = r"\W*(?:ए\W*|द\W*)?"
_ROMAN_ASK = r"(?:o|ein|en|iye|\s+(?:do|dein|den))"
_ROMAN_KAR = rf"\s*kar{_ROMAN_ASK}"
_BEFORE = r"(?:\S+\s+){0,3}"
_MORE_WORDS = tuple((kind, re.compile(rf"\W*(?:{_BEFORE}(?:{verb_last})|{whole})\W*", re.I)) for kind, verb_last, whole in (
    (PAY, rf"भुगतान{_HI_KAR}|(?:bhugtaa?n|payment){_ROMAN_KAR}", r"支払(?:う|い|います)?|支付|결제(?:하기)?|оплатить|دفع"),
    (ORDER, rf"खरीद{_HI_ASK}|(?:ऑर्डर|बुक){_HI_KAR}|(?:kharid|khareed){_ROMAN_ASK}|order{_ROMAN_KAR}",
     r"(?:購入|予約)(?:する)?|购买|预订|купить|شراء"),
    (SUBMIT, rf"जमा{_HI_KAR}|(?:submit|jama){_ROMAN_KAR}", r"提交"),
    (SEND, rf"भेज{_HI_ASK}|bhej{_ROMAN_ASK}", r"送信(?:する)?|发送|보내기|отправить|إرسال"),
))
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

# A box that sends what is typed in it when Enter is pressed (a chat, a comment, a post): the words such a box is
# called by, in one list for the engine, the gate and the drivers (they had two, and three answers: bugs 72 and 98).
_SEND_WORD = (r"(?:(?:message|reply|comment|chat|nachricht|mensaje|messaggio|bericht)\w*|replies|prompt|compose|post|"
              r"tweet|send|caption|dm)")
_ANY_SEND_WORD = re.compile(rf"\b{_SEND_WORD}\b|\bwrite\s+a\b", re.I)
# Which box it is follows from where the word stands. It is the box's own thing as the last word ("Add a comment"),
# before "to" someone, or before a # or @ ("Message #general"). Before any other word it may only describe that word
# ("Post code", "Comment ID", "Message type"), or not ("Message Sam"): the name doesn't say.
_SENDS_IT = re.compile(rf"\b{_SEND_WORD}(?:\s*$|\s+to\s+\S|\s+[#@]\s*\w)|"
                       r"\b(?:type\s+a\s+message|write\s+a\s+(?:message|comment|reply)|send\s+a\s+message)\b|"
                       r"\b(?:type|write|talk)\s+to\s+\S|\b(?:write|say)\s+something\b|"
                       r"\bask\s+(?:anything|me|a\s+question|claude|chatgpt|gemini|copilot)\b", re.I)
_BODY = re.compile(r"\bbody\s*$", re.I)  # an email's own text ("Message Body"), not "Body type"
_ASIDE = re.compile(r"\([^)]*\)|\[[^\]]*\]")  # "Comment (optional)"
_PARTS = re.compile(r"[,;:|.!?\u2026]+(?:\s+|$)|\s+[-\u2013\u2014]\s+")  # "Message body, press Alt+F10 to exit"
# What Enter does in a box, by its name.
SENDS, UNSURE, NEW_LINE = "sends", "unsure", "new_line"
# The box the engine just found Enter reaches nobody from (its quick check, quick.COMMITS), for the one key press it was
# asked about: the gate and the driver below judge the same press, and have no model to ask. Not a yes from the user:
# it settles only a box whose name is UNSURE, and only that box.
CHECKED: ContextVar[str] = ContextVar("box_checked", default="")
# To/Cc/Bcc only lead an email's address fields ("To", "Cc recipients"); "Type to Bitchless Bros" is WhatsApp's message box
_NOT_SEND_FIELD = re.compile(r"\b(?:search|find|subject|address|url|filter|go\s+to|file\s*name)\b|^\s*(?:to|cc|bcc)\b", re.I)
# The ones of these that search or go somewhere, in a form too.
_GOES = re.compile(r"\b(?:search|find|url|filter|go\s+to|file\s*name|address\s+bar)\b", re.I)
SEND_KEYS = frozenset({"Enter", "ctrl+Enter", "cmd+Enter", "ctrl+enter", "cmd+enter", "enter"})


# Enter or Space on a focused button presses it, and Enter on a focused link opens it: the same press as a click, so
# the same rule. The 23 Dec rule read a key only for the box it types in, and Enter or Space on a focused "Pay now" ran
# with no card. Space in a field is a space; a role nobody read ("") counts only when its own words commit.
_KEY_PRESSED = frozenset({"button", "submit", "default", "destructive", "splitbutton", "togglebutton", "menuitem"})
_LINKS = frozenset({"link", "hyperlink"})


def of_key_press(key: str, name: str = "", role: str = "", scope=None, *, live: bool = False, words=()) -> str:
    """The commit Enter or Space makes by pressing the control that has the focus, or ""."""
    if key not in ("Enter", "Space"):
        return ""
    r = (role or "").lower().strip()
    if r in _KEY_PRESSED or r in _LINKS and key == "Enter" or not r and of_words(name):
        return of_press(name, r, scope, live=live, words=words)
    return ""


def backs_out(key: str, name: str = "", role: str = "") -> bool:
    """Bug 67: Enter on a focused button that is known to back out (risky.backs_out: Cancel, Close, Back) presses that
    button and sends nothing. Every other button keeps asking in a task that sends: its name may be a Send in a language
    no list here has. Ctrl+Enter and Cmd+Enter send wherever the keyboard is in many apps, so they aren't this."""
    from .engine import risky

    return key == "Enter" and (role or "").lower().strip() in _KEY_PRESSED | _LINKS and risky.backs_out(name)


def _shown(name: str) -> str:
    return " ".join(str(name or "").split())[:120]


def _clean(name: str) -> str:
    """A name as every rule here reads it: without the marks nobody sees ("\\u200eleave call", bug 50)."""
    return _shown(visible(name))


def _core(name: str) -> str:
    n = _clean(name)
    if not n:
        return ""
    core = _TAIL.sub("", _LEAD.sub("", n)) or n
    return _AMOUNT.sub("", core).strip() or core  # "Pay ₹499.00", "Place order · $23.99"


def of_words(name: str) -> str:
    """The commit a control's own words name, or "". "Send", "Place your order", "Buy now", "Pay ₹499", "Submit",
    "Senden", "Leave call"; never "Search", "Add to cart", "Proceed to checkout", "The Inner Game of Tennis", "Sent
    items", "Leave page"."""
    return either(_words_kind, name)


def _words_kind(name: str) -> str:
    core = _core(name)
    if not core:
        return ""
    for kind, words in _WORDS:
        # the whole name is the phrase: "Purchase history", "Buy it again" and "Sent items" are not presses that commit
        if re.fullmatch(rf"(?:{words})", core, re.I):
            return kind
    whole = _AMOUNT.sub("", _clean(name))  # not the core: its trim drops a Devanagari word's last vowel sign
    return next((kind for kind, rx in _MORE_WORDS if rx.fullmatch(whole)), "")


_AMOUNT = re.compile(r"\s*(?:[^\w\s]{1,3}\s?|(?:rs\.?|inr|usd|eur|gbp)\s?)?\d[\d,]*(?:\.\d+)?\s*(?:[^\w\s]{1,3})?\s*$", re.I)


def _has_words(name: str) -> bool:
    return in_words(_shown(name))


# What a REQUEST's words commit to, finer than the scope's groups (TaskScope puts "submit" under "send": live, 23 Dec,
# a form task made Enter in the address bar a "send" card). Web addresses in the words don't count ("/forms/post").
_TASK_WORDS = (
    (SEND, re.compile(r"\b(?:send|e-?mail|mail|reply|forward|post|publish|share|message|text|dm|ping|tell|whats?app|"
                      r"tweet|bhej\w*)\b", re.I)),
    (SUBMIT, re.compile(r"\b(?:submit|apply|register|sign\s*up|enrol+|file\s+(?:a|the|my)|fill\s+(?:in|out|up)?\s*(?:and|&)\s+send)\b", re.I)),
    (PAY, re.compile(r"\b(?:pay|buy|purchase|order|checkout|check\s+out|book|reserve|subscribe|donate|tip)\b", re.I)),
    # ending a live session: "hang up", "end the call", "leave my 3 pm meeting", "stop sharing my screen"
    (END, re.compile(rf"\bhang\s*up\b|\b{_END_VERB}\b(?:\s+(?!(?:and|then|or|to|a)\b)[^\s,;]+){{0,3}}?\s+{_SESSION}\b|"
                     r"\bstop\s+(?:sharing|presenting|streaming|broadcasting)\b", re.I)),
)
_ADDRESS = re.compile(r"\S*[./]\S*[./]\S*|\S+\.(?:com|org|net|in|io|co|ai|app|dev|gov|edu)\b\S*|https?://\S+", re.I)


_BOOKING = r"(?:order|booking|reservation|appointment|ticket|trip|ride|flight)s?"
_CANCEL_ASKED = re.compile(rf"\bcancel\w*\s+(?:(?!(?:and|then|or)\b)[^\s,;]+\s+){{0,3}}?{_BOOKING}\b|"
                           rf"\b{_BOOKING}\s+(?:ko\s+)?cancel\s+kar\w*", re.I)
_DELETE_ASKED = re.compile(r"\b(?:delete|erase|discard|wipe|mita(?:o|do|ein|yen))\b|डिलीट|मिटा", re.I)


def words_kinds(request: str) -> set:
    from .losses import CANCEL, DELETE

    words = _ADDRESS.sub(" ", request or "")
    left = _CANCEL_ASKED.sub(" ", words)  # "cancel my order" orders nothing
    out = {k for k, rx in _TASK_WORDS if rx.search(left)}
    return out | ({CANCEL} if left != words else set()) | ({DELETE} if _DELETE_ASKED.search(left) else set())


def task_kinds(scope, words=()) -> set:
    """What the task's own words commit to: send, submit, pay (an order is paid for), end (a call). Read from the
    request itself when the scope has it (the engine's TaskScope), else from the gate scope's rules; `words`: the
    user's own words in the task (the gate has them beside its scope)."""
    extra = words_kinds(" ".join(str(w or "") for w in ((words,) if isinstance(words, str) else words or ())))
    req = getattr(scope, "request", None)
    if isinstance(req, str) and req.strip():
        return words_kinds(req) | extra | set(getattr(scope, "kinds", ()) or ())
    out = set(extra)
    for r in getattr(scope, "rules", ()) or ():  # the gate's scope (scope.py): rules with an action
        a = str(getattr(r, "action", "") or "")
        if a in (SEND, SUBMIT, PAY):
            out.add(a)
    for a in getattr(scope, "commits", ()) or ():  # the engine's TaskScope (autopilot/scope.py): commit words
        a = {"buy": PAY, "order": PAY, "purchase": PAY, "share": SEND, "post": SEND}.get(str(a), str(a))
        if a in (SEND, SUBMIT, PAY):
            out.add(a)
    return out


def live_session(obs=None, *, names=(), titles=()) -> bool:
    """The screen is a live session with other people (session_of)."""
    return bool(session_of(obs, names=names, titles=titles))


def session_of(obs=None, *, names=(), titles=()) -> str:
    """What the live session with other people on this screen is called ("meeting", "call", "huddle"), "" when it is
    none: its window or page title is one ("Zoom Meeting", "Call with Sam", "Meeting in General | Microsoft Teams"), or
    one of its controls ends one ("Leave call", "End meeting"; "call" when that names none: "Stop sharing").
    `names` and `titles`: control names and window titles when there is no observation (the gate)."""
    t = [str(getattr(obs, "title", "") or ""), str(getattr(obs, "where", "") or "")] if obs is not None else []
    n = [str(getattr(c, "name", "") or "") for c in (getattr(obs, "controls", ()) or ())] if obs is not None else []
    n += [str(x or "") for x in (names or ())]
    t += [str(x or "") for x in (titles or ())]
    for x in (x for y in t for x in readings(y) if x and "://" not in x and len(x) <= 120):
        m = _TITLE_LIKE.search(x)
        if m:
            return _noun(m.group(0)) or "call"
    ends = [x for x in n if of_words(x) == END]
    return next((s for s in map(_noun, ends) if s), "call") if ends else ""


def _noun(words: str) -> str:
    """The session's noun in these words ("End meeting for all" -> "meeting"), or ""."""
    m = re.search(r"\b(call|meeting|huddle|webinar|conference(?!\s+call)|live\s*(?:stream|video|broadcast)|stream|"
                  r"broadcast|live)\b", _clean(words), re.I)
    return " ".join(m.group(1).lower().split()) if m else ""


# A title that is a session's own: the session's noun leads it, ends it, or is followed by "with", "in", "-" or "|"
# ("Zoom Meeting", "Call with Sam", "Meeting in General | Teams"). "Live" alone is too common in titles to count.
_TITLE_NOUN = r"(?:(?:video|voice|audio|group)\s+)?(?:call|meeting|huddle|webinar|live\s*stream|broadcast)"
_TITLE_LIKE = re.compile(rf"^\W*{_TITLE_NOUN}\b|\b{_TITLE_NOUN}\s+(?:with|in)\b|\b{_TITLE_NOUN}\s*[-|\u2013\u2014:]|"
                         rf"\b{_TITLE_NOUN}\W*$", re.I)


def _ended(scope, words=()) -> str:
    """END, unless the task's own words asked to end, leave or hang up the session."""
    return "" if END in task_kinds(scope, words) else END


def of_press(name: str, role: str = "", scope=None, *, live: bool = False, words=()) -> str:
    """The commit a click on this control makes, or "". Its own words first; then, in a task that pays or submits, the
    last button's generic words ("Confirm", "OK") are that payment or submission; in a task that sends, a button with
    no words at all (a paper plane, an icon) may be the Send. `live`: the screen is a call or a meeting, where a bare
    "Leave", "End" or "Hang up" ends it. Ending a session the task's words asked to end is not asked about."""
    return either(lambda n: _press(n, role, scope, live, words), name)


def _press(name: str, role: str, scope, live: bool, words) -> str:
    k = of_words(name)
    if k == END:
        return _ended(scope, words)
    if k:
        return k
    r = (role or "").lower().strip()
    if r in NOT_BUTTONS:
        return ""
    if live and _END_BARE.fullmatch(_core(name) or ""):
        return _ended(scope, words)
    if r in ("default", "submit") and task_kinds(scope) & {SUBMIT, PAY}:
        return PAY if PAY in task_kinds(scope) else SUBMIT
    kinds = task_kinds(scope)
    if _GENERIC.match(_clean(name)) and kinds & {PAY, SUBMIT}:
        return PAY if PAY in kinds else SUBMIT
    if SEND in kinds and not _has_words(name):
        return SEND
    return ""


def unplaced(name: str, role: str = "", scope=None, *, live: bool = False) -> bool:
    """Bug 122: in a task that sends, submits, orders or pays, a button whose words no rule here can place: it may be
    the send in a language no list has ("Küldés"). Not one: a name a rule knows as a commit or as none (Cancel, Attach,
    Search, a number pad's key), one that starts with an English word the rules read and don't count as a commit (Share,
    Continue, Add to Cart: the user, 23 Dec), the chat of the person the task names, a link, a row, a box or a tab."""
    from .losses import LOSSES, moves_on

    kinds = task_kinds(scope)
    if (role or "").lower().strip() in NOT_BUTTONS or not kinds & (ASKS | LOSSES):
        return False
    if not kinds & ASKS and both(moves_on, name):
        return False  # "Next", "Search", "Save": in a task that only deletes or cancels
    if kinds & LOSSES and either(lambda n: bool(_GENERIC.match(_clean(n))), name):
        return True  # bug 68: the "Confirm" of a dialog no rule could read, in a task that deletes or cancels
    return bool(either(lambda n: _unplaced(n, role, scope, live), name))


def _unplaced(name: str, role: str, scope, live: bool) -> bool:
    from .engine import asked_send, risky
    from .engine.safety import _DEPENDS, _PAD
    from .gate import attach_only, commit_label

    n = _clean(name)
    if of_words(n) or _press(n, role, scope, live, ()):
        return False
    if not _has_words(n):  # an icon, in a task that orders, submits or pays (in one that sends it asks: _press)
        return n.lower() not in _PAD
    if risky.backs_out(n) or n.lower() in _PAD or attach_only(n):
        return False
    start = _LEAD.sub("", n)
    if n.isascii() and any(m and not start[m.end():m.end() + 1].isalnum()
                           for m in (_DEPENDS.match(start), risky._RISKY.match(start))):
        # the whole first word, as English words a button: "Kirim link" (send link) has one further on, and "Confirmar"
        # and "Poster" only begin like one (_RISKY holds stems)
        return False
    return commit_label(n) or not (asked_send._SEARCH.match(n) or _their_chat(n, getattr(scope, "request", "") or ""))


def _their_chat(name: str, request: str) -> bool:
    """The name is the person's the task sends to and nothing else: "Tarun", "Tarun Sharma" for "send hi to Tarun". Not
    "Wyślij do Tarun" or "Tarun'a gönder", which say send in words no rule knows."""
    from .gate import _TO_NAME

    first, *rest = name.split()
    who = {m.group(1).split()[0].lower() for m in _TO_NAME.finditer(request)}
    named = all(w[0].isupper() and (len(w) == 1 or not w.isupper()) for w in rest)
    return len(first) >= 3 and first.lower() in who and named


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
    return bool(both(lambda n: _AI_PROMPT.search(_clean(n)[:80]), field_name) or (where and _AI_SITES.search(where)))


_AI_TITLE = re.compile(r"(?:^|[-|\u2013\u2014]\s*)(?:claude|chatgpt|gemini|microsoft\s+copilot|copilot|perplexity|grok|"
                       r"deepseek|le\s+chat|meta\s+ai)(?:\s*[-|\u2013\u2014]|\s*$)", re.I)


_TEXT_BOXES = frozenset({"textbox", "edit", "textarea", "textfield", "text field", "document", "combobox"})


def ai_screen(obs) -> bool:
    """The screen is an AI assistant's chat, so its Send button asks the AI, like a search, and no person gets anything.
    Its page's address says so (claude.ai, chatgpt.com). Else the boxes do (bug 95): one that goes to people means no,
    whatever else is there (an AI's panel beside an email, WhatsApp's "Ask Meta AI or Search" above a chat); a search
    never counts either way. Then the window's title ("New chat - Claude - Microsoft Edge"), or a prompt box when no
    box on the screen is without a name (that one may be the chat's)."""
    if obs is None:
        return False
    if _AI_SITES.search(str(getattr(obs, "where", "") or "")):
        return True
    names = [str(getattr(c, "name", "") or "").strip() for c in (getattr(obs, "controls", ()) or ())
             if (getattr(c, "role", "") or "").lower() in _TEXT_BOXES]
    names = [n for n in names if not _GOES.search(n)]
    prompts = [n for n in names if ai_prompt(n)]
    if any(enter_in(n) for n in names if n not in prompts):  # an email's text goes to people too
        return False
    title = str(getattr(obs, "title", "") or "")
    if _AI_SITES.search(title) or _AI_TITLE.search(title):
        return True
    return bool(prompts) and all(names)


def enter_in(field_name: str) -> str:
    """What Enter does with the words in a box, by its name: SENDS (a chat's or a comment's box), NEW_LINE (an email's
    own text; Ctrl+Enter sends it), UNSURE (a sending word that may only describe another: "Post code", "Message Sam")
    or "" (nothing in the name sends: a search, an address, a form's own field). The strictest of its readings."""
    got = {_enter_in(n) for n in readings(field_name)}
    return next((g for g in (SENDS, UNSURE) if g in got), NEW_LINE if got == {NEW_LINE} else "")


def _enter_in(name: str) -> str:
    n = _clean(name)[:80]
    parts = [p.strip() for p in _PARTS.split(_ASIDE.sub(" ", n)) if p.strip()] or [n]
    if _BODY.search(parts[0]):
        return NEW_LINE
    if not n or _NOT_SEND_FIELD.search(n):
        return ""
    if any(_SENDS_IT.search(p) for p in parts):
        return SENDS
    return UNSURE if _ANY_SEND_WORD.search(n) else ""


def sends_on_enter(field_name: str) -> bool:
    """The focused field sends its words on Enter, or may (a chat's message box, a comment box)."""
    return enter_in(field_name) in (SENDS, UNSURE)


def writes_email(obs) -> bool:
    """An email is being written on this screen: its body is a box here. Ctrl+Enter and Cmd+Enter send it from any of
    its boxes, the subject and To included."""
    return any(enter_in(str(getattr(c, "name", "") or "")) == NEW_LINE for c in (getattr(obs, "controls", ()) or ())
               if (getattr(c, "role", "") or "").lower() in _TEXT_BOXES)


def ordinary_box(name: str, where: str = "") -> bool:
    """A form's own box ("City", a coupon, one with no name): nothing in its name says what Enter does there. Not one
    that sends or may (enter_in), an email's text, one that searches or goes somewhere, or an AI's prompt."""
    from .engine.asked_send import _SEARCH

    n = _clean(name)
    return not (enter_in(name) or _GOES.search(n) or _SEARCH.match(n) or ai_prompt(name, where))


def order_buttons(obs) -> list:
    """The buttons on this screen whose own words order or pay ("Place order", "भुगतान करें", "Jetzt kaufen")."""
    return [str(c.name) for c in (getattr(obs, "controls", ()) or ())
            if (getattr(c, "role", "") or "").lower() in _KEY_PRESSED and of_words(str(c.name or "")) in (ORDER, PAY)]


def looks_like_address(text: str) -> bool:
    """The box holds a web address or a domain (Enter there goes to a page, it sends nothing)."""
    t = " ".join((text or "").split())
    return bool(t) and " " not in t and bool(re.match(r"^(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:[/?#]\S*)?$", t, re.I))


# Shortcuts that close the window or quit the app (autopilot.types.KEY_COMBOS; Windows maps cmd to ctrl, cmd+q to
# alt+F4): in a call's or a meeting's window they end it.
CLOSE_KEYS = frozenset({"cmd+w", "cmd+q", "ctrl+w", "ctrl+q", "alt+F4", "alt+f4"})


def of_key(key: str, field_name: str = "", scope=None, field_value: str = "", *, live: bool = False,
           words=(), address: bool = False, email: bool = False, checked: bool = False) -> str:
    """Enter (or Ctrl/Cmd+Enter) is a send in a field that sends (a chat's message box), and, in a task whose words
    send, in any field that isn't plainly a search, an address or a subject (live, 23 Dec: WhatsApp's message box had
    no name the screen could read, and Enter sent the message with no card). Closing the window or quitting the app
    in a call or a meeting (`live`) ends it. Every other key is not a commit. `address`: the field holds a web address,
    for a caller that isn't given what it holds (`field_value`). `email`: an email is being written there (writes_email).
    `checked`: the quick check said that plain Enter in this box reaches nobody; it settles an UNSURE name only."""
    address = address or looks_like_address(field_value)
    return either(lambda n: _key(key, n, scope, address, live, words, email, checked), field_name)


def _key(key: str, field_name: str, scope, address: bool, live: bool, words, email: bool = False,
         checked: bool = False) -> str:
    if live and key in CLOSE_KEYS:
        return _ended(scope, words)
    if key not in SEND_KEYS or ai_prompt(field_name):
        return ""
    n, box, plain = _clean(field_name)[:80], _enter_in(field_name), key.lower() == "enter"
    if box == NEW_LINE:
        return "" if plain else SEND
    if box == SENDS or box == UNSURE and not (checked and plain) or email and not plain and not _GOES.search(n):
        return SEND
    kinds = task_kinds(scope, words)
    if n and _NOT_SEND_FIELD.search(n):
        # a search, an address bar, a subject, a To field: Enter there sends nothing. "Email address" and "Subject" are
        # also a form's own fields, and Enter there submits the form in a task that submits
        return SUBMIT if SUBMIT in kinds and SEND not in kinds and not _GOES.search(n) else ""
    if SEND in kinds:
        return SEND  # whatever it holds: a link alone in it is the message (bug 17), not an address bar's
    if not n and address:
        return ""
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


def of_focused_key(key: str, focus: dict | None, scope=None, *, live: bool = False, words=()) -> str:
    """The commit a key makes at the gate, or "". `focus`: autopilot/gated.key_focus. When where the keyboard is can't be
    told, the checks above the gate have already judged that (they may know the box from the typing): not guessed here."""
    from .engine.asked_send import _SEARCH

    f = focus or {}
    live = live or bool(f.get("live"))
    if key in CLOSE_KEYS:
        return of_key(key, scope=scope, live=live, words=words)
    if not f.get("known"):
        return ""
    name, role = str(f.get("name") or ""), str(f.get("role") or "")
    got = of_key_press(key, name, role, scope, live=live, words=words)
    if not got and role not in _SEARCH_ROLES and not _SEARCH.match(name) and not backs_out(key, name, role):
        box = not role or role in _TEXT_BOXES
        got = of_key(key, name if box else "", scope, live=live, words=words, address=bool(f.get("address")),
                     email=bool(f.get("email")), checked=cleared(name))
    return "" if got == SEND and f.get("ai") else got  # asking an AI assistant is a search


@contextmanager
def clearing(name: str):
    """While one key is pressed: `name` is the box CHECKED tells the gate and the driver about ("" for none)."""
    was = CHECKED.set(name)
    try:
        yield
    finally:
        CHECKED.reset(was)


def cleared(name: str) -> bool:
    """The quick check cleared plain Enter in this box, for the key press under way."""
    return bool(_shown(name)) and CHECKED.get() == _shown(name)


_SEARCH_ROLES = frozenset({"searchbox", "search field", "searchfield"})
# The keys whose meaning depends on what has the keyboard.
FOCUS_KEYS = SEND_KEYS | {"Space"}


def of_drop(name: str, scope=None, words=()) -> str:
    """The commit letting go of a drag on this control makes, or "" (a file dropped on "Send")."""
    k = of_words(name)
    return _ended(scope, words) if k == END else k


def of_action(kind: str, args: dict | None = None, *, label: str = "", control: dict | None = None,
              scope=None, field_name: str = "", live: bool = False, words=(), drop: str = "") -> str:
    """The commit an act() step makes, or "". Only a press (click, click at a point, a key), letting go of a drag on a
    control that commits (`drop`: its name) or a connected app's action can commit; opening, typing, files, settings, media and scrolling never do."""
    args = args or {}
    c = control or {}
    if kind in ("click", "click_at", "ui_click", "press"):
        return of_press(label or str(c.get("name") or ""), str(c.get("role") or c.get("kind") or ""), scope,
                        live=live, words=words)
    if kind == "drag":
        return of_drop(drop, scope, words)
    if kind == "key":
        return of_focused_key(str(args.get("key") or ""), c.get("focus"), scope, live=live, words=words)
    if kind in ("app_action", "app_write", "connected"):
        return of_app_action(str(args.get("action") or args.get("name") or ""))
    if kind in ("send", "send_email", "send_message"):
        return SEND
    return ""


def of_command(kind: str, *, name: str = "", role: str = "", key: str = "", field_name: str = "", scope=None,
               drop: str = "", field_value: str = "", live: bool = False, focused: tuple = (), alone: bool = False,
               email: bool = False, checked: bool = False) -> str:
    """The engine's command kinds (autopilot.types.CommandKind values). `live`: the screen is a call or a meeting.
    `focused`: (name, role) of the control that has the focus, for a key that presses it. `alone`: nothing else shows
    as focused, on a look no step has been taken since; without it a key is judged by the box it may be in, too."""
    if kind in ("click", "click_at"):
        return of_press(name, role, scope, live=live)
    if kind == "drag":
        return of_drop(drop, scope)
    if kind == "key":
        got = of_key_press(key, *focused, scope=scope, live=live) if focused else ""
        if got or (alone and focused and backs_out(key, *focused)):
            return got
        return of_key(key, field_name, scope, field_value, live=live, email=email, checked=checked)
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


def card_line(kind: str, name: str = "", app: str = "", session: str = "") -> str:
    """The card's words for a commit. `session`: what the screen's live session is called (session_of), for a button
    that doesn't say it (bug 41: a bare "Leave" in a meeting said "End the call")."""
    app = app_label(app)
    where = f" in {app}" if app else ""
    if kind == END:
        n = _clean(name)
        if re.search(r"\b(?:shar(?:e|ing)|present(?:ing)?)\b", n, re.I):
            return f"Stop sharing your screen{where}?"
        noun = _noun(n) or session or "call"
        verb = "Leave" if noun != "call" and re.match(r"^\W*(?:leave|exit|quit)", n, re.I) else "End"
        return f"{verb} the {noun}{where}?"  # "End the call in WhatsApp?", "Leave the meeting in Zoom?"
    return {SEND: f"Send it now{where}?{(' (' + _shown(name)[:40] + ')') if _clean(name) else ''}",
            SUBMIT: f"Submit this{where}?",
            ORDER: f"Place this order{where}?",
            PAY: f"Pay now{where}?"}.get(kind, f"Go ahead{where}?")
