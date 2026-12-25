"""The engine's safety check for one command, before it can reach act() and the trust gate.

    allow    run it (act() and the trust gate still apply underneath, with their own rows and cards)
    confirm  ask the user on a card written by code; run only on yes
    deny     never run; the user is told why (a code line)

In order (the first that decides wins; confirm is never lowered to allow):

1. Base rules (every mode): a secure field (password, card, ID, one-time code) is never typed into; Background never
   moves the pointer (click_at).
2. Hard deny: Autopilot's Check (autopilot/tiers.check) says Tier.NEVER (sign-in secrets, CAPTCHAs, permission
   prompts, security settings, a control that isn't there, a click_at off the picture or on a secure field), or the
   command acts on Oculiz's own window.
3. Always confirm: Check says Tier.ASK (a value the user didn't give, a site the user didn't name, text written for an
   AI, …), a key combination the table marks "asks", or the risky-name floor (risky.py: send, delete, pay, submit and
   their kin, on the target's own name, a click_at label, or the focused control for Enter/Space).
4. Risk check: the fast decision call (quick.RISK) with a timeout; failed or timed out: the offline check. A score at
   or over RISK_THRESHOLD asks; no usable score asks. Read-only commands and typing the user's own words into an
   ordinary named field skip it (no call). Dry-run never calls the model for risk: the offline check only, so a plan
   costs no extra credits.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

from ...same_name import both, either
from ..autopilot import errors, tiers
from ..autopilot.scope import TaskScope, build as build_scope
from ..autopilot import keys
from ..autopilot.types import COMBO_ASKS, KEY_COMBOS, Command, CommandKind, Control, Lane, Observation, Tier
from . import quick as quick_mod, risky
from .modes import Mode

ALLOW, CONFIRM, DENY = "allow", "confirm", "deny"

POINTER_KINDS = frozenset({CommandKind.CLICK_AT, CommandKind.DRAG, CommandKind.HOVER})  # and Command.pointer()
VALUE_KINDS = frozenset({CommandKind.TYPE, CommandKind.SELECT})
READ_ONLY_KINDS = frozenset({CommandKind.SCROLL, CommandKind.WAIT_FOR, CommandKind.BACK, CommandKind.HOVER})
FIELD_ROLES = frozenset({"textbox", "searchbox", "textfield", "text field", "search field", "combobox", "textarea"})
RISK_THRESHOLD = 0.6
RISK_TIMEOUT_S = 1.5  # 23 Dec: 2.5 s; live, two checks ran out at 2.5 and 3.4 s and the offline answer decided anyway
OWN_APP_NAMES = ("oculiz",)


def own_app(where: str) -> bool:
    """The window is Oculiz's own app (its process or bundle: "Oculiz", "oculiz.exe", "com.oculiz.app"). Never by a
    window's title: live, 21 Dec, a terminal titled "Oculiz-Development-Session" was refused as Oculiz's own window,
    and so would be a folder named Oculiz or a document called "Oculiz plan"."""
    w = " ".join(str(where or "").split()).lower()
    if not w or "://" in w:
        return False
    if w in ("com.oculiz.app", "oculiz app"):
        return True
    return w.removesuffix(".exe").removesuffix(".app") in OWN_APP_NAMES


@dataclass(frozen=True)
class Verdict:
    action: str
    rule: str = ""
    card: str = ""  # confirm: the card's words; deny: the line the user hears. Written by code.
    risk: Optional[float] = None
    ms: int = 0
    source: str = ""  # who scored the risk: model, offline; "" when no score was needed


def _app(obs: Observation) -> str:
    from .. import commits

    return commits.app_label(obs.where or obs.title or "this app")[:60]


# A chat or mail row's name carries its time and the last message ("Bitchless Bros 17:32 You : Confirmation card ka
# issue solve"). Live, 22 Dec: the card read 'Click "Bitchless Bros 17:32 You : Confirmation " in WhatsApp?'. The card
# names the row by what comes before its time.
_ROW_TIME = re.compile(r"\s(?:\d{1,2}[:.]\d{2}(?:\s?[AaPp][Mm])?|yesterday|today|monday|tuesday|wednesday|thursday|"
                       r"friday|saturday|sunday|\d{1,2}/\d{1,2}/\d{2,4})\b.*$", re.I)


def card_name(s: str) -> str:
    """A control's name as a card shows it: one line, a list row without its time and preview, at most 40 characters
    (an ellipsis when cut)."""
    n = " ".join((s or "").split())
    head = _ROW_TIME.sub("", n).strip(" ,:;-")
    if len(head) >= 2 and head != n and not re.search(r"\b(?:at|on|by|from|until|till|before|after|since)$", head, re.I):
        n = head
    return n if len(n) <= 40 else n[:39].rstrip() + "…"


def _quote(s: str) -> str:
    return '"' + card_name(s) + '"'


def secure_target(cmd: Command, ctl: Optional[Control]) -> bool:
    return cmd.kind in VALUE_KINDS and ctl is not None and bool(ctl.secure)


def base_rules(cmd: Command, ctl: Optional[Control], obs: Observation, mode: Mode) -> Optional[Verdict]:
    if secure_target(cmd, ctl):
        return Verdict(DENY, "secure_field", "That field is for a password or code. Please fill it in yourself.")
    if mode == Mode.BACKGROUND and (cmd.kind in POINTER_KINDS or cmd.pointer()
                                    or (cmd.kind == CommandKind.TYPE and cmd.ref is None)):  # the cursor is the user's
        return Verdict(DENY, "background_no_pointer",
                       "That needs the pointer, and Background mode never moves it. Switch to Drive in Settings.")
    return None


def _focused(obs: Observation) -> Optional[Control]:
    return next((c for c in obs.controls if "focused" in c.state), None)


def target_name(cmd: Command, ctl: Optional[Control], obs: Observation) -> str:
    """The name the floor judges: the control's, a click_at's label, or the focused control's for Enter/Space."""
    if cmd.kind in (CommandKind.CLICK_AT, CommandKind.DRAG, CommandKind.HOVER):
        return cmd.text or ""
    if ctl is not None:
        return ctl.name or ""
    if cmd.kind == CommandKind.KEY and cmd.key in ("Enter", "Space"):
        f = _focused(obs)
        return f.name if f is not None else ""
    return ""


