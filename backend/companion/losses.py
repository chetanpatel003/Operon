"""Bug 68 (Chetan, 26 Dec 2026): a card before a press that deletes or discards something that can't be got back (an
account, a chat, a draft), cancels an order or a booking, or sends a website's form with the user's details in it. It
asks even when the user asked for that very thing: one misheard word is enough to lose it.

commits.py judges a press by the button's own words. These need the screen too: a "Yes" deletes when the dialog says
"Delete this chat?", and "Delete" loses nothing where the screen says it goes to a bin. So this is the same question,
asked of a button on a screen:

    weigh(...)      -> (kind, sure). DELETE or CANCEL, and whether the rules are certain. Not sure: the quick check says
                       (engine/unplaced.py), and no answer asks. ("", False): neither.
    sends_form(...) -> the button may send a filled-in form, whatever it is called. Always the quick check's to say.
    same_thing(...) -> does the user's yes to the button cover the dialog it opened? None: can't tell.

No card: a removal from a cart, a list or a filter, an unlike, an unfollow (Chetan), a delete in an app that edits (its
own undo), a button that says it moves to a bin, a tab or an app closed, a "Cancel" that only closes a dialog.

Text on the screen can add a card, never take one away: a message someone wrote may speak of a bin or an undo too. Where
the screen does, the quick check decides; no answer asks."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Optional

from ..same_name import either, visible

DELETE, CANCEL = "delete", "cancel"
LOSSES = frozenset({DELETE, CANCEL})

# -- a button's own words -------------------------------------------------------------------------------------------------
# The verb leads the name, as buttons are worded; in Hindi and Hinglish it comes last ("chat delete karo", "चैट मिटाएं").
_DELETE = (r"delete|discard|erase|wipe|destroy|permanently\s+(?:delete|remove|erase)|"
           r"empty\s+(?:the\s+)?(?:trash|bin|recycle\s+bin)|(?:close|deactivate|terminate)\s+(?:my\s+|your\s+|this\s+)?account|"
           r"don['\u2019]?t\s+save|(?:close|leave|exit|quit)\s+without\s+saving")
_DELETE_LAST = r"(?:delete|discard|डिलीट|डिस्कार्ड)\s*(?:kar|कर)\S*(?:\s+\S+)?|mita(?:o|ein|yen|iye|\s+do)|मिटा\S*(?:\s+दें|\s+दो)?"
_DELETE_WHOLE = r"削除(?:する)?|删除|삭제(?:하기)?|удалить|حذف|löschen|supprimer|eliminar|elimina|verwijderen|verwerfen"
_BOOKED = (r"(?:order|booking|reservation|appointment|ticket|trip|ride|flight|stay|delivery|"
           r"ऑर्डर|आर्डर|बुकिंग|टिकट)s?")
_DOES = r"(?:^|(?<=\s))(?:{0})(?=$|[\s:,.\u2026!?(])"
_DELETES = re.compile(rf"^\W*(?:yes,?\s+)?(?:{_DELETE})(?:$|[\s:,.\u2026!?(].*)", re.I)
_DELETES_LAST = re.compile(rf"(?:^|.*\s)(?:{_DELETE_LAST})\W*$|^\W*(?:{_DELETE_WHOLE})(?:\s.*)?$", re.I)
_CANCELS = re.compile(rf"^\W*(?:yes,?\s+)?cancel\s+(?:\S+\s+){{0,4}}?{_BOOKED}\b.*$", re.I)
_CANCELS_LAST = re.compile(rf"(?:^|.*\s){_BOOKED}\s+(?:\S+\s+)?(?:cancel|कैंसल|रद्द)\s*(?:kar|कर)\S*(?:\s+\S+)?\W*$", re.I)
# May delete, or only take a thing off a list: the words don't say.
_MAYBE_DELETES = re.compile(r"^\W*(?:remove|clear)\b|(?:^|.*\s)hata(?:o|ein|yen|iye|\s+do)\W*$|(?:^|.*\s)हटा\S*(?:\s+\S+)?\W*$",
                            re.I)
_MAYBE_CANCELS = re.compile(r"^\W*cancel\s+\S", re.I)
# Off a cart, a list or a filter, or out of a box: it is still there to be put back.
_BARE_REMOVE = re.compile(r"^\W*remove\W*$", re.I)
_OFF_A_LIST = re.compile(r"\b(?:cart|basket|bag|wish\s*list|list|queue|playlist|favou?rites|filters?|tags?|search|text|"
                         r"input|field|selection|format(?:ting)?|items?|quantity|quer(?:y|ies)|searches)[\W\d]*$", re.I)
_A_CART = re.compile(r"\b(?:cart|basket|shopping\s+bag|wish\s*list)\b", re.I)
_SENTENCE = re.compile(r"\b(?:after|when|if|how|why)\b", re.I)  # "Delete after 30 days": a setting's words, not a press

# -- what the screen says -------------------------------------------------------------------------------------------------
_LOSS_WORD = re.compile(rf"\b(?:{_DELETE}|deleted|deleting|erased|discarded|lose|lost)\b|{_DELETE_WHOLE}|मिटा|डिलीट|\bmita", re.I)
_CANCEL_WORD = re.compile(rf"\bcancel\w*\b.{{0,80}}\b{_BOOKED}\b|\b{_BOOKED}\b.{{0,40}}\b(?:cancel\w*)|"
                          rf"{_BOOKED}.{{0,40}}(?:रद्द|कैंसल)", re.I)
_FOR_GOOD = re.compile(r"\b(?:can\s*not|can['\u2019]?t|cannot|won['\u2019]?t)\s+be\s+(?:undone|recovered|restored|reversed)|"
                       r"\bpermanent(?:ly)?\b|\bforever\b|\bfor\s+good\b|\bimmediately\b", re.I)
_ASKING = re.compile(r"\?\s*$|\?\s", re.I)
_NOT_ASKING_YOU = re.compile(r"^\W*(?:how|why|what|when|where|who|which|can\s+i|could\s+i|did|need|want\s+to\s+know)\b", re.I)
_BIN = r"(?:bin|trash|recently\s+deleted|recycle\s+bin)"
_TO_A_BIN = re.compile(rf"\b(?:mov(?:e[sd]?|ing)|sen[dt]|go(?:es)?|put)\s+(?:[^\s.!?]+\s+){{0,5}}?(?:to|in|into)\s+(?:the\s+|your\s+)?{_BIN}\b|"
                       r"\b(?:can|could)\s+(?:be\s+)?(?:undo(?:ne)?|restored?|recover(?:ed)?)\b", re.I)
_LONGEST = 220  # a dialog's sentence, not a page of text

# -- the answer to a dialog -----------------------------------------------------------------------------------------------
_YES = re.compile(r"^\W*(?:yes\b.*|ok|okay|confirm\b.*|continue|proceed|done|i\s+(?:agree|understand)|haa?n\b.*|हाँ.*|हां.*|"
                  r"ji\s+haa?n)\W*$", re.I)
_KEEPS = re.compile(r"^\W*(?:keep|save|undo|restore|no|not\s+now|don['\u2019]?t(?!\s+save)|back|go\s+back|close|never\s*mind|"
                    r"nahi\w*|नहीं)\b", re.I)
# Hindi and Hinglish put the verb last: "Cancel karo", "रद्द करें" say Cancel and nothing about what. The verb's own
# forms only: "Cancel Karachi trip" names something.
_DO_IT = (r"(?:kar(?:o|do|de|dein|den|ein|en|iye|iyega|na|dijiye)?|kijiye|kijiyega|करो|करें|करे|करिए|करिये|करना|कर|कीजिए|कीजिये)"
          r"(?:\s+(?:do|de|dein|den|dijiye|dijiyega|दो|दे|दें|दीजिए|दीजिये))?")
_BARE_CANCEL = re.compile(rf"^\W*(?:cancel|कैंसल|कैंसिल|रद्द)(?:\s+{_DO_IT})?\W*$", re.I)
# Cancelling what the user is in the middle of closes it, as a bare Cancel does: nothing that was there is lost.
_UNDER_WAY = re.compile(r"^\W*cancel\s+(?:the\s+|this\s+|my\s+)?(?:changes|edit(?:ing|s)?|reply(?:ing)?|uploads?|downloads?)\W*$", re.I)

_PRESSED = frozenset({"button", "submit", "default", "destructive", "splitbutton", "menuitem", "link", "hyperlink", "control",
                      ""})
_BUTTONS = _PRESSED - {"", "control"}
_BOXES = frozenset({"textbox", "edit", "textarea", "textfield", "text field", "combobox", "searchbox", "search field"})


@dataclass(frozen=True)
class Screen:
    """What a press is judged with. `says`: the screen's own sentences; `buttons`: its buttons' names; `where`: the app
    or the page's address; `title`: the window's."""
    says: tuple = ()
    buttons: tuple = ()
    where: str = ""
    title: str = ""


def _line(text) -> str:
    return " ".join(visible(str(text or "")).split())


def screen_of(obs) -> Screen:
    if obs is None:
        return Screen()
    controls = getattr(obs, "controls", ()) or ()
    role = lambda c: (getattr(c, "role", "") or "").lower()  # noqa: E731
    says = [_line(c.name) for c in controls if role(c) not in _BUTTONS | _BOXES]
    says += [_line(x) for x in str(getattr(obs, "data_text", "") or "").splitlines()]
    return Screen(tuple(x for x in says if x), tuple(_line(c.name) for c in controls if role(c) in _BUTTONS),
                  str(getattr(obs, "where", "") or ""), _line(getattr(obs, "title", "")))


def screen_from(names: Iterable[str], where: str = "", title: str = "") -> Screen:
    """The same where only names are known (the gate, for "Do it for me")."""
    got = tuple(_line(n) for n in names or () if _line(n))
    return Screen(got, got, where or "", title or "")


def _asks_about(screen: Screen) -> str:
    """What a dialog on this screen asks the user to agree to losing: DELETE, CANCEL or ""."""
    for t in screen.says:
        if len(t) > _LONGEST or _NOT_ASKING_YOU.match(t) or not (_ASKING.search(t) or _FOR_GOOD.search(t)):
            continue
        if _CANCEL_WORD.search(t):
            return CANCEL
        if _LOSS_WORD.search(t):
            return DELETE
    return ""


def _may_come_back(name: str, screen: Screen) -> bool:
    """Something on the screen speaks of a bin or an undo. It may be a message someone wrote, and a look can't say which
    dialog a text is in (a sheet is told by its place, so what lies behind it counts too): it is never a reason to press
    without a card, only one to ask the quick check. Not for an account, or where something says it is for good."""
    near = [t for t in screen.says if len(t) <= _LONGEST]
    if re.search(r"\baccount\b", name, re.I) or _FOR_GOOD.search(name) \
            or any(_FOR_GOOD.search(t) and _LOSS_WORD.search(t) for t in near):
        return False
    return any(_TO_A_BIN.search(t) for t in near)


_KEYPAD_DELETE = re.compile(r"^\W*(?:delete|clear|all\s+clear|clear\s+entry)\W*$", re.I)


def _edits(name: str, screen: Screen) -> bool:
    """A delete inside a document, which its own undo brings back, or a keypad's Delete."""
    from .autopilot.keys import is_editor

    if "://" in screen.where:
        return False
    if _KEYPAD_DELETE.match(name) and set("0123456789") <= set(screen.buttons):
        return True
    return is_editor(screen.where) and not _asks_about(screen) \
        and not re.search(r"\b(?:file|document|account|forever|permanent\w*|discard|save|saving)\b", name, re.I)


