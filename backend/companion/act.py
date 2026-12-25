"""act(): the one door every action goes through (docs/companion-architecture.md,
sections 1 and 4).

Actions are copy, open_url, handoff, set_value (a replayed skill's auto-type)
and click ("Do it for me"). Drawing and speech are output, not actions: they
stream to the overlay and never come here.

Each action gets a permission tier tag:

    read_only     reads, changes nothing
    reversible    changes something the user can undo
    irreversible  send, submit, pay, delete: can't be taken back

Every action goes through the trust gate (gate.py) first: refused, passed
or asked, by one table in code. The trace records the tier and the gate's
row. Asking happens on the overlay (a confirm card); nothing runs until the
user says yes.

A click is never done by the backend and never repeated automatically. act()
asks the Rust shell for it over the shell socket (T2, platform/shell.py),
which clicks and answers. When the socket isn't there (nothing was sent), the
overlay carries it instead: an "input" event on the turn's stream; the
overlay runs the Tauri companion_click and reports the result to
POST /api/companion/input_result. The trace records which path was used.
When the answer is anything but "ok", or doesn't come in time, the result is
not "ok" and the caller stops and asks the user.
"""

from __future__ import annotations

import asyncio
import os
import re
import threading
import time
import types
import uuid
import weakref
from contextvars import ContextVar
from dataclasses import dataclass, field

READ_ONLY, REVERSIBLE, IRREVERSIBLE = "read_only", "reversible", "irreversible"
TIERS = (READ_ONLY, REVERSIBLE, IRREVERSIBLE)


@dataclass(frozen=True)
class Tool:
    """One row of the tool table: its tier, and how it is undone (or why it can't be)."""
    kind: str
    tier: str
    undo: str


# Every tool, in one table (F16). A click or set_value on a control that sends,
# submits, pays or deletes is irreversible (tier_of: the control's role, then its label).
TOOLS: dict[str, Tool] = {t.kind: t for t in (
    Tool("look", READ_ONLY, "nothing to undo: it only reads the screen"),
    Tool("copy", REVERSIBLE, "restore the clipboard as it was"),
    Tool("open_url", REVERSIBLE, "none: it opens a page in a new tab, which the user closes"),
    Tool("handoff", REVERSIBLE, "none here: the background job can be stopped in Oculiz"),
    Tool("set_value", REVERSIBLE, "restore the field's old value"),
    Tool("click", REVERSIBLE, "none: a click can't be taken back, so irreversible ones always ask first"),
    # Phase 7: Files (platform/files.py). Reads pass; every change has an undo
    # (step e) except empty_trash, which always asks.
    Tool("list", READ_ONLY, "nothing to undo: it only reads a folder"),
    Tool("stat", READ_ONLY, "nothing to undo: it only reads a file's details"),
    Tool("search", READ_ONLY, "nothing to undo: it only reads folders"),
    Tool("read_text", READ_ONLY, "nothing to undo: it only reads a file's text"),
    Tool("size", READ_ONLY, "nothing to undo: it only adds up sizes"),
    Tool("move", REVERSIBLE, "move it back"),
    Tool("rename", REVERSIBLE, "rename it back"),
    Tool("copy_file", REVERSIBLE, "remove the copy"),
    Tool("make_folder", REVERSIBLE, "remove the folder while it's empty"),
    Tool("trash", REVERSIBLE, "put it back where it was (Oculiz's trash keeps the original path)"),
    Tool("write_text", REVERSIBLE, "restore the old version, kept before writing"),
    Tool("empty_trash", IRREVERSIBLE, "none: the files are deleted, so it always asks"),
    # Phase 7.2 (f): a settings recipe (platform/recipes.py); the value read first is its undo.
    Tool("setting", REVERSIBLE, "set it back to the value it had"),
    # Step e: "undo that" after a Files task (the shortcut only): its changes taken back, newest first.
    Tool("files_undo", REVERSIBLE, "none: it is the undo of a Files task"),
    Tool("office_undo", REVERSIBLE, "none: it is the undo of edits in an open Office document"),
    # Phase 8 (terminal/run.py steps): reads and opens; new files (touch, zip, unzip, made beside the
    # originals); and every ask-first step (P3, P4), whose card line terminal/facts.py writes.
    Tool("term_read", READ_ONLY, "nothing to undo: it only reads, or opens something to look at"),
    Tool("term_make", REVERSIBLE, "remove what was made"),
    Tool("term_ask", IRREVERSIBLE, "it always asks first; Undo where the card says so"),
    # PR D1: the play key for an app the user's words asked to play in (Spotify); its undo pauses it again.
    Tool("media_play", REVERSIBLE, "pause it again"),
    # PR D2: the user's connected account (companion/connected.py): its allowlisted searches, and Spotify playback.
    Tool("app_read", READ_ONLY, "nothing to undo: it only searches your connected account"),
    Tool("app_play", REVERSIBLE, "pause it again"),
    # UIX-A (F217): the UI executor's other commands (autopilot/). A Driver carries them out, not run() below; they are
    # here so the gate and the trace know each one's tier. click and open_url above are shared with the other profiles.
    Tool("type", REVERSIBLE, "clear the field again (the old value is kept)"),
    # H0: a click at a point of this turn's screenshot (the gate judges it as a click; a Driver runs it)
    Tool("click_at", REVERSIBLE, "none: a click can't be taken back, so irreversible ones always ask first"),
    Tool("select", REVERSIBLE, "choose the old option again"),
    Tool("key", REVERSIBLE, "none: a key press can't be taken back; Enter on a button that commits asks first"),
    Tool("open_app", REVERSIBLE, "none: it opens an app, which the user closes"),
    Tool("scroll", READ_ONLY, "nothing to undo: it only moves the view"),
    Tool("wait_for", READ_ONLY, "nothing to undo: it only waits and reads"),
    Tool("back", READ_ONLY, "nothing to undo: it goes back one page"),
    # Freefall parity (Drive mode): a drag moves what it picks up; a hover only moves the pointer.
    Tool("drag", REVERSIBLE, "none: a drag can't be taken back, so a drop onto Trash, Delete or Send asks first"),
    Tool("hover", READ_ONLY, "nothing to undo: it only moves the pointer"),
)}
# a Driver runs these (click_at: H0)
AUTOPILOT_KINDS = ("type", "select", "key", "open_app", "scroll", "wait_for", "back", "click_at", "drag", "hover")
KINDS = tuple(k for k in TOOLS if k != "look" and k not in AUTOPILOT_KINDS)  # the actions act() runs
FILE_READS = ("list", "stat", "search", "read_text", "size")
FILE_CHANGES = ("move", "rename", "copy_file", "make_folder", "trash", "write_text", "empty_trash")
FILE_KINDS = FILE_READS + FILE_CHANGES
TERM_KINDS = ("term_read", "term_make", "term_ask")

# How long a click waits for the overlay's report before the turn stops and asks.
INPUT_TIMEOUT_S = 10.0
SCRIPT_CONFIRM_S = 120.0