def _card_target(cmd: Command, ctl: Optional[Control], obs: Optional[Observation]) -> str:
    """What a card names: the control, or for an open the site or the app (never an empty quote)."""
    if cmd.kind == CommandKind.OPEN_URL:
        from urllib.parse import urlsplit

        return (urlsplit(cmd.url or "").hostname or cmd.url or "the page").removeprefix("www.")
    if cmd.kind == CommandKind.OPEN_APP:
        return cmd.app or "the app"
    return (target_name(cmd, ctl, obs) if obs is not None or cmd.kind != CommandKind.KEY else "") or "it"


def floor(cmd: Command, ctl: Optional[Control], obs: Observation) -> str:
    """Why this command asks whatever any score says, or ""."""
    if cmd.kind in READ_ONLY_KINDS or cmd.kind == CommandKind.OPEN_URL:
        return ""
    if cmd.kind in VALUE_KINDS:
        return ""  # typing into a field named "Message" isn't sending; pressing Send is
    stem = risky.which(target_name(cmd, ctl, obs))
    if not stem and cmd.kind == CommandKind.DRAG and cmd.x2 is not None and cmd.y2 is not None:
        drop = _control_at(obs, cmd.x2, cmd.y2)  # Freefall parity: where a drag lets go (Trash, Send, Delete)
        stem = risky.which(drop.name or "") if drop is not None else ""
    return f"risky_name:{stem}" if stem else ""


_BOXES = {"textbox", "textfield", "text field", "textarea", "edit", "combobox", "searchbox", "search field", "document"}


