"""Bug 68 (Chetan, 26 Dec 2026): a card before a press that deletes or discards something that can't be got back (an
account, a chat, a draft), cancels an order or a booking, or sends a website's form with the user's details in it. It
asks even when the user asked for that very thing: one misheard word is enough to lose it.

commits.py judges a press by the button's own words. These need the screen too: a "Yes" deletes when the dialog says
"Delete this chat?", and "Delete" loses nothing where the screen says it goes to a bin. So this is the same question,
asked of a button on a screen:

    judge(...)      -> (kind, sure). DELETE or CANCEL, and whether the rules are certain. Not sure: the quick check says
                       (engine/unplaced.py), and no answer asks. ("", False): neither.
    sends_form(...) -> the button may send a filled-in form, whatever it is called. Always the quick check's to say.
    same_thing(...) -> does the user's yes to the button cover the dialog it opened? None: can't tell.

No card: a removal from a cart, a list or a filter, an unlike, an unfollow (Chetan), a delete in an app that edits (its
own undo), anything the screen says goes to a bin, a tab or an app closed, a "Cancel" that only closes a dialog."""

from __future__ import annotations

import re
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
_OFF_A_LIST = re.compile(r"\b(?:cart|basket|bag|wish\s*list|list|queue|playlist|favou?rites|filters?|tags?|search|text|"
                         r"input|field|selection|format(?:ting)?|recent|items?|quantity)\b", re.I)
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
_TO_A_BIN = re.compile(r"\b(?:mov(?:e[sd]?|ing)|sent?|go(?:es)?|put)\b.{0,40}\b(?:bin|trash|recently\s+deleted|recycle\s+bin)\b|"
                       r"\byou\s+can\s+(?:undo|restore|recover)\b|\bcan\s+be\s+(?:undone|restored|recovered)\b", re.I)
_LONGEST = 220  # a dialog's sentence, not a page of text

# -- the answer to a dialog -----------------------------------------------------------------------------------------------
_YES = re.compile(r"^\W*(?:yes\b.*|ok|okay|confirm\b.*|continue|proceed|done|i\s+(?:agree|understand)|haa?n\b.*|हाँ.*|हां.*|"
                  r"ji\s+haa?n)\W*$", re.I)
_KEEPS = re.compile(r"^\W*(?:keep|save|undo|restore|no|not\s+now|don['\u2019]?t(?!\s+save)|back|go\s+back|close|never\s*mind|"
                    r"nahi\w*|नहीं|रद्द\s+करें)\b", re.I)
_BARE_CANCEL = re.compile(r"^\W*cancel\W*$", re.I)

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
    return Screen(tuple(dict.fromkeys(x for x in says if x)), tuple(_line(c.name) for c in controls if role(c) in _BUTTONS),
                  str(getattr(obs, "where", "") or ""), _line(getattr(obs, "title", "")))


def screen_from(names: Iterable[str], where: str = "", title: str = "") -> Screen:
    """The same where only names are known (the gate, for "Do it for me")."""
    got = tuple(dict.fromkeys(_line(n) for n in names or () if _line(n)))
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


def _comes_back(name: str, screen: Screen) -> bool:
    """The screen itself says what is deleted goes to a bin or can be undone, and nothing on it says it can't."""
    near = [t for t in screen.says if len(t) <= _LONGEST]
    if _FOR_GOOD.search(name) or any(_FOR_GOOD.search(t) and _LOSS_WORD.search(t) for t in near):
        return False
    return bool(_TO_A_BIN.search(name)) or any(_TO_A_BIN.search(t) for t in near)


def _edits(name: str, screen: Screen) -> bool:
    """A delete inside a document, which its own undo brings back, or a keypad's Delete."""
    from .autopilot.keys import is_editor

    if sum(n in "0123456789" for n in set(screen.buttons) if len(n) == 1) >= 8:
        return True
    return "://" not in screen.where and is_editor(screen.where) and not _asks_about(screen) \
        and not re.search(r"\b(?:file|document|account|forever|permanent\w*|discard|save|saving)\b", name, re.I)


def judge(name: str, role: str = "", screen: Screen = Screen()) -> tuple:
    """(kind, sure) for pressing this. The strictest of the ways its name can be read."""
    if (role or "").lower().strip() not in _PRESSED:
        return "", False
    got: list = []
    link = (role or "").lower().strip() in ("link", "hyperlink")
    either(lambda n: got.append(_judge(_line(n), screen, link)) or "", name)
    return max(got, key=lambda g: (bool(g[0]), g[1]), default=("", False))


def _judge(n: str, screen: Screen, link: bool = False) -> tuple:
    asked = _asks_about(screen)
    if _CANCELS.match(n) and not _SENTENCE.search(n) or _CANCELS_LAST.match(n):
        return CANCEL, True
    if _DELETES.match(n) and not _SENTENCE.search(n) or _DELETES_LAST.match(n):
        if _edits(n, screen) or _comes_back(n, screen):
            return "", False
        return DELETE, True
    if asked == DELETE and _comes_back(n, screen):
        asked = ""
    if asked and _BARE_CANCEL.match(n):  # beside a "Keep it", Cancel is what cancels
        return (asked, False) if any(_KEEPS.match(b) for b in screen.buttons) and not any(
            _YES.match(b) for b in screen.buttons) else ("", False)
    if asked and not _KEEPS.match(n) and (not link or _YES.match(n)):
        return asked, bool(_YES.match(n))
    if _MAYBE_CANCELS.match(n) and not _OFF_A_LIST.search(n):
        return CANCEL, False
    if _MAYBE_DELETES.match(n) and not _OFF_A_LIST.search(n) and not _edits(n, screen) and not _comes_back(n, screen) \
            and not _A_CART.search(f"{screen.where} {screen.title}"):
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
    before: frozenset


def yes_to(kind: str, card_text: str, name: str, request: str, screen: Screen) -> Yes:
    return Yes(kind, f"{card_text} {name} {request}", frozenset(screen.says) | frozenset(screen.buttons))


def opened(yes: Yes, screen: Screen) -> list:
    """What is on the screen now that wasn't when the user said yes: the dialog."""
    return [t for t in dict.fromkeys(screen.says + screen.buttons) if t not in yes.before]


_EVERYONE = re.compile(r"\b(?:every(?:one|body|thing)|all\s+\d+)\b|सभी|सबके|\bsab(?:ke|hi)\b", re.I)
_TELLS = re.compile(r"\d+|\b(?:all|every|both|entire|whole)\b|(?<=[a-z,] )[A-Z][\w'\u2019-]+|[\"\u201c][^\"\u201d]+[\"\u201d]|[^\W\d_a-zA-Z]+")
_PLAIN = re.compile(r"[a-zà-ÿ]+", re.I)


def same_thing(yes: Yes, name: str, screen: Screen) -> Optional[bool]:
    """The dialog is about what the user said yes to, and no more. False: it reaches further, or nothing opened (another
    button on the same screen). None: it names something the card didn't, and the rules can't say what."""
    new = opened(yes, screen)
    if not new:
        return False
    said = yes.said.casefold()
    text = " ".join([name] + new)[:1500]
    if any(m.group(0).casefold() not in said for m in _EVERYONE.finditer(text)):
        return False
    if any(len(t) > _LONGEST for t in new) or len(new) > 12:
        return None  # a page, not a dialog
    lines = [name] + new
    unknown = [m.group(0) for t in lines for m in _TELLS.finditer(t) if m.group(0).strip('"\u201c\u201d').casefold() not in said]
    return None if unknown else True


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