def weigh(name: str, role: str = "", screen: Screen = Screen()) -> tuple:
    """(kind, sure) for pressing this. The strictest of the ways its name can be read."""
    if (role or "").lower().strip() not in _PRESSED:
        return "", False
    got: list = []
    link = (role or "").lower().strip() in ("link", "hyperlink")
    either(lambda n: got.append(_weigh(_line(n), screen, link)) or "", name)
    return max(got, key=lambda g: (bool(g[0]), g[1]), default=("", False))


def _path_of(where: str) -> str:
    """A page's address without its query: the site's own word for where it is ("/cart"). A title may be a chat's name."""
    return where.split("?")[0].split("#")[0] if "://" in where else ""


def _weigh(n: str, screen: Screen, link: bool = False) -> tuple:
    if _TO_A_BIN.search(n) and not _FOR_GOOD.search(n):
        return "", False  # the button itself says it: "Move to Bin"
    asked = _asks_about(screen)
    if _CANCELS.match(n) and not _SENTENCE.search(n) or _CANCELS_LAST.match(n):
        return CANCEL, True
    if _DELETES.match(n) and not _SENTENCE.search(n) or _DELETES_LAST.match(n):
        if _edits(n, screen):
            return "", False
        return DELETE, not _may_come_back(n, screen)
    if asked and _BARE_CANCEL.match(n):  # beside a "Keep it", Cancel is what cancels
        return (asked, False) if any(_KEEPS.match(b) for b in screen.buttons) and not any(
            _YES.match(b) for b in screen.buttons) else ("", False)
    if asked and not _KEEPS.match(n) and (not link or _YES.match(n)):
        return asked, bool(_YES.match(n)) and not (asked == DELETE and _may_come_back(n, screen))
    if _MAYBE_CANCELS.match(n) and not _OFF_A_LIST.search(n) and not _BARE_CANCEL.match(n) and not _UNDER_WAY.match(n):
        return CANCEL, False
    if _MAYBE_DELETES.match(n) and not _OFF_A_LIST.search(n) and not _edits(n, screen) \
            and not (_BARE_REMOVE.match(n) and _A_CART.search(_path_of(screen.where))):
        return DELETE, False
    return "", False


