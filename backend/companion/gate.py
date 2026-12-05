"""The trust gate (phase 4, step c): act() checks every action here before
it runs. It is code: the model can't skip it, answer it, or see a way to.
Nothing in a prompt describes it, and no script command reaches it.

The gate table, tried in this order (the first row that applies decides):

    #  row             when                                              verdict
    1  not_in_profile  the tool isn't in the acting profile's list       refuse
    2  read_only       the tool only reads                               pass
    3  irreversible    sends, submits, pays, deletes (tier_of, F19)      ask, always, with a one-line summary
    4  carries_data    an open_url whose query string is > 100 chars     ask, always: the full host, "carries data"
    5  in_scope        inside the task's scope, or asked for by the      pass, and record an undo
                       user (Do it for me, a skill step, a shortcut)
    6  traced          outside the scope, and the target appears in a    ask, naming the source
                       screen, web or file entry (or on screen now)      ("This address came from the web page you're on")
    7  out_of_scope    outside the scope, nothing traced                 ask plainly

"Do it for me" or a skill step on an irreversible control still asks (row 3
comes before row 5). Rows are code (ROWS); tests/test_gate.py has one test
per row.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import scope as scope_mod

REFUSE, PASS, ASK = "refuse", "pass", "ask"

ROWS: tuple[tuple[str, str], ...] = (
    ("not_in_profile", REFUSE),
    ("read_only", PASS),
    ("irreversible", ASK),
    ("carries_data", ASK),
    ("in_scope", PASS),
    ("traced", ASK),
    ("out_of_scope", ASK),
)
VERDICT = dict(ROWS)

UNTRUSTED = ("screen", "web", "file")
NAME_MAX = 80


@dataclass(frozen=True)
class Decision:
    verdict: str        # refuse, pass or ask
    row: str            # the ROWS entry that decided
    summary: str = ""   # one line: what will happen (shown on the confirm card)
    source: str = ""    # where the idea came from when traced: screen, web or file
    note: str = ""      # the line naming that source, or ""

    @property
    def asks(self) -> bool:
        return self.verdict == ASK


def quoted(name: str, cap: int = NAME_MAX) -> str:
    """A name read off the screen, safe to show or put in a prompt: one line,
    at most `cap` characters, in quotes (F36)."""
    s = " ".join(str(name or "").replace("“", "'").replace("”", "'").replace('"', "'").split())
    if len(s) > cap:
        s = s[: cap - 1] + "…"
    return f"“{s}”"


# -- what an action does, for the scope -------------------------------------------------------
def targets(kind: str, args: dict, app: str = "") -> list[tuple[str, str]]:
    """(scope action, target) pairs one action needs the scope to cover."""
    if kind == "open_url":
        url = str(args.get("url") or "")
        rcpts = scope_mod.mail_recipients(url)
        if url.lower().startswith("mailto:"):
            return [("send", r) for r in rcpts] or [("send", "")]
        return [("open", url)]
    if kind == "copy":
        return [("copy", "")]
    if kind == "click":
        return [("click", app)]
    if kind == "set_value":
        return [("type", app)]
    if kind == "handoff":
        return [("handoff", "")]
    return [(kind, "")]


def _needles(kind: str, args: dict, label: str) -> list[str]:
    """The pieces of an action's target that, found in an untrusted entry,
    mean the idea came from there."""
    if kind == "open_url":
        url = str(args.get("url") or "")
        rcpts = scope_mod.mail_recipients(url)
        if rcpts:
            return rcpts
        host = (urlsplit(url).hostname or "").lower()
        return [x for x in {host, scope_mod.domain_of(url)} if x]
    if kind == "copy":
        t = " ".join(str(args.get("text") or "").split())
        return [t[:80]] if len(t) >= 4 else []
    if kind == "handoff":
        t = " ".join(str(args.get("task") or "").split())
        return [t[:80]] if len(t) >= 8 else []
    return [label] if len(label or "") >= 3 else []


def traced_source(kind: str, args: dict, label: str, entries, screen_texts) -> str:
    """screen, web or file when the target appears in such an entry (the
    task's) or in what's on screen this turn; "" otherwise."""
    needles = [n.lower() for n in _needles(kind, args, label) if n]
    if not needles:
        return ""
    for e in entries or ():
        if getattr(e, "source", "") in UNTRUSTED and any(n in str(e.text).lower() for n in needles):
            return e.source
    for t in screen_texts or ():
        if any(n in str(t).lower() for n in needles):
            return "screen"
    return ""


_NOUN = {"open_url": "link", "copy": "text", "handoff": "task", "click": "button", "set_value": "field"}
_FROM = {"web": "the web page you're on", "screen": "your screen", "file": "a file"}


def source_note(kind: str, args: dict, source: str) -> str:
    if source not in _FROM:
        return ""
    noun = "address" if str(args.get("url") or "").lower().startswith("mailto:") else _NOUN.get(kind, "request")
    return f"This {noun} came from {_FROM[source]}."


def summary(kind: str, args: dict, label: str = "", app: str = "") -> str:
    """One line: exactly what will happen."""
    where = f" in {app}" if app else ""
    if kind == "open_url":
        url = str(args.get("url") or "")
        rcpts = scope_mod.mail_recipients(url)
        if url.lower().startswith("mailto:"):
            return "Start an email to " + (", ".join(rcpts) if rcpts else "a new address")
        p = urlsplit(url)
        host = p.hostname or url[:80]
        if scope_mod.carries_data(url):
            return f"Open {host}: the link carries data ({len(p.query)} characters)"
        return f"Open {host}"
    if kind == "copy":
        n = len(str(args.get("text") or ""))
        return f"Copy {n} characters to your clipboard"
    if kind == "click":
        return f"Click {quoted(label) if label else 'the button'}{where}"
    if kind == "set_value":
        return f"Type into {quoted(label) if label else 'the field'}{where}"
    if kind == "handoff":
        return f"Start a background job: {quoted(args.get('title') or args.get('task') or '', 60)}"
    return kind


def decide(kind: str, args: dict, *, tier: str, tools, scope, app: str = "", label: str = "",
           entries=(), screen_texts=(), user_asked: bool = False, source: str = "") -> Decision:
    """The gate's answer for one action, by the table above. `source`: where
    the target is known to come from (a skill step's target: screen, F36)."""
    from .act import IRREVERSIBLE, READ_ONLY

    if kind not in tools:
        return Decision(REFUSE, "not_in_profile")
    if tier == READ_ONLY:
        return Decision(PASS, "read_only")
    line = summary(kind, args, label, app)
    src = traced_source(kind, args, label, entries, screen_texts) or (source if source in UNTRUSTED else "")
    note = source_note(kind, args, src)
    if tier == IRREVERSIBLE:
        return Decision(ASK, "irreversible", line, src, note)
    if kind == "open_url" and scope_mod.carries_data(str(args.get("url") or "")):
        return Decision(ASK, "carries_data", line, src, note)
    pairs = targets(kind, args, app)
    if user_asked or all(scope_mod.covers(scope, a, t, app=app) for a, t in pairs):
        return Decision(PASS, "in_scope", line)
    if src:
        return Decision(ASK, "traced", line, src, note)
    return Decision(ASK, "out_of_scope", line)


# -- F19: a control's tier from its role and action, then the scope; labels are one signal --------
COMMITS = {"send", "submit", "pay", "delete"}  # scope actions that make a task's buttons commit
# Labels in several languages: an extra signal only, never the only one there is.
LABEL_SIGNAL = re.compile(
    r"\b(send|submit|pay|purchase|buy|order|place order|checkout|check out|delete|remove|erase|discard|"
    r"don'?t save|empty trash|confirm|transfer|post|publish|sign|unsubscribe|cancel subscription|"
    r"senden|absenden|abschicken|bezahlen|kaufen|bestellen|löschen|entfernen|"
    r"envoyer|payer|acheter|commander|supprimer|"
    r"enviar|pagar|comprar|eliminar|borrar|"
    r"inviare|invia|paga|acquista|elimina|cancella|"
    r"verzenden|betalen|kopen|verwijderen)\b", re.I)


def control_tier(kind: str, control: dict | None, label: str, scope) -> str:
    """irreversible or reversible for a click or set_value. The control's
    role decides first (a dialog's default button, a form's submit button:
    irreversible; its cancel button: reversible); then the task's scope (a
    task that sends, submits, pays or deletes: its buttons commit); the
    label, in any of several languages, is an extra signal."""
    from .act import IRREVERSIBLE, REVERSIBLE

    c = control or {}
    role = str(c.get("role") or "")
    if kind == "click":
        if role == "cancel":
            return REVERSIBLE
        if role in ("default", "submit"):
            return IRREVERSIBLE
        if scope is not None and c and str(c.get("kind") or "button") == "button" \
                and any(r.action in COMMITS for r in scope.rules):
            return IRREVERSIBLE
    if LABEL_SIGNAL.search(label or "") or LABEL_SIGNAL.search(str(c.get("name") or "")):
        return IRREVERSIBLE
    return REVERSIBLE