@dataclass
class Action:
    kind: str                      # one of KINDS
    args: dict = field(default_factory=dict)
    label: str = ""                # the control's name, for a click or set_value (never logged as text)
    control: dict | None = None    # the control acted on (kind, name, role, app), for F19's tier
    user_asked: bool = False       # the user asked for exactly this (Do it for me, a skill step, a shortcut)
    source: str = ""               # where the target came from when known: a skill step's is "screen" (F36)
    undoing: bool = False          # this restores an earlier action ("undo that"): no new undo, nothing traced
    way: str = ""                  # phase 5: how a click or set_value is carried out (escalate.WAYS); "" = as before
    unseen: bool = False           # F97: the user neither named this target nor was shown it: always a card
    older: str = ""                # F106: only an older task showed this target: its title, named on the card
    weight: int = 1                # F94: the files a change touches (a folder: every file inside); the plan card counts it
    said_yes: bool = False         # set by ask(): the user confirmed this action on the gate's own card
    loss: tuple = ()               # bug 68: (kind, screen) of a press that deletes or cancels, as _loss_on read it


# Bug 97: what the look a step was chosen from says about its screen (autopilot/gated.screen_of), for every gate that step
# passes: its lane's own, and the driver's or the press ladder's behind it. Set for that one step; None: nothing is known.
SCREEN: ContextVar = ContextVar("gate_screen", default=None)


@dataclass
class Result:
    status: str                    # ok, failed, timeout, unknown, cancelled, declined, refused, not_attempted
    detail: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _user_named_setting(scope, name: str) -> bool:
    return any(getattr(r, "action", "") == "setting" and getattr(r, "on", "") == name
               and getattr(r, "source", "user") == "user" and getattr(r, "allows", True)
               for r in (getattr(scope, "rules", None) or ()))


def tier_of(action: Action, scope=None) -> str:
    """The action's tier. A click or set_value is irreversible by the
    control's role and the task's scope first; its label is one more signal
    (F19, gate.control_tier)."""
    from . import gate

    if action.kind not in TOOLS:
        raise ValueError(f"not an action: {action.kind}")
    if action.kind in ("click", "set_value"):
        return gate.control_tier(action.kind, action.control, action.label, scope)
    if action.kind == "drag":  # Freefall parity: judged like a click on what it picks up
        return gate.control_tier("click", action.control, action.label, scope)
    if action.kind == "setting" and action.args.get("name") == "wifi" and action.args.get("value") == "off" \
            and not _user_named_setting(scope, "wifi"):
        # P6: it cuts the connection Oculiz itself uses. Asked for in the user's own words ("turn off wifi") the words
        # are the yes, as for a message they asked to send (18 Dec): turning it back on needs no network (direct.py and
        # scope._settings_said read "turn on wifi" on this computer). Decided by anything else, it asks.
        return IRREVERSIBLE
    if action.kind == "write_text":
        from .platform import files as files_mod

        # Overwriting a file too big to keep a copy of can't be undone: it asks.
        return IRREVERSIBLE if files_mod.needs_backup_skip(str(action.args.get("path") or "")) else REVERSIBLE
    return TOOLS[action.kind].tier


def _screen_texts(turn) -> list[str]:
    """What's on screen this turn, as text: control names and window titles."""
    out = [str(c.get("name") or "") for c in (getattr(turn, "controls", None) or []) if c.get("name")]
    sg = getattr(turn, "sg", None)  # a replayed skill: its steps' names were read off the screen (F36)
    for st in ((getattr(sg, "skill", None) or {}).get("steps") or []) if sg is not None else []:
        out += [str((st.get("target") or {}).get("name") or ""), str((st.get("window") or {}).get("title") or "")]
    prep = getattr(turn, "prep", None)
    for w in (getattr(prep, "window", None), getattr(prep, "under", None)):
        if isinstance(w, dict) and w.get("title"):
            out.append(str(w["title"]))
    return out


def _loss_on(turn, rec, action: Action, app: str) -> dict | None:
    """Bug 68: what losses.py says of a press whose step brought no look: by the controls this turn read. There is no
    quick check here, so what the rules can't tell asks too. The user's yes to the press that opened this dialog covers
    it (losses.same_thing), once."""
    from . import losses
    from .autopilot.desktop.controls import to_control

    raw = getattr(turn, "controls", None) or []
    ctls = tuple(to_control(c, i + 1) for i, c in enumerate(raw))
    look = types.SimpleNamespace(controls=ctls, data_text="", title="", where=app)
    screen = losses.screen_of(look) if ctls else losses.screen_from(_screen_texts(turn), where=app)
    name, role = action.label or str((action.control or {}).get("name") or ""), str(
        (action.control or {}).get("role") or (action.control or {}).get("kind") or "")
    kind, sure = losses.judge(name, role, screen)
    yes = getattr(rec, "loss_yes", None)
    action.loss = (kind, screen)
    if not kind or yes is not None and yes.kind == kind and losses.same_thing(yes, name, screen):
        return None
    return {"loss": kind, "unsure": not sure}


def _user_words(turn, task) -> tuple:
    """F117: the user's own words in this task (typed, or heard clearly), this turn's too: a Files link's data is
    the user's only when it is in these."""
    words = list(getattr(task, "user_words", None) or ())
    if getattr(turn, "own_words", True) and getattr(turn, "heard", ""):
        words.append(turn.heard)
    return tuple(words)


async def check(turn, action: Action, who: str):
    """The gate's decision for one action (gate.py), and its tier."""
    from . import gate, profiles
    from . import scope as scope_mod

    tools = profiles.tools_of(who)
    rec = getattr(turn, "task", None)
    if action.kind not in tools or (TOOLS[action.kind].tier == READ_ONLY
                                    and not gate.term_link_sends_data(action.kind, action.args)):
        tier = tier_of(action)
        return gate.decide(action.kind, action.args, tier=tier, tools=tools, scope=None), tier
    sc = await scope_mod.ready(rec) if rec is not None else None
    tier = tier_of(action, sc)
    app = str((action.control or {}).get("app") or getattr(rec, "app", "") or "")
    entries = tuple(rec.entries) if rec is not None else ()
    # Phase 7: text Files read this turn (memory only), so a change whose idea came from a file names it.
    # F116: and text the task read in its earlier turns (memory only), so a change based on it names the file.
    task = getattr(turn, "task", None)
    texts = {**(getattr(task, "file_texts", None) or {}), **(getattr(turn, "files_texts", None) or {})}
    entries += tuple(gate.FileText(n, t) for n, t in texts.items())
    screen = SCREEN.get()
    if screen is None and action.kind == "click":
        screen = _loss_on(turn, rec, action, app)  # bug 68: "Do it for me", a skill: no look came with the step
    d = gate.decide(action.kind, action.args, tier=tier, tools=tools, scope=sc or scope_mod.Scope(), app=app,
                    label=action.label or str((action.control or {}).get("name") or ""),
                    entries=entries, screen_texts=_screen_texts(turn),
                    user_asked=action.user_asked, source=action.source, grants=_grants_for(turn, who),
                    unseen=action.unseen, user_words=_user_words(turn, task),
                    code_links=tuple(getattr(turn, "code_links", None) or ()), control=action.control,
                    screen=screen, field_name=str(action.args.get("field") or ""))
    if action.older and d.verdict == gate.ASK and d.row in ("unseen", "out_of_scope"):  # F106: either way it asks
        import dataclasses
        import os as _os

        name = _os.path.basename(str(action.args.get("src") or action.args.get("path") or "").rstrip("/\\"))
        d = dataclasses.replace(d, note=older_note(name, action.older))
    return d, tier


def older_note(name: str, title: str) -> str:
    """F106: the card's words when a change reaches into an older task (code-worded)."""
    return f'{name or "This"} was in your earlier task "{title}", not this one.'.replace('""', '"')