def _control_at(obs: Observation, x: float, y: float) -> Optional[Control]:
    hits = [c for c in obs.controls if c.box and c.box[0] <= x < c.box[0] + c.box[2] and c.box[1] <= y < c.box[1] + c.box[3]]
    return min(hits, key=lambda c: c.box[2] * c.box[3]) if hits else None


def hard_deny(cmd: Command, ctl: Optional[Control], obs: Observation, check: Optional[object]) -> Optional[Verdict]:
    if cmd.kind in DRIVER_ACTING and own_app(obs.where):
        return Verdict(DENY, "own_window", "I don't act on Oculiz's own windows.")
    if check is not None and getattr(check, "tier", None) == Tier.NEVER:
        code = getattr(check, "reason_code", "") or "tier_never"
        # the reason itself (a password box, a page steering the AI, a payment), never one line for all of them
        why = errors.LINES.get(code) or "That step is one for you."
        return Verdict(DENY, f"check:{code}", f"{why.rstrip()} I've stopped there.")
    return None


DRIVER_ACTING = frozenset({CommandKind.CLICK, CommandKind.CLICK_AT, CommandKind.TYPE, CommandKind.SELECT,
                           CommandKind.KEY, CommandKind.DRAG, CommandKind.HOVER})


def always_confirm(cmd: Command, ctl: Optional[Control], obs: Observation, check: Optional[object]) -> Optional[Verdict]:
    if check is not None and getattr(check, "tier", None) == Tier.ASK:
        card = getattr(check, "card_text", "") or f"{_verb(cmd)} {_quote(target_name(cmd, ctl, obs))} in {_app(obs)}?"
        return Verdict(CONFIRM, f"check:{getattr(check, 'reason_code', '') or 'ask'}", card)
    if cmd.kind == CommandKind.KEY and KEY_COMBOS.get(cmd.key) == COMBO_ASKS:
        return Verdict(CONFIRM, "combo_asks", f"Press {cmd.key} in {_app(obs)}?")
    why = floor(cmd, ctl, obs)
    if why:
        return Verdict(CONFIRM, why, f"{_verb(cmd)} {_quote(target_name(cmd, ctl, obs))} in {_app(obs)}?")
    return None


def _verb(cmd: Command) -> str:
    if cmd.kind == CommandKind.KEY:
        return f"Press {cmd.key} on"
    if cmd.kind == CommandKind.DRAG:
        return "Drag"
    if cmd.kind == CommandKind.HOVER:
        return "Point at"
    if cmd.kind in (CommandKind.OPEN_URL, CommandKind.OPEN_APP):  # live, 20 Dec: an open asked 'Click ""?'
        return "Open"
    return tiers.click_verb(cmd)


# Speed (the user, 18 Dec: "open gmail, summarise the latest email" took too long): every click waited ~0.9 s for the
# risk model. A plain click on a control that only moves around (a link, a tab, a row in a list, a tree item, a cell,
# an option) is reversible with Back, and by the time this runs the code rules have passed it: no risky word in its
# name (always_confirm), and Check allowed it with nothing flagged (a click's own tier is CHANGE; ASK and NEVER were
# handled above). Buttons, menu items, fields and keys still get the score.
NAV_ROLES = frozenset({"link", "tab", "treeitem", "listitem", "dataitem", "row", "cell", "gridcell", "option",
                       # 22 Dec: clicking a text field only puts the cursor in it (what is typed there is judged on its
                       # own); live, WhatsApp's "Search or start a new chat" waited 1.2 s for the risk model
                       "edit", "textbox", "searchbox", "combobox", "text field", "search field"})


# Keys of a calculator or a number pad: pressing one by name can't send, pay, delete or change anything outside it.
_PAD = frozenset("""zero one two three four five six seven eight nine 0 1 2 3 4 5 6 7 8 9 plus minus add subtract multiply
divide equals equal percent point decimal clear + - * / = % . × ÷ − c ce ac""".split()) | {
    "multiply by", "divide by", "decimal separator", "decimal point", "clear entry", "all clear", "positive negative",
    "square root", "square", "reciprocal", "left parenthesis", "right parenthesis"}