def card(kind: str, name: str, app: str = "", sure: bool = True) -> str:
    from .commits import app_label

    n = _line(name)[:60]
    where = f" in {app_label(app)}" if app else ""
    may = "It" if sure else "It may"
    what = {(DELETE, True): "deletes something you may not get back", (CANCEL, True): "cancels an order or a booking",
            (DELETE, False): "delete something you can't get back", (CANCEL, False): "cancel an order or a booking"}[kind, sure]
    return f"Press {chr(34) + n + chr(34) if n else 'this'}{where}? {may} {what}."


# -- one yes for the whole action -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Yes:
    """The user's yes to a press that deletes or cancels: what the card and the request said, and what was on the screen
    then. It covers the dialog that press opened, once, while it is about the same thing."""
    kind: str
    said: str
    before: tuple


def yes_to(kind: str, card_text: str, name: str, request: str, screen: Screen) -> Yes:
    return Yes(kind, f"{card_text} {name} {request}", screen.says + screen.buttons)


def opened(yes: Yes, screen: Screen) -> list:
    """What is on the screen now that wasn't when the user said yes: the dialog. A name that was in the list behind it and
    is shown once more counts."""
    return list((Counter(screen.says + screen.buttons) - Counter(yes.before)))


def _words(text: str) -> list:
    """Whole words and numbers, as they are compared: "call" is not in "all", nor "4" in "40"."""
    out = [w.removesuffix("'s").removesuffix("\u2019s") for w in _BETWEEN.split(_line(text).casefold())]
    return [w for w in out if w]