def _grants_for(turn, who: str) -> tuple:
    """Phase 7.2 (h): the user's "Always allow" grants, for the Files profile
    only, and not for a request that affects more files than a grant covers
    (files_loop sets turn.grants_off)."""
    if who != "files" or getattr(turn, "grants_off", False):
        return ()
    from . import grants

    return tuple(grants.all_grants())


class Inputs:
    """Clicks the backend has asked the overlay for, waiting for its report."""

    def __init__(self) -> None:
        self._waiting: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}

    def open(self) -> tuple[str, asyncio.Future]:
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        iid = uuid.uuid4().hex[:12]
        self._waiting[iid] = (loop, fut)
        return iid, fut

    def close(self, iid: str) -> None:
        self._waiting.pop(iid, None)

    def report(self, iid: str, status: str, detail: dict | None = None) -> bool:
        """The overlay's report for one input. False when nothing is waiting
        for it (already timed out, stopped, or never asked)."""
        entry = self._waiting.pop(iid, None)
        if entry is None:
            return False
        loop, fut = entry
        status = status if status in ("ok", "failed") else "unknown"

        def settle() -> None:
            if not fut.done():
                fut.set_result(Result(status, dict(detail or {})))

        loop.call_soon_threadsafe(settle)
        return True


INPUTS = Inputs()

# How long a confirm card waits for the user; no answer counts as Cancel.
CONFIRM_TIMEOUT_S = 60.0
ANSWERS = ("confirm", "cancel")
# Phase 5 (d): the stuck card. Enter = I did it; Esc (dismiss) and the timeout
# leave the step with the user; Stop only by its button or by saying "stop".
STUCK_ANSWERS = ("did_it", "skip", "stop", "dismiss")
# Phase 5 (f): the Guide-mode offer. Enter = Yes; Esc, no answer or unclear = No.
OFFER_ANSWERS = ("yes", "no", "dismiss")
# Phase 6 (d): the user went to another app mid-walkthrough. Enter = Carry on; Esc = close.
AWAY_ANSWERS = ("carry_on", "go_back", "dismiss")
# Phase 7 (a): may Files work in this folder? Enter = Allow once; Esc, no answer or unclear = Don't allow.
FOLDER_ANSWERS = ("allow_once", "always", "deny")
# The engine's open question (the user, 22 Dec: "What is the logo file's name?" came with Done, carry on / Stop, and the
# spoken answer was thrown away): typed or said, the user's own words are the answer ("reply:<words>"); or Stop.
QUESTION_ANSWERS = ("reply", "cancel")
REPLY_MAX = 300


def reply_of(answer: str) -> str:
    """The words of a question card's answer ("reply:<words>"), or "" for any other answer."""
    return answer[len("reply:"):].strip()[:REPLY_MAX] if isinstance(answer, str) and answer.startswith("reply:") else ""
# Phase 7.2 (h): a card that also offers "Always allow" (its button only: never voice or typed text).
GRANT_ANSWERS = ("confirm", "cancel", "always_allow")