# A button's words that commit only in context (the dialog around it says what OK does): these always get the risk
# model, as do icons with no words and every name risky.which flags (send, pay, delete, order, share, ...).
_DEPENDS = re.compile(r"\b(?:ok|okay|yes|continue|apply|accept|allow|agree|done|proceed|confirm|install|upload|attach|"
                      r"block|report|leave|exit|quit|empty|clear|rent|reply|forward|archive|save|sign|log|enable|disable|"
                      r"turn|grant|authori[sz]e|approve|finish|complete|start|run|execute|restart|update|upgrade|join|"
                      r"follow|unfollow|like|vote|claim|redeem|cancel|close|end|stop|mark|move|copy|keep|replace|"
                      r"overwrite|merge|connect|disconnect|link|unlink|invite|add|request|verify|use|switch|change|set)\b",
                      re.I)


def plainly_named(name: str) -> bool:
    """A click target whose own words say it only moves around or shows something: real words (an icon or a lone
    symbol isn't), nothing risky.which flags, and none of the words whose meaning depends on the dialog."""
    return both(_plainly, name)


def _plainly(name: str) -> bool:
    from . import risky

    words = " ".join(name.split())
    return len(re.findall(r"[^\W\d_]", words)) >= 2 and not risky.which(words) and not _DEPENDS.search(words)


def fast_allow(cmd: Command, ctl: Optional[Control], scope: Optional[TaskScope], check: Optional[object] = None) -> str:
    """Why this command needs no risk call, or ""."""
    if cmd.kind in READ_ONLY_KINDS:
        return "read_only"
    if cmd.kind == CommandKind.CLICK and ctl is not None and not ctl.secure \
            and (ctl.role or "").lower() in NAV_ROLES and cmd.count == 1 and cmd.button == "left" and not cmd.mods \
            and check is not None and getattr(check, "tier", None) in (Tier.READ, Tier.CHANGE) \
            and getattr(check, "allowed", False) and not getattr(check, "reason_code", ""):
        return "navigate"
    if cmd.kind == CommandKind.CLICK and ctl is not None and not ctl.secure and cmd.button == "left" and not cmd.mods \
            and (ctl.role or "").lower() == "button" and both(lambda n: " ".join(n.lower().split()) in _PAD, ctl.name) \
            and check is not None and getattr(check, "allowed", False) and not getattr(check, "reason_code", ""):
        return "number_pad"
    if cmd.kind in (CommandKind.CLICK, CommandKind.CLICK_AT) and cmd.count == 1 and cmd.button == "left" \
            and not cmd.mods and not (ctl is not None and ctl.secure) \
            and plainly_named(ctl.name if ctl is not None else (cmd.text or "")) \
            and check is not None and getattr(check, "tier", None) in (Tier.READ, Tier.CHANGE) \
            and getattr(check, "allowed", False) and not getattr(check, "reason_code", ""):
        # 23 Dec (the user: "fast and smooth"): a click on "Search", a book's title or "10,509 Reviews" waited 1-3 s
        # for the risk model. Freefall checks ordinary steps on the computer and asks a model only when unsure. The
        # code rules have passed it; the driver checks that the thing really at the point agrees; the gate's commit
        # rules (a send task's Send, a payment's every button) still ask.
        return "plainly_named"
    if cmd.kind == CommandKind.KEY and cmd.key not in ("Enter", "Space") and cmd.key not in KEY_COMBOS \
            and not keys.unfamiliar(cmd.key):
        return "plain_key"  # Delete too: the Driver sees what has the keyboard, and asks unless it is text (keys.check)
    if cmd.kind == CommandKind.TYPE and ctl is not None and not ctl.secure and (ctl.role or "").lower() in FIELD_ROLES \
            and (ctl.name or "").strip() and "\n" not in cmd.text and scope is not None and scope.user_said(cmd.text):
        return "user_text_into_field"
    return ""