def _said(phrase: str, said: list) -> bool:
    """These words, in this order, are in what was said."""
    want = _words(phrase)
    return not want or any(said[i:i + len(want)] == want for i in range(len(said) - len(want) + 1))


_BETWEEN = re.compile(r"[\s,.:;!?()\[\]{}\"\u201c\u201d\u2018\u2026|/\u2013\u2014-]+")
_EVERYONE = re.compile(r"\b(?:every(?:one|body|thing)|all\s+\d+)\b|सभी|सबके|\bsab(?:ke|hi)\b", re.I)
# What names or counts the thing: a number or "all" with the word after it, a run of names, a quotation, other scripts.
_TELLS = re.compile(r"(?:\b\d[\d,.]*|\b(?:all|every|both|entire|whole)\b)(?:\s+[^\s,.!?]+)?|"
                    r"(?<=[\w,'\u2019] )[A-Z][\w'\u2019-]*(?:\s+[A-Z][\w'\u2019-]*)*|"
                    r"[\"\u201c][^\"\u201d]+[\"\u201d]|[^\s\x00-\x7f\u2018-\u201d\u2026\u2013\u2014]+")
# The words a dialog about one deletion starts a line or a button with: anything else there may be a name.
_OPENS_A_LINE = frozenset("""are is do does you your yours this that these those it they the if once all any when will would
really delete deleting deleted discard discarding erase remove cancel cancelling canceling yes no ok okay confirm continue
proceed keep close back go not don't permanently message messages warning""".split())
_ANSWERS = _OPENS_A_LINE | frozenset("want to sure for now and permanently it's anyway order booking chat".split())