class Confirms:
    """The gate's questions waiting for the user's answer (the confirm card).
    Only an answer that names a pending id counts: it comes over
    POST /api/companion/input_result (with the launch token) or the voice
    route, never from anything a model wrote."""

    def __init__(self) -> None:
        self._waiting: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}
        self._unclear: dict[str, int] = {}
        self._answers: dict[str, tuple[str, ...]] = {}
        self._waited = 0.0                       # F102: seconds cards have waited for the user, all told ...
        self._open_at: dict[str, tuple[float, asyncio.Future, asyncio.AbstractEventLoop]] = {}  # ... the open ones
        self._last_closed = float("-inf")       # when the last card was answered or closed (monotonic)
        self._on_end: list = []                 # who wants to know when a card ends (weak: a driver that is gone is dropped)
        self._status: set[str] = set()          # cards that stay up while Oculiz works (the driving bar): not a question

    def open(self, answers: tuple[str, ...] = ANSWERS, status: bool = False) -> tuple[str, asyncio.Future]:
        """status: a card that stays up the whole time Oculiz works (the driving bar's Stop / Carry on), not a question
        waiting for the user: it never holds the takeover watch (up())."""
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        cid = uuid.uuid4().hex[:12]
        if status:
            self._status.add(cid)
        self._waiting[cid] = (loop, fut)
        self._answers[cid] = tuple(answers)
        self._open_at[cid] = (time.monotonic(), fut, loop)
        fut.add_done_callback(lambda _f, cid=cid: self._closed(cid))
        return cid, fut

    def up(self, grace_s: float = 0.0) -> bool:
        """A card is waiting for the user, or one was answered less than grace_s ago. Answering a card is the user
        moving the mouse and clicking (or pressing Enter): the takeover watch holds meanwhile (desktop/signals.py)."""
        for cid, (loop, fut) in list(self._waiting.items()):
            if cid in self._status:
                continue
            # a card from a turn that's gone (answered, or its loop closed) waits for no one: never a reason to hold
            # the watch, or a takeover could never stop a task again
            if not fut.done() and not loop.is_closed():
                return True
        return time.monotonic() - self._last_closed < grace_s

    def on_end(self, method) -> None:
        """`method(answered)` is called the moment a card ends: True, the user answered it (any answer); False, it
        closed without one. For as long as its object lives."""
        self._on_end.append(weakref.WeakMethod(method))

    def _ended(self, answered: bool) -> None:
        for ref in list(self._on_end):
            method = ref()
            if method is None:
                self._on_end.remove(ref)
                continue
            try:
                method(answered)
            except Exception:
                pass  # never in the way of the answer itself

    def _closed(self, cid: str) -> None:
        if cid in self._waiting and cid not in self._status:
            self._last_closed = time.monotonic()
        e = self._open_at.pop(cid, None)
        if e is not None:
            self._waited += time.monotonic() - e[0]

    def waited(self) -> float:
        """F102: seconds spent waiting for answers so far (the open cards' time included). A Files turn's time limit
        leaves it out: the clock runs only while Oculiz works."""
        now = time.monotonic()
        for cid, (_t, fut, loop) in list(self._open_at.items()):
            if fut.done() or loop.is_closed():  # a card from a turn that's gone (its loop closed) waits for no one
                self._open_at.pop(cid, None)
        return self._waited + sum(now - t for t, _f, _l in list(self._open_at.values()))

    def close(self, cid: str) -> None:
        self._closed(cid)
        if self._waiting.pop(cid, None) is not None and cid not in self._status:
            self._last_closed = time.monotonic()
            self._ended(False)
        self._status.discard(cid)
        self._unclear.pop(cid, None)
        self._answers.pop(cid, None)

    def pending(self, cid: str) -> bool:
        return cid in self._waiting

    def takes(self, cid: str, answer: str) -> bool:
        """This card has `answer` among its own answers."""
        return answer in self._answers.get(cid, ())

    def picks_by_voice(self, cid: str) -> bool:
        """A choice card answered by saying the choice (the user, 20 Dec): only one whose answers are all plain picks
        (choice_0.., choice:0..) and cancel. A card whose choice does something by itself ("Empty" the Trash) stays
        click-only, and so does the file picker."""
        import re

        answers = self._answers.get(cid, ())
        return (cid in self._waiting and any(re.fullmatch(r"choice[_:]\d+", a) for a in answers)
                and all(re.fullmatch(r"choice[_:]\d+", a) or a in ("cancel", "dismiss") for a in answers))

    def kind(self, cid: str) -> str:
        """"stuck" or "offer" for phase 5's cards, else "confirm"."""
        a = self._answers.get(cid)
        if a and a[0].startswith("pick:"):
            return "picker"  # phase 8: click only
        if a and (a[0].startswith(("choice:", "choice_")) or a in (("search", "cancel"), ("empty", "not_now"))):
            return "choice"  # phase 8: click only
        if a == QUESTION_ANSWERS:
            return "question"
        return ("stuck" if a == STUCK_ANSWERS else "offer" if a == OFFER_ANSWERS
                else "away" if a == AWAY_ANSWERS else "folder" if a == FOLDER_ANSWERS else "confirm")

    def answer(self, cid: str, answer: str) -> bool:
        """The user's answer to one card. False (and ignored) for an id
        nothing is waiting for (stale, already answered, never asked) or an
        answer that card doesn't take (confirm/cancel; the stuck card's own)."""
        if reply_of(answer):  # a question card's typed or spoken words
            if "reply" not in self._answers.get(cid, ()):
                return False
            answer = "reply:" + reply_of(answer)
        elif answer == "reply" or answer not in self._answers.get(cid, ANSWERS):  # a reply is words, never the bare id
            return False
        entry = self._waiting.pop(cid, None)
        if entry is None:
            return False
        if cid in self._status:
            self._status.discard(cid)
        else:
            self._last_closed = time.monotonic()
            self._ended(True)
        self._unclear.pop(cid, None)
        self._answers.pop(cid, None)
        loop, fut = entry

        def settle() -> None:
            if not fut.done():
                fut.set_result(answer)

        loop.call_soon_threadsafe(settle)
        return True

    def voice(self, cid: str, heard: str) -> str:
        """A spoken answer ("yes", "no" or "unclear", intent.yes_no): confirm,
        cancel, or "again" the first time it's unclear. Unclear never
        confirms: the second time it counts as Cancel. "stale" when nothing
        is waiting for this id."""
        if cid not in self._waiting:
            return "stale"
        if heard == "yes":
            return "confirm" if self.answer(cid, "confirm") else "stale"
        if heard == "unclear" and self._unclear.get(cid, 0) == 0:
            self._unclear[cid] = 1
            return "again"
        return "cancel" if self.answer(cid, "cancel") else "stale"

    def voice_stuck(self, cid: str, heard: str) -> str:
        """A spoken answer to the stuck card (intent.stuck_answer): did_it,
        skip or stop; unclear (a bare "no" too) asks once more, then leaves
        the step with the user (dismiss). Never stop unless "stop" was said."""
        if cid not in self._waiting:
            return "stale"
        if heard in ("did_it", "skip", "stop"):
            return heard if self.answer(cid, heard) else "stale"
        if self._unclear.get(cid, 0) == 0:
            self._unclear[cid] = 1
            return "again"
        return "dismiss" if self.answer(cid, "dismiss") else "stale"

    def voice_away(self, cid: str, heard: str) -> str:
        """A spoken "carry on" or "go back" (intent.away_answer) to the away
        card; unclear asks once more, then closes it (dismiss)."""
        if cid not in self._waiting:
            return "stale"
        if heard in ("carry_on", "go_back"):
            return heard if self.answer(cid, heard) else "stale"
        if self._unclear.get(cid, 0) == 0:
            self._unclear[cid] = 1
            return "again"
        return "dismiss" if self.answer(cid, "dismiss") else "stale"

    def voice_folder(self, cid: str, heard: str) -> str:
        """A spoken answer to the folder card (intent.folder_answer): allow_once,
        always or deny; unclear asks once more, then counts as Don't allow."""
        if cid not in self._waiting:
            return "stale"
        if heard in FOLDER_ANSWERS:
            return heard if self.answer(cid, heard) else "stale"
        if self._unclear.get(cid, 0) == 0:
            self._unclear[cid] = 1
            return "again"
        return "deny" if self.answer(cid, "deny") else "stale"

    def voice_offer(self, cid: str, heard: str) -> str:
        """A spoken yes or no (intent.yes_no) to the Guide-mode offer;
        unclear asks once more, then counts as no (dismiss)."""
        if cid not in self._waiting:
            return "stale"
        if heard in ("yes", "no"):
            return heard if self.answer(cid, heard) else "stale"
        if self._unclear.get(cid, 0) == 0:
            self._unclear[cid] = 1
            return "again"
        return "dismiss" if self.answer(cid, "dismiss") else "stale"

    async def wait(self, turn, cid: str, fut: asyncio.Future, timeout_s: float) -> str:
        """The card's answer: what the user picked, "timeout", or "stopped" (Esc / Stop ended the turn)."""
        from . import debug_trace

        deadline = time.monotonic() + timeout_s
        while not fut.done():
            if turn.cancel.is_set():
                debug_trace.card_answer(cid, "stopped")
                return "stopped"
            left = deadline - time.monotonic()
            if left <= 0:
                debug_trace.card_answer(cid, "timeout")
                return "timeout"
            await asyncio.wait({fut}, timeout=min(0.1, left))
        debug_trace.card_answer(cid, str(fut.result()))  # PR I: the card's full text and the user's answer
        return fut.result()


CONFIRMS = Confirms()


TRACED_WEB = "A web page named that, not you, so I didn't do it. Ask me again in your own words if you meant it."
TRACED_FILE = "A file's text asked for that, not you, so I didn't do it. Ask me again in your own words if you meant it."
BEYOND_WORDS = "That goes beyond what you asked, so I left it. Say it in your own words if you want it too."
NOT_HERE = "I can't do that from here."
NOT_IN_LOOK = "I can only look and point here. Ask me to copy or open it and I'll do that."


async def act(turn, host, action: Action, profile: str | None = None, confirmed: bool = False,
              perform=None) -> Result:
    """Every action, through the gate (_act below), and its done record on the turn (convlog: verb, target, result,
    source; memory only, written into the conversation log once at the end of the turn). An undo records nothing."""
    res = await _act(turn, host, action, profile, confirmed, perform)
    if not action.undoing:
        from . import convlog

        convlog.record(turn, action.kind, action.args, res.status, label=action.label,
                       source=action.source or ("user" if action.user_asked else "model"))
    return res


async def _act(turn, host, action: Action, profile: str | None = None, confirmed: bool = False,
               perform=None) -> Result:
    """Run one action for `profile` (the profile or shortcut acting). Records
    it in the trace with its tier. A tool not in that profile's list is
    refused (F16): traced, and the user told in one line. `confirmed`: the
    user already confirmed this same step (escalation's next way, phase 5),
    so a gate that asks doesn't ask twice; a refusal still refuses.
    `perform` (F237, UIX-Z): `await perform(turn, action, tier) -> Result` carries the action out instead of run(),
    for a lane that acts somewhere run() can't (the UI executor's web page). The gate, its cards, the approvals and
    the trace are the same; perform is called only when the gate passed or the user confirmed, and writes its own
    trace step."""
    who = profile or getattr(turn, "profile", "") or ""
    decision, tier = await check(turn, action, who)
    if decision.verdict == "refuse":
        s = turn.tr.step(action.kind, action.args, f"refused:{decision.row or 'not_in_profile'}", tier=tier)
        s["gate"] = {"row": decision.row, "verdict": decision.verdict}
        msg = {"traced_web": TRACED_WEB, "traced_file": TRACED_FILE, "beyond_words": BEYOND_WORDS}.get(
            decision.row, NOT_IN_LOOK if who == "look" else NOT_HERE)
        turn.emit({"type": "notice", "message": msg})
        return Result("refused", {"profile": who, "tier": tier})
    if action.kind == "click" and getattr(getattr(turn, "task", None), "loss_yes", None) is not None:
        turn.task.loss_yes = None  # one yes covers the next press at most (bug 68)
    if decision.asks and not confirmed:
        res = await ask(turn, host, action, decision, tier, perform=perform)
        res.detail.setdefault("tier", tier)
        return res
    res = await (perform(turn, action, tier) if perform is not None else run(turn, host, action, tier))
    s = turn.tr.rec["steps"][-1] if turn.tr.rec.get("steps") else None
    if s is not None and s.get("cmd") == action.kind:
        s["gate"] = {"row": decision.row, "verdict": decision.verdict}
        if decision.asks:
            s["gate"]["answer"] = "confirmed_earlier"
    res.detail.setdefault("tier", tier)
    return res