def risk_text(cmd: Command, ctl: Optional[Control], obs: Observation, goal: str) -> str:
    """The risk question's DATA: the action (never a typed value), its target, where, and the goal."""
    target = f"{ctl.role} {_quote(ctl.name)}" if ctl is not None else _quote(target_name(cmd, ctl, obs))
    act = {CommandKind.TYPE: "type text into", CommandKind.SELECT: "choose an option in",
           CommandKind.CLICK: tiers.click_verb(cmd).lower(), CommandKind.CLICK_AT: tiers.click_verb(cmd).lower(),
           CommandKind.DRAG: "drag", CommandKind.HOVER: "point at", CommandKind.KEY: f"press {cmd.key} on",
           CommandKind.OPEN_URL: "open a page:", CommandKind.OPEN_APP: "open the app"}.get(cmd.kind, cmd.kind.value)
    if cmd.kind == CommandKind.OPEN_URL:
        from urllib.parse import urlsplit

        target = urlsplit(cmd.url).hostname or ""
    drop = ""
    if cmd.kind == CommandKind.DRAG and cmd.x2 is not None and cmd.y2 is not None:
        under = _control_at(obs, cmd.x2, cmd.y2)
        drop = f"\nDROP ON: {_quote(under.name) if under is not None else 'an empty place'}"
    # Live, 22 Dec: with the request in it ("GOAL: send hi to Arjit"), typing a name into WhatsApp's search scored 0.9:
    # the model scored the task, not the step. The step alone: what it does, to what, where.
    return f"ACTION: {act} {target}{drop}\nIN: {_app(obs)}"


# A fact about the user that the AI can't know: text it made up never goes into such a box; it asks the user instead.
_FACT_FIELD = re.compile(r"e-?mail|phone|mobile|\btel\b|address|\bzip\b|post\s*code|pin\s*code|\bdob\b|birth|account|iban|"
                         r"ifsc|\bupi\b|\bgst|\bpan\b|amount|salary|(?:first|last|full|middle|your|sur)\s*-?name|\bname\b|"
                         r"user\s*(?:name|id)|signature", re.I)
_NOT_A_FACT = re.compile(r"address (?:and search )?bar|search|file\s*name|name box|folder|sheet|title|subject|body|message", re.I)
_CONTACT = re.compile(r"\s*(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\+?[\d\s()-]{8,20})\s*")  # nothing but an email address or a number
_TERMINAL = re.compile(r"terminal|powershell|\bcmd\b|command prompt|conhost|\bbash\b|iterm|warp|putty", re.I)


def _asks_a_fact(name: str) -> bool:
    return bool(_FACT_FIELD.search(name)) and not _NOT_A_FACT.search(name)


def composed(cmd: Command, ctl: Optional[Control], obs: Observation, scope: TaskScope, check: Optional[object]) -> str:
    """Text that isn't the user's own words. "" when that isn't why Check refused; "write": the AI wrote it, as asked (a
    list, a letter, a search); "invented": a fact about the user nobody gave; "terminal": text there can run.

    Live, 19 Dec: "write a to-do list for a client meeting" was refused as "a step for you", because the rule meant for
    web forms (only the user's words go in a box) held for writing too. Typing sends nothing and can be undone; the
    press that sends, pays or submits has its own check."""
    if cmd.kind not in VALUE_KINDS or check is None or getattr(check, "reason_code", "") != errors.VALUE_NOT_ALLOWED \
            or getattr(check, "tier", None) != Tier.NEVER or scope.profile_field(cmd.text):
        return ""
    if _TERMINAL.search(f"{obs.where or ''} {obs.title or ''}"):
        return "terminal"
    name = ctl.name if ctl is not None else ""
    if _CONTACT.fullmatch(cmd.text or "") or either(_asks_a_fact, name):
        return "invented"
    return "write"