def same_thing(yes: Yes, name: str, screen: Screen) -> Optional[bool]:
    """The dialog is about what the user said yes to, and no more. False: it reaches further, or nothing opened (another
    button on the same screen). None: it names something the card didn't, and the rules can't say what."""
    new = opened(yes, screen)
    if not new:
        return False
    said = _words(yes.said)
    lines = [name] + new
    if any(not _said(m.group(0), said) for t in lines for m in _EVERYONE.finditer(t)):
        return False
    if any(len(t) > _LONGEST for t in new) or len(new) > 12:
        return None  # a page, not a dialog
    if any(not _said(m.group(0), said) for t in lines for m in _TELLS.finditer(t)):
        return None
    if any(w not in said and w not in _ANSWERS for w in _words(name)):
        return None  # "Report and delete" does more
    openers = [_words(t)[0] for t in new if t not in screen.buttons and _words(t)]
    return True if all(w in said or w in _OPENS_A_LINE for w in openers) else None


def question(yes: Yes, name: str, screen: Screen) -> str:
    """The DATA of quick.SAME."""
    lines = [f"- {t[:160]}" for t in opened(yes, screen)[:12]]
    return "\n".join([f"AGREED TO: {_line(yes.said)[:400]}", f"BUTTON: {_line(name)[:80]}", "DIALOG:"] + lines)


# -- a website's own form ---------------------------------------------------------------------------------------------------
# Buttons of a filled-in form that only go to another step, keep a change or open something: never asked about.
_MOVES_ON = re.compile(r"^\W*(?:next|previous|prev|back|edit|add|save|show|hide|view|menu|help|browse|choose|select|upload|attach|"
                       r"search|find|filter|apply\s+filters?|go|sort|sign[\s-]*in|log[\s-]*in|forgot)\b", re.I)


def moves_on(name: str) -> bool:
    return bool(_MOVES_ON.match(_line(name)))


def filled_form(obs) -> bool:
    """A website's form with the user's details in it: a box that asks for a fact about them (an email, a phone, a name)
    holds something. A footer's empty newsletter box isn't one, nor is a search or a sign-in (a password's box)."""
    from .engine.loop import is_browser
    from .engine.safety import _asks_a_fact

    where = str(getattr(obs, "where", "") or "") if obs is not None else ""
    if not where or "://" not in where and not is_browser(where):
        return False
    boxes = [c for c in getattr(obs, "controls", ()) or () if (c.role or "").lower() in _BOXES]
    if any(c.secure for c in boxes) and sum(not c.secure for c in boxes) <= 2:
        return False  # signing in
    return any(not c.secure and str(c.value or "").strip() and either(_asks_a_fact, c.name or "") for c in boxes)


def sends_form(name: str, role: str, obs) -> bool:
    """This button may send the form it is on. A link goes to another page, and an icon says nothing."""
    from ..same_name import in_words
    from .engine import risky

    r = (role or "").lower().strip()
    return r in _PRESSED - {"link", "hyperlink", "menuitem"} and in_words(name or "") and not risky.backs_out(name) \
        and not _MOVES_ON.match(_line(name)) and filled_form(obs)


# -- the Delete keys --------------------------------------------------------------------------------------------------------
DELETE_KEYS = frozenset({"Delete", "Backspace", "cmd+delete", "shift+delete", "cmd+shift+delete", "alt+delete"})


def key_deletes(key: str, obs, in_box: Optional[bool] = None) -> tuple:
    """(kind, sure) for a Delete key. In a box it edits. In Finder with cmd it moves files to the bin, and with shift
    too it empties the bin. Anywhere else it takes what is selected: only the quick check can say. `in_box`: the
    keyboard is in a text box, when that was read just now; else the look says."""
    from .commits import app_label

    if key not in DELETE_KEYS or obs is None:
        return "", False
    if in_box is None:
        in_box = any("focused" in c.state and (c.role or "").lower() in _BOXES | {"document"} for c in obs.controls)
    screen = screen_of(obs)
    if in_box or _edits("Delete", screen):
        return "", False
    if app_label(screen.where).lower() == "finder" and key in ("cmd+delete", "cmd+shift+delete"):
        return (DELETE, True) if "shift" in key else ("", False)
    return DELETE, False


def key_question(key: str, obs, task: str) -> str:
    """The DATA of quick.DELETES."""
    on = [f'{c.role} "{_line(c.name)[:60]}"' for c in obs.controls if c.state & {"selected", "focused"}][:5]
    return "\n".join([f"TASK: {_line(task)[:300]}", f"KEY: {key}", f"APP: {_line(obs.where).split('?')[0][:100]}",
                      f"SCREEN: {_line(obs.title)[:120]}", f"SELECTED: {'; '.join(on) or 'not known'}"])