async def ask(turn, host, action: Action, decision, tier: str, perform=None) -> Result:
    """The gate asks: a confirm card on the overlay (the one-line summary,
    the source if any, Confirm and Cancel). Confirm runs the action once and
    records an Approval on the task; Cancel, Esc, Stop or CONFIRM_TIMEOUT_S
    with no answer run nothing, and nothing retries it."""
    always = _always_label(action, decision, tier)
    cid, fut = CONFIRMS.open(GRANT_ANSWERS) if always else CONFIRMS.open()
    s = turn.tr.step(action.kind, action.args, f"asked:{decision.row}", tier=tier)
    s["gate"] = {"row": decision.row, "verdict": decision.verdict, "source": decision.source or None}
    answer = "timeout"
    try:
        script = action.args.get("script")  # a Files script: the card shows all of it, and gives time to read it
        wait_s = SCRIPT_CONFIRM_S if script else CONFIRM_TIMEOUT_S
        turn.emit({"type": "confirm", "id": cid, "summary": decision.summary, "source": decision.source,
                   "note": action.args.get("note") or decision.note, "timeout_s": wait_s,
                   **({"always": always} if always else {}),
                   **({"script": script, "show_script": True} if script else {}),
                   **({"lines": list(action.args["lines"])} if action.args.get("lines") else {})})
        deadline = time.monotonic() + wait_s
        while not fut.done():
            if turn.cancel.is_set():
                answer = "stopped"  # Esc / Stop ended the turn
                break
            left = deadline - time.monotonic()
            if left <= 0:
                break
            await asyncio.wait({fut}, timeout=min(0.1, left))
        if fut.done():
            answer = fut.result()
    finally:
        CONFIRMS.close(cid)
    s["gate"]["answer"] = answer
    turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    if answer == "always_allow":
        _grant_setting(turn, action)
        answer = "confirm"
    if answer != "confirm":
        if answer != "stopped" and not getattr(turn, "files_one_cancel_line", False):  # F93: the engine says it once
            turn.emit({"type": "notice", "message": "Okay, I didn't do that." if answer == "cancel"
                       else "No answer, so I didn't do that."})
        return Result("declined", {"row": decision.row, "answer": answer})
    _approve(turn, action, decision)
    action.said_yes = True
    res = await (perform(turn, action, tier) if perform is not None else run(turn, host, action, tier))
    res.detail["confirmed"] = True
    if action.loss and action.loss[0] and getattr(turn, "task", None) is not None:
        from . import losses

        turn.task.loss_yes = losses.yes_to(action.loss[0], decision.summary, action.label, " ".join(
            _user_words(turn, turn.task)), action.loss[1])
    return res


def _always_label(action: Action, decision, tier: str) -> str:
    """Phase 7.2 (h): a setting the user's words didn't name may be allowed
    for good ("Always allow dark mode"); never anything traced or irreversible."""
    if action.kind != "setting" or decision.row != "out_of_scope" or tier == IRREVERSIBLE:
        return ""
    from .platform import recipes

    r = recipes.RECIPES.get(str(action.args.get("name") or ""))
    return f"Always allow {r.label}" if r else ""


def _grant_setting(turn, action: Action) -> None:
    from . import grants
    from .tasks import Approval

    g = grants.add_setting(str(action.args.get("name") or ""))
    s = turn.tr.step("grant", {}, "added")
    s["grant"] = {"kind": g.kind}
    rec = getattr(turn, "task", None)
    if rec is not None:
        rec.approve(Approval("grant", g.kind, "user"))


def _approve(turn, action: Action, decision) -> None:
    """The user's yes, as an Approval on the task; an out-of-scope yes also
    widens the scope by that one rule (the only way the scope grows)."""
    from . import gate
    from .tasks import Approval, ScopeRule

    rec = getattr(turn, "task", None)
    if rec is None:
        return
    app = str((action.control or {}).get("app") or rec.app or "")
    pairs = gate.targets(action.kind, action.args, app)
    target = ", ".join(t for _, t in pairs if t)[:120] or decision.summary[:120]
    source = decision.source or ("user" if action.user_asked else "model")
    approval = Approval(pairs[0][0] if pairs else action.kind, target, source)
    if decision.row in ("traced", "out_of_scope"):
        for a, t in pairs:
            on = f"email to {t}" if a == "send" else (gate.scope_mod.domain_of(t) if a == "open" else t)
            rec.widen_scope(ScopeRule(a, on), approval)
            approval = None
            break
    if approval is not None:
        rec.approve(approval)


def _keep_undo(turn, kind: str, args: dict, what: str, action: Action) -> None:
    """Record how to take back an action that just ran (in memory only)."""
    from . import session
    from .tasks import Undo

    if action.undoing:
        return
    rec = getattr(turn, "task", None)
    session.STATE.tasks.push_undo(Undo(kind, args, what, task_id=getattr(rec, "id", "") or "",
                                       label=action.label, control=action.control,
                                       turn=str(getattr(turn, "turn_id", "") or "")))
    turn.emit({"type": "undo_ready", "what": what})  # the overlay's last-action line offers Undo