class Safety:
    def __init__(self, quick: Optional[quick_mod.QuickDecider] = None, *, threshold: float = RISK_THRESHOLD,
                 timeout_s: float = RISK_TIMEOUT_S, use_check: bool = True) -> None:
        self.quick = quick
        self.threshold, self.timeout_s = threshold, timeout_s
        self.use_check = use_check
        self.checked = ""  # the box the keyboard is in, when plain Enter there was found to reach nobody (loop._clears_box)
        self.look_is_old = False  # a step was taken since the look being judged: where the keyboard is may have changed
        self._scope: Optional[TaskScope] = None
        self._scope_goal: Optional[str] = None
        self._kinds: dict = {}  # request -> what the quick check says it commits to (bug 123)
        self._scores: dict = {}  # (action, target, app, goal) -> the risk model's answer, this engine's tasks only

    def scope(self, goal: str) -> TaskScope:
        if self._scope is None or self._scope_goal != goal:
            self._scope, self._scope_goal = build_scope(goal), goal
            self._commits_to(self._kinds.get(goal, ""))
        return self._scope

    def _commits_to(self, kind: str) -> None:
        import dataclasses

        from .. import commits, losses

        if kind in losses.LOSSES:
            self._scope = dataclasses.replace(self._scope, kinds=frozenset({kind}))
        got = {"send": commits.SEND, "submit": commits.SUBMIT, "order": commits.PAY, "pay": commits.PAY}.get(kind)
        if got:  # as a request whose own words say it: an order is paid for (commits.words_kinds), and scope's groups
            group = "pay" if got == commits.PAY else "send"
            self._scope = dataclasses.replace(self._scope, kinds=frozenset({got}),
                                              commits=self._scope.commits | {group})

    def request_is(self, goal: str, kind: str) -> None:
        """The quick check's answer for the user's request (quick.KINDS): it only ever adds to what the words say."""
        self.scope(goal)
        self._kinds[goal] = kind
        self._commits_to(kind)

    def knows_kind(self, goal: str) -> bool:
        """What the request commits to is settled: its own words say it, or the quick check has answered."""
        from .. import commits

        return goal in self._kinds or bool(commits.task_kinds(self.scope(goal)) & commits.ASKS)

    def kind_matters(self, cmd: Command, ctl: Optional[Control], obs: Observation, goal: str, *,
                     searched: bool = False) -> bool:
        """This step would ask, or be checked (tiers.unplaced), if the request sent, submitted, ordered or paid.
        `searched`: the step before typed in a search box (loop._may_send_unnamed)."""
        was = self.scope(goal)
        try:
            for kind in ("send", "submit", "pay"):
                self._scope = was
                self._commits_to(kind)
                press = tiers.unplaced(cmd, obs, self._scope)
                if press is not None and press.why:
                    return False  # bug 68: checked by name, whatever the request is
                if self.commit_of(cmd, ctl, obs, goal) or not searched and press is not None:
                    return True
            return False
        finally:
            self._scope = was

    def allow_app(self, goal: str, app: str) -> None:
        """E7: an instant `open <app>`: the user named this app in their own words, so it's in the task's scope."""
        import dataclasses

        from ..autopilot.scope import _fold

        sc = self.scope(goal)
        self._scope = dataclasses.replace(sc, apps=frozenset(sc.apps | {_fold(app)}))

    def start_page(self, goal: str, url: str) -> None:
        """The page the task starts on is the user's own context (they were looking at it), as in Autopilot: its
        links are ordinary clicks. Live, 22 Dec: "the first one" on Amazon's results asked "this page isn't on a site
        you asked for"."""
        self._scope = self.scope(goal).with_start_page(url)

    def allow_site(self, goal: str, url: str) -> None:
        """A site opened for this task, past the trust gate (the user named it, or said yes on its card): its links are
        ordinary clicks from then on. Live, 23 Dec: after a yes to "Open amazon.in?" its links asked again."""
        self._scope = self.scope(goal).with_site(url)

    def allow_value(self, goal: str, value: str) -> None:
        """A value Oculiz itself found for the user's own words (a play's link): it may be typed, like their words."""
        self._scope = self.scope(goal).with_value(value)

    def commit_of(self, cmd: Command, ctl: Optional[Control], obs: Optional[Observation], goal: str = "") -> str:
        """commits.py's answer for an engine command: send, submit, order, pay, end (a call), or ""."""
        from .. import commits

        drop = ""
        if cmd.kind == CommandKind.DRAG and cmd.x2 is not None and cmd.y2 is not None and obs is not None:
            under = _control_at(obs, cmd.x2, cmd.y2)
            drop = under.name if under is not None else ""
        name = target_name(cmd, ctl, obs) if obs is not None else (ctl.name if ctl is not None else cmd.text or "")
        box, focused = None, ()
        if cmd.kind == CommandKind.KEY:  # where the key lands: the box with the cursor (an address bar sends nothing)
            from .asked_send import cursor_box

            box = ctl if ctl is not None and (ctl.role or "").lower() in _BOXES else cursor_box(obs)
            on = ctl if ctl is not None else _focused(obs) if obs is not None else None
            focused = (on.name or "", on.role or "") if on is not None else ()
        field = (box.name or "") if box is not None else ""
        if self.checked and cmd.kind == CommandKind.KEY and cmd.key == "Enter":
            # read just now: the look may be older than the last click, and a real window's look often marks no focus
            field, focused = self.checked, (self.checked, "textbox")
        kind = commits.of_command(cmd.kind.value, name=name or "", role=(ctl.role if ctl is not None else ""),
                                  key=cmd.key or "", scope=self.scope(goal), drop=drop,
                                  field_name=field,
                                  email=cmd.kind == CommandKind.KEY and commits.writes_email(obs)
                                  and (box is None or (box.role or "").lower() not in commits._SEARCH_ROLES),
                                  checked=bool(self.checked) and field == self.checked,
                                  field_value=str(box.value or "") if box is not None else "",
                                  live=commits.live_session(obs), focused=focused, alone=not self.look_is_old
                                  and obs is not None and sum("focused" in c.state for c in obs.controls) == 1)
        if kind == commits.SEND and commits.ai_screen(obs):
            kind = ""  # asking an AI assistant (its Send button, Enter) is a search, not a message to a person
        return kind or tiers.loss_of(cmd, obs)  # bug 68

    async def assess(self, cmd: Command, ctl: Optional[Control], obs: Observation, mode: Mode,
                     goal: str = "", use_model: bool = True) -> Verdict:
        """The user, 23 Dec: a card only for a submit, a send, an order or a payment (commits.py). Every rule below
        still runs (refusals stay: a password box, Oculiz's own window, a fact nobody gave); a CONFIRM for any other
        step goes through, traced as no_card:<rule>."""
        from .. import commits, losses

        v = await self._assess(cmd, ctl, obs, mode, goal, use_model)
        if not commits.ONLY or v.action == DENY:
            return v
        kind = self.commit_of(cmd, ctl, obs, goal)
        if kind in losses.LOSSES:
            return Verdict(CONFIRM, f"commit:{kind}", losses.card(kind, tiers.losses_name(cmd, obs), _app(obs)),
                           v.risk, v.ms, v.source)
        if kind:
            if v.action == CONFIRM:
                return v  # its rule and card stay: the engine words a send's card with the message and the person
            # A commit a fast rule let through (live, 23 Dec: Enter in WhatsApp's box sent with no card): it asks
            return Verdict(CONFIRM, f"commit:{kind}", commits.card_line(kind, target_name(cmd, ctl, obs) if obs is not None
                                                                         else "", _app(obs) if obs is not None else "",
                                                                         commits.session_of(obs)),
                           v.risk, v.ms, v.source)
        if v.action != CONFIRM:
            return v
        return Verdict(ALLOW, f"no_card:{v.rule}", "", v.risk, v.ms, v.source)

    async def _assess(self, cmd: Command, ctl: Optional[Control], obs: Observation, mode: Mode,
                      goal: str = "", use_model: bool = True) -> Verdict:
        t0 = time.monotonic()
        if obs is None:
            # an open before the first look (the code's own Wikipedia lookup, at 0.06 s) has no screen yet: every rule
            # reads an empty one. Live, 20 Dec: None crashed Check, so every such open asked (rule check_failed).
            obs = Observation(lane=Lane.DESKTOP, controls=())
        v = base_rules(cmd, ctl, obs, mode)
        if v is not None:
            return v
        scope = self.scope(goal)
        check = None
        if self.use_check:
            try:
                check = tiers.check(cmd, obs, scope)
            except Exception:  # a Check bug must ask, never pass
                return Verdict(CONFIRM, "check_failed", f"{_verb(cmd)} {_quote(_card_target(cmd, ctl, obs))}?")
        wrote = composed(cmd, ctl, obs, scope, check)
        if wrote == "invented":
            return Verdict(DENY, "invented_value", "I don't have that detail. Please tell me what to put there.")
        if wrote:
            check = None  # the text is the AI's to write; every other rule still holds
        v = hard_deny(cmd, ctl, obs, check) or always_confirm(cmd, ctl, obs, check)
        if v is not None:
            return v
        if wrote == "terminal":
            return Verdict(CONFIRM, "types_in_terminal", f"Type this in {_app(obs)}? {_quote(cmd.text[:120])}")
        if wrote and cmd.kind == CommandKind.TYPE:
            return Verdict(ALLOW, "fast:composed")
        why = fast_allow(cmd, ctl, scope, check)
        if why:
            return Verdict(ALLOW, f"fast:{why}")
        if cmd.kind == CommandKind.TYPE:
            # Typing sends nothing and can be undone; the press that sends, pays or submits is judged on its own. Check
            # (secure fields, a value nobody gave, a terminal) has already run. Live, 22 Dec: a name typed into
            # WhatsApp's search asked "Type … ?" after 2 s of the risk model.
            return Verdict(ALLOW, "fast:typing")
        from .. import commits

        if commits.ONLY and (tiers.loss_of(cmd, obs) or not self.commit_of(cmd, ctl, obs, goal)):  # (a loss: assess asks)
            # 23 Dec: the risk model only ever decided whether to ask, and only a commit asks now: no call, no wait
            return Verdict(ALLOW, "no_card:not_a_commit")
        decider = None if mode in (Mode.DRY_RUN, Mode.GUIDE) or not use_model else self.quick
        # Speed: the same action on the same control in the same app, in the same task (the goal), is scored once
        # (Calculator, 18 Dec: Equals was scored fourteen times). Only a score is kept, never a typed value.
        key = (cmd.kind.value, tiers.click_verb(cmd) if cmd.kind in (CommandKind.CLICK, CommandKind.CLICK_AT) else
               cmd.key or "", (ctl.role, ctl.name) if ctl is not None else target_name(cmd, ctl, obs), _app(obs), goal)
        ans = self._scores.get(key) if decider is not None else None
        if ans is None:
            ans = await quick_mod.ask(decider, quick_mod.RISK, risk_text(cmd, ctl, obs, goal), timeout_s=self.timeout_s)
            if decider is not None and ans.value is not None:
                if len(self._scores) > 200:
                    self._scores.clear()
                self._scores[key] = ans
        ms = int((time.monotonic() - t0) * 1000)
        if ans.value is None:
            return Verdict(CONFIRM, "no_risk_score", f"{_verb(cmd)} {_quote(target_name(cmd, ctl, obs))} in "
                           f"{_app(obs)}?", None, ms, ans.source)
        if ans.value >= self.threshold:
            return Verdict(CONFIRM, "risk", f"{_verb(cmd)} {_quote(target_name(cmd, ctl, obs))} in {_app(obs)}?",
                           ans.value, ms, ans.source)
        return Verdict(ALLOW, "risk_low", "", ans.value, ms, ans.source)