async def run(turn, host, action: Action, tier: str) -> Result:
    """Run one action the gate passed. A reversible action with an undo
    (copy, set_value) first reads what's there, and keeps it to restore."""
    if action.kind == "set_value" and await _secure(host, action):
        # Phase 5 (e): Oculiz never types into a secure field.
        turn.tr.step("set_value", {} if action.undoing else action.args, "refused:secure_field", tier=tier)
        return Result("refused", {"reason": "secure_field"})
    if action.undoing:
        return await _run_undo(turn, host, action, tier)
    if action.kind in ("click", "set_value") and (action.way in ("press", "keyboard")
                                                  or (action.way == "click" and action.kind == "set_value")):
        res = await _by_way(turn, host, action)
        if res.status == "not_attempted":
            return res  # nothing happened: only escalation's "attempt" step records it
        a = {"x": action.args.get("x"), "y": action.args.get("y")}
        if action.kind == "set_value":
            a["value"] = action.args.get("value", "")
        s = turn.tr.step(action.kind, a, res.status, tier=tier, path=res.detail.get("path", ""))
        s["way"] = action.way
        return res
    if action.kind == "copy":
        old = await asyncio.to_thread(host.read_clipboard) if hasattr(host, "read_clipboard") else None
        ok = await asyncio.to_thread(host.set_clipboard, action.args["text"])
        turn.emit({"type": "notice", "message": "Copied to your clipboard" if ok else "Couldn't copy that"})
        res = Result("ok" if ok else "failed")
        turn.tr.step("copy", action.args, "copied" if ok else "failed", tier=tier)
        if ok and old is not None:
            _keep_undo(turn, "copy", {"text": old}, "the copy", action)
    elif action.kind == "open_url":
        from . import tab_reuse

        url = action.args["url"]
        # F2: a tab already showing this page comes to the front instead of a second identical tab (the whole task)
        if await asyncio.to_thread(tab_reuse.reuse, url):
            turn.emit({"type": "notice", "message": "Switched to the tab that already shows it"})
            res = Result("ok", {"reused": True})
            turn.tr.step("open_url", action.args, "reused_tab", tier=tier)
        else:
            await asyncio.to_thread(host.open_url, url)
            tab_reuse.note_opened(url)
            turn.emit({"type": "notice", "message": "Opened in your browser"})
            res = Result("ok")
            turn.tr.step("open_url", action.args, "opened", tier=tier)
    elif action.kind == "handoff":
        try:
            job = await host.start_job(action.args["task"], action.args.get("title") or "")
            turn.emit({"type": "handoff", "job": job["id"], "title": job["title"]})
            res = Result("ok", {"job": job["id"]})
            turn.tr.step("handoff", action.args, f"job:{job['id']}", tier=tier)
        except Exception as e:  # agents unavailable (no key, etc.)
            turn.emit({"type": "notice", "message": f"Couldn't start that job: {e}"})
            res = Result("failed")
            turn.tr.step("handoff", action.args, "failed", tier=tier)
    elif action.kind == "set_value":
        a = action.args
        old = await asyncio.to_thread(host.value_at, a["x"], a["y"]) if hasattr(host, "value_at") else None
        ok = await asyncio.to_thread(host.set_value_at, a["x"], a["y"], a.get("value", ""))
        res = Result("ok" if ok else "failed")
        turn.tr.step("set_value", a, "typed" if ok else "failed", tier=tier)
        if ok and old is not None:
            from . import gate

            what = f"typing in {gate.quoted(action.label, 40)}" if action.label else "the typing"
            _keep_undo(turn, "set_value", {"x": a["x"], "y": a["y"], "value": old}, what, action)
    elif action.kind in FILE_KINDS:
        res = await _files(turn, action, tier)
    elif action.kind in TERM_KINDS:
        res = await _terminal(turn, action, tier)
    elif action.kind == "open_app" and _app_launch(action):
        # F233 (UIX-Z): the desktop driver's open_app is the terminal's own app launch (terminal/tiers.launch ->
        # run.expand), run by platform/apps.launch through platform/proc.py (F119). Only that one step: anything else
        # an open_app carries is refused below, so the autopilot profile gets no terminal tool.
        res = await _terminal(turn, action, tier)
    elif action.kind in AUTOPILOT_KINDS:  # a Driver's (autopilot/loop.py); never run by the shell or the overlay
        res = Result("refused", {"reason": "driver_only"})
        turn.tr.step(action.kind, {}, "refused:driver_only", tier=tier)
    elif action.kind == "setting":
        res = await _setting(turn, action, tier)
    elif action.kind == "media_play":
        res = await _media_play(turn, action, tier)
    elif action.kind == "app_read":
        from . import connected

        res = await connected.run_read(turn, action, tier)
    elif action.kind == "app_play":
        from . import connected

        res = await connected.run_play(turn, action, tier)
    elif action.kind == "click":
        res = await _click(turn, host, action)
        s = turn.tr.step("click", {"x": action.args["x"], "y": action.args["y"]}, res.status, tier=tier,
                         path=res.detail.get("path", ""))
        if action.way:
            s["way"] = action.way
    else:
        raise ValueError(action.kind)
    return res


def _app_launch(action: Action) -> bool:
    """An open_app carrying exactly an expanded app launch: a read-tier "launch" step by name, nothing else."""
    step = action.args.get("_step")
    return (step is not None and action.args.get("_rc") is not None and getattr(step, "op", "") == "launch"
            and getattr(step, "verb", "") == "launch_app" and getattr(step, "tier", None) == 1
            and not getattr(step, "change", True))


def _file_counts(kind: str, out) -> dict:
    """What a Files step's trace keeps: counts and kinds, never names or contents."""
    from .platform import files as files_mod

    if kind in ("list", "search"):
        return {"count": out.get("total", 0), "kinds": dict(out.get("counts") or {}), "truncated": out.get("truncated")}
    if kind == "stat":
        return {"count": 1, "kinds": {out.get("kind", "other"): 1}}
    if kind == "size":
        return {"count": out.get("files", 0)}
    if kind == "read_text":
        return {"count": 1, "chars": len(out)}
    if kind == "empty_trash":
        return {"count": out.get("count", 0)}
    if kind == "write_text":
        return {"count": 1, "backup": bool(out.get("backup"))}
    path = out.get("to") or out.get("path") or ""
    return {"count": 1, "kinds": {files_mod.kind_of(os.path.basename(path), os.path.isdir(path)): 1}}


async def _files(turn, action: Action, tier: str) -> Result:
    """One Files operation (platform/files.py), checked again right before it
    runs. A change adds its journal record (the undo, step e) to the turn."""
    from .platform import files as files_mod

    a, kind = action.args, action.kind
    task_id = getattr(getattr(turn, "task", None), "id", "") or ""
    calls = {
        "list": lambda: files_mod.list_dir(a["folder"], task_id, **{k: v for k, v in a.items() if k != "folder"}),
        "size": lambda: files_mod.size(a["path"], task_id),
        "stat": lambda: files_mod.stat(a["path"], task_id),
        "search": lambda: files_mod.search(a["folder"], task_id, **{k: v for k, v in a.items() if k != "folder"}),
        "read_text": lambda: files_mod.read_text(a["path"], task_id),
        "move": lambda: files_mod.move(a["src"], a["dst"], task_id),
        "rename": lambda: files_mod.rename(a["src"], a["new_name"], task_id),
        "copy_file": lambda: files_mod.copy(a["src"], a["dst"], task_id),
        "make_folder": lambda: files_mod.make_folder(a["path"], task_id),
        "trash": lambda: files_mod.trash(a["path"], task_id),
        "write_text": lambda: files_mod.write_text(a["path"], a.get("text", ""), task_id),
        "empty_trash": lambda: files_mod.empty_trash(a.get("task_id", "")),
    }
    try:
        out = await asyncio.to_thread(calls[kind])
    except files_mod.FilesError as e:
        s = turn.tr.step(kind, {}, f"{'refused' if e.code == 'refused' else 'failed'}:{e.code}", tier=tier)
        s["files"] = {"count": 0}
        return Result("refused" if e.code == "refused" else "failed",
                      {"code": e.code, "message": e.message, "folder": e.folder})
    except (KeyError, TypeError) as e:
        turn.tr.step(kind, {}, "failed:invalid", tier=tier)
        return Result("failed", {"code": "invalid", "message": f"That command was missing something ({e})."})
    s = turn.tr.step(kind, {}, "ok", tier=tier)
    s["files"] = _file_counts(kind, out)
    if kind in FILE_CHANGES and kind != "empty_trash":
        journal = getattr(turn, "files_journal", None)
        if journal is None:
            journal = []
            turn.files_journal = journal
        journal.append(out)
    return Result("ok", {"data": out})


async def _terminal(turn, action: Action, tier: str) -> Result:
    """Phase 8: one expanded step (terminal/run.py) run by its platform function, checked again right
    before. The trace keeps its operation and counts, never paths or names. A change adds its journal
    record (the undo) to the turn."""
    from .platform import files as files_mod
    from .terminal import run as run_mod

    step, rc = action.args["_step"], action.args["_rc"]
    if step.op == "power" and not await _countdown(turn, step.args["action"]):
        turn.tr.step(action.kind, {}, "cancelled:countdown", tier=tier)
        return Result("cancelled", {"code": "stopped", "message": "Cancelled, so nothing happened."})
    card = _progress(turn, step, rc) if step.op in run_mod.LONG_OPS else ""
    stoppable = not step.change and not card and step.op != "power"
    t0 = time.monotonic()
    try:
        if stoppable:
            out = await _stoppable_read(turn, step, rc)
        else:
            out = await asyncio.to_thread(run_mod.do, step, rc)
    except files_mod.FilesError as e:
        status = {"refused": "refused", "stopped": "cancelled"}.get(e.code, "failed")
        s = turn.tr.step(action.kind, {}, f"{status}:{e.code}", tier=tier)
        s["files"] = {"op": step.op, "count": 0, **({"ms": round((time.monotonic() - t0) * 1000)} if stoppable else {})}
        return Result(status, {"code": e.code, "message": e.message, "folder": e.folder})
    finally:
        if card:
            rc.progress = rc.cancel = None
            turn.emit({"type": "progress_end", "id": card})
    s = turn.tr.step(action.kind, {}, "ok", tier=tier)
    s["files"] = {"op": step.op, "count": (out or {}).get("total", 1) if isinstance(out, dict) else 1}
    if stoppable:  # F102: how long the read took and whether it was cut short (never a path)
        s["files"]["ms"] = round((time.monotonic() - t0) * 1000)
        s["files"]["partial"] = (out.get("partial") or "") if isinstance(out, dict) else ""
        if isinstance(out, dict) and out.get("unreadable"):
            s["files"]["unreadable"] = int(out["unreadable"])
    if isinstance(out, dict) and out.get("op") not in (None, "none", "empty_trash") and step.change:
        journal = getattr(turn, "files_journal", None)
        if journal is None:
            journal = []
            turn.files_journal = journal
        journal.append(out)
    return Result("ok", {"data": out})


READ_POLL_S = 0.05
STOP_GRACE_S = 0.3  # F102: after Stop or the deadline, how long a read gets to hand back what it had


async def _stoppable_read(turn, step, rc):
    """F102: a read (a walk, a search, the disk report) in a worker thread, with its own Stop event and the
    command's deadline (walk.Limits on rc.limits). Waits for whichever comes first: the read ends, the user stops, or
    the deadline passes. The walk sees Stop or the deadline at its next folder and returns what it had ("partial");
    a read that doesn't hand back in STOP_GRACE_S is left behind with a "stopped"/"timed_out" error. However this
    ends (the turn's task cancelled too), the walk's Stop is set, so no walk outlives its turn."""
    from .platform import walk
    from .platform.files import FilesError
    from .terminal import run as run_mod

    lim = walk.Limits(stop=threading.Event(), deadline=getattr(rc, "deadline", None))
    rc.limits = lim
    task = asyncio.ensure_future(asyncio.to_thread(run_mod.do, step, rc))
    feed = getattr(rc, "feed", None)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=READ_POLL_S)
            if done:
                return task.result()
            if feed is not None:
                feed.tick()
            why = "stop" if turn.cancel.is_set() else "time" if lim.hit() == "time" else ""
            if why:
                if why == "stop":
                    lim.stop.set()
                done, _ = await asyncio.wait({task}, timeout=STOP_GRACE_S)
                if done:
                    return task.result()
                lim.stop.set()
                if why == "stop":
                    raise FilesError("stopped", "Stopped. Nothing changed.")
                raise FilesError("timed_out", "That was taking too long, so I stopped.")
    finally:
        if not task.done():
            lim.stop.set()
        rc.limits = None


COUNTDOWN_S = 10
COUNTDOWN_TICK_S = 1.0
_COUNTING = {"sleep": "Going to sleep", "restart": "Restarting", "shut_down": "Shutting down",
             "sign_out": "Signing out"}


async def _countdown(turn, action: str) -> bool:
    """P6: ten seconds, with Cancel, between the card's Confirm and a power action. True only if they ran out.
    It lives in this turn alone: a restart of the backend or a closed overlay ends it, and nothing happens."""
    pid = uuid.uuid4().hex[:8]
    try:
        for left in range(COUNTDOWN_S, 0, -1):
            if turn.cancel.is_set():
                return False
            turn.emit({"type": "progress", "id": pid, "stop_label": "Cancel", "n": 1, "of": 1, "step": "",
                       "title": f"{_COUNTING[action]} in {left} second{'' if left == 1 else 's'}"})
            await asyncio.sleep(COUNTDOWN_TICK_S)
        return not turn.cancel.is_set()
    finally:
        turn.emit({"type": "progress_end", "id": pid})


def _progress(turn, step, rc) -> str:
    """F84: the progress card for a long step: what is running, which step, and Stop. Returns its id."""
    from .terminal import facts

    pid = uuid.uuid4().hex[:8]
    rc.n += 1
    title, n, of = facts.progress_title(step), rc.n, max(rc.of, rc.n)

    def progress(text: str) -> None:
        turn.emit({"type": "progress", "id": pid, "title": title, "step": str(text)[:120], "n": n, "of": of})

    rc.progress, rc.cancel = progress, turn.cancel
    progress("Starting…")
    return pid


async def _setting(turn, action: Action, tier: str) -> Result:
    """One settings recipe: read the value, write the new one, keep the old
    one for "undo that". The trace keeps the recipe's name only."""
    from .platform import recipes

    a = action.args
    name = str(a.get("name") or "")
    try:
        out = await asyncio.to_thread(recipes.apply, name, str(a.get("value") or ""))
    except recipes.RecipeError as e:
        s = turn.tr.step("setting", {}, f"failed:{e.code}", tier=tier)
        s["setting"] = name
        return Result("failed", {"code": e.code, "message": e.message})
    s = turn.tr.step("setting", {}, "unchanged" if out["unchanged"] else "ok", tier=tier)
    s["setting"] = name
    if not out["unchanged"] and name != "lock_screen":  # nothing can unlock it
        label = recipes.RECIPES[name].label
        _keep_undo(turn, "setting", {"name": name, "value": out["old"]}, label, action)
    return Result("ok", {"data": out})


async def _media_play(turn, action: Action, tier: str) -> Result:
    """PR D1: the play key for the app the user's words named (Spotify only). Undo: pause."""
    from .platform import media
    from .platform.opener import os_kind

    app = str(action.args.get("app") or "").lower()
    ok = app == "spotify" and await asyncio.to_thread(media.spotify_play, os_kind())
    s = turn.tr.step("media_play", {}, "ok" if ok else "failed", tier=tier)
    s["app"] = app
    if ok:
        _keep_undo(turn, "media_play", {"app": app}, "playing in Spotify", action)
    return Result("ok" if ok else "failed")


async def _secure(host, action: Action) -> bool:
    if (action.control or {}).get("password"):
        return True
    a, probe = action.args, getattr(host, "secure_at", None)
    if probe is None or "x" not in a or "y" not in a:
        return False
    return bool(await asyncio.to_thread(probe, a["x"], a["y"]))


async def _run_undo(turn, host, action: Action, tier: str) -> Result:
    """"Undo that": restore the old clipboard or field value. Its arguments
    (the old value) never reach the trace: the step has no arguments."""
    a = action.args
    if action.kind == "copy":
        ok = await asyncio.to_thread(host.set_clipboard, a.get("text", ""))
    elif action.kind == "set_value":
        ok = await asyncio.to_thread(host.set_value_at, a["x"], a["y"], a.get("value", ""))
    elif action.kind == "setting":
        from .platform import recipes

        try:
            await asyncio.to_thread(recipes.restore, a["name"], a["value"])
            ok = True
        except recipes.RecipeError:
            ok = False
        s = turn.tr.step("setting", {}, "undone" if ok else "failed", tier=tier)
        s["undo"], s["setting"] = True, a["name"]
        return Result("ok" if ok else "failed")
    elif action.kind == "key":
        # PR G: a reversible key combination's undo (cmd+w -> cmd+shift+t), to the same app, through the shell
        try:
            ok = bool(await asyncio.to_thread(host.input, "browser", what="key", key=str(a.get("key") or ""),
                                              pid=int(a.get("pid") or 0)))
        except Exception:
            ok = False
        s = turn.tr.step("key", {}, "undone" if ok else "failed", tier=tier)
        s["undo"], s["key"] = True, str(a.get("key") or "")
        return Result("ok" if ok else "failed")
    elif action.kind == "media_play":
        from .platform import media
        from .platform.opener import os_kind

        ok = await asyncio.to_thread(media.spotify_pause, os_kind())
        s = turn.tr.step("media_play", {}, "undone" if ok else "failed", tier=tier)
        s["undo"], s["app"] = True, str(a.get("app") or "")
        return Result("ok" if ok else "failed")
    elif action.kind == "app_play":
        from . import connected

        return await connected.undo_play(turn, action, tier)
    elif action.kind == "office_undo":
        from .platform import office_live

        how = await asyncio.to_thread(office_live.undo, str(a.get("id") or ""))
        ok = how != "none"
        s = turn.tr.step(action.kind, {}, "undone" if ok else "failed", tier=tier)
        s["undo"] = True
        return Result("ok" if ok else "failed", {"part": how == "part"})
    elif action.kind == "files_undo":
        from .platform import files as files_mod

        out = await asyncio.to_thread(files_mod.undo, a.get("journal") or [], a.get("task_id", ""))
        ok = out["restored"] > 0 or out["skipped"] == 0
        from .terminal import journal as journal_mod

        journal_mod.forget(a.get("task_id", ""))  # F80: taken back (what changed since stays as it is)
        s = turn.tr.step(action.kind, {}, "undone" if ok else "failed", tier=tier)
        s["undo"] = True
        s["files"] = {"count": out["restored"], "skipped": out["skipped"]}
        return Result("ok" if ok else "failed", dict(out))
    else:
        raise ValueError(f"no undo for {action.kind}")
    s = turn.tr.step(action.kind, {}, "undone" if ok else "failed", tier=tier)
    s["undo"] = True
    return Result("ok" if ok else "failed")


async def _click(turn, host, action: Action) -> Result:
    """The shell clicks (socket); without the socket, the overlay. Once, never again."""
    from .platform.base import NoShell

    try:
        ok = await asyncio.to_thread(host.input, "click", x=action.args["x"], y=action.args["y"])
        return Result("ok" if ok else "failed", {"path": "socket", "sent": bool(ok)})  # the shell refused: nothing sent
    except NoShell:
        pass  # nothing was sent: the overlay carries it
    res = await _click_by_overlay(turn, action)
    res.detail["path"] = "overlay"
    if res.status == "failed":
        res.detail["sent"] = False  # the overlay reported it couldn't click
    return res


def _is_target(focused: dict | None, control: dict | None) -> bool:
    """Fix 1: keyboard focus is on the step's control (same name and kind,
    the same box give or take), so a key can only reach the target."""
    from .platform.shared import iou

    if not focused or not control or not focused.get("rect") or not control.get("rect"):
        return False
    if str(focused.get("name") or "") != str(control.get("name") or ""):
        return False
    if focused.get("kind") and control.get("kind") and focused["kind"] != control["kind"]:
        return False
    return iou(tuple(focused["rect"]), tuple(control["rect"])) >= 0.6


SPACE_KINDS = ("button", "checkbox", "radio", "toggle", "switch", "tab")


async def _by_way(turn, host, action: Action) -> Result:
    """Escalation's other ways (phase 5). press: the accessibility press (or
    set_value for a field). keyboard: focus the control, then Space or Return
    (a click) or type (a field). click, for a field: click into it, then
    type. Before any key or typing, focus must be on the target (fix 1), or
    nothing is sent. not_attempted: refused before acting (fix 2)."""
    from .platform.base import NoShell, NotAttempted, Unsure

    c = action.control or {}
    value = str(action.args.get("value", ""))
    try:
        if action.way == "press":
            if action.kind == "click":
                ok = await asyncio.to_thread(host.perform, c, "press")
            else:
                ok = await asyncio.to_thread(host.perform, c, "set_value", value)
            return Result("ok" if ok else "failed", {"path": "accessibility", "sent": True})
        if action.way == "click":  # a field: click into it, then type
            if not await asyncio.to_thread(host.input, "click", x=action.args["x"], y=action.args["y"]):
                return Result("not_attempted", {"reason": "click", "path": "socket"})
        else:
            await asyncio.to_thread(host.perform, c, "focus")
        await asyncio.sleep(0.05)
        f = await asyncio.to_thread(host.focused)
        if not _is_target(f, c):
            return Result("not_attempted", {"reason": "focus", "path": "socket"})  # fix 1: nothing is sent
        if action.kind == "set_value" and (f or {}).get("password"):
            return Result("not_attempted", {"reason": "secure_field"})  # (e) never type into a secure field
        if action.kind == "click" and c.get("kind") == "edit":
            return Result("ok", {"path": "accessibility", "sent": True})  # the cursor is in it: no key is pressed
        if action.kind == "click":
            key = "space" if c.get("kind") in SPACE_KINDS else "return"
            ok = await asyncio.to_thread(host.input, "key", key=key)
        else:
            if not value or c.get("password"):
                return Result("not_attempted", {"reason": "secure_field" if c.get("password") else "empty"})
            ok = await asyncio.to_thread(host.input, "type", text=value)
        return Result("ok" if ok else "not_attempted", {"path": "socket", "sent": bool(ok)})
    except NotAttempted as e:
        return Result("not_attempted", {"reason": str(e)[:40]})
    except Unsure:
        return Result("unknown", {"path": "accessibility", "sent": True})
    except NoShell:
        return Result("not_attempted", {"reason": "no_shell"})


async def _click_by_overlay(turn, action: Action) -> Result:
    """Ask the overlay to click, then wait for its report: once, never again."""
    iid, fut = INPUTS.open()
    try:
        turn.emit({"type": "input", "id": iid, "action": "click", "x": action.args["x"], "y": action.args["y"]})
        deadline = time.monotonic() + INPUT_TIMEOUT_S
        while not fut.done():
            if turn.cancel.is_set():
                return Result("cancelled")  # Esc / Stop: the user ended it
            left = deadline - time.monotonic()
            if left <= 0:
                return Result("timeout")
            await asyncio.wait({fut}, timeout=min(0.1, left))
        return fut.result()
    finally:
        INPUTS.close(iid)
