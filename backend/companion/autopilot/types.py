"""The shared types of the UI executor (docs/ui-executor-design.md, "Types").

Every session (UIX-A to UIX-Z) builds on these. Only UIX-0 changes this file; a session that needs a change asks.
Plain data only: nothing here touches the OS, a browser or a model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Optional, Protocol, runtime_checkable

# ---------------------------------------------------------------------------------------------------------------
# Reserved names (UIX-0). Nothing reads them yet.

# The setting that turns Autopilot on. Off by default, and only a click in Settings may turn it on (UIX-A adds that
# row through a click-only route). It is deliberately NOT in backend/settings.py's _DEFAULTS yet, so the generic
# settings save refuses it and nothing can turn it on before that row exists; a missing key reads as off.
SETTING_KEY = "autopilot_enabled"
SETTING_DEFAULT = False

# The profile name. Registered in profiles.RESERVED (so no other profile takes it) but not in profiles.PROFILES, so
# no router rule or fallback label can reach it until UIX-A/UIX-Z wire it in.
PROFILE_NAME = "autopilot"

# Trace: one `autopilot` step per command, with exactly these fields (plus the trace's usual ones). `command` is the
# redacted command (kind, ref, the length of any text, a URL's host only); `tier` is the Tier's lowercase name
# (read, change, ask, never); `model_called` is True when Decide called a model for this step (False for a recipe
# or a code-built step); `tokens` and `cost` as the trace already reports them (cost null when unknown); `ms` the
# step's wall time.
TRACE_STEP_KIND = "autopilot"
TRACE_STEP_FIELDS = ("command", "tier", "model_called", "tokens", "cost", "ms")


# ---------------------------------------------------------------------------------------------------------------
# Enums


class Tier(IntEnum):
    """What a command may do, decided by code (Check), never by the model."""
    READ = 1  # runs
    CHANGE = 2  # runs, with undo where there is one, and is logged in "What Oculiz did"
    ASK = 3  # asks first, on a card worded by code
    NEVER = 4  # never runs; handed to the user


class Lane(str, Enum):
    WEB = "web"  # Oculiz's own browser window (UIX-B)
    DESKTOP = "desktop"  # a desktop app through the platform layer (UIX-D)


class CommandKind(str, Enum):
    """The whole command language. The model returns exactly one of these per Decide call."""
    CLICK = "click"  # click @ref
    # H0 (Chetan, 15 Dec 2026): a click at a point of THIS turn's screenshot, in logical points, when the
    # Accessibility tree gives no usable control. It names what it clicks (the label, 1-40 characters): Check judges
    # it by that name like any click (buy, pay, delete, sign-in), and the Driver checks the name of what is really at
    # the point. Only on the app in front, never on a secure field or a sensitive region, checked by Verify; a point
    # is never saved or reused.
    CLICK_AT = "click_at"  # click_at x,y "label"
    TYPE = "type"  # type @ref "text" | type "text" (where the cursor is, after a click there)
    SELECT = "select"  # select @ref "option"
    KEY = "key"  # key "Enter"
    SCROLL = "scroll"  # scroll up|down
    OPEN_URL = "open_url"  # open url "…"
    OPEN_APP = "open_app"  # open app "…"
    WAIT_FOR = "wait_for"  # wait_for "…"
    BACK = "back"  # back
    SAY = "say"  # say "…"
    ASK = "ask"  # ask "question" with choices
    DONE = "done"  # done "summary"
    # Freefall parity (engine/freefall-parity, 17 Dec 2026; the user's OK to change this contract file). Pointer
    # commands on a point of THIS turn's screenshot (logical points), each naming what it acts on, judged by Check like
    # click_at, and refused by every Driver that can't do them (not_supported). Drive mode only: Background never moves
    # the pointer (engine/safety.base_rules).
    DRAG = "drag"  # drag X1,Y1 X2,Y2 "label": press at the first point, move, let go at the second
    HOVER = "hover"  # hover X,Y "label": move the pointer there and rest (a tooltip, a menu that opens on hover)
    # Guide ink (the overlay draws; nothing is clicked): handled by the engine's loop like say, in every mode.
    POINT = "point"  # point X,Y "label" | point @N "label"
    CIRCLE = "circle"  # circle X,Y R
    ARROW = "arrow"  # arrow X1,Y1 X2,Y2
    HIGHLIGHT = "highlight"  # highlight X,Y W,H | highlight @N
    CLEAR = "clear"  # clear: the ink goes


# The fields each kind must carry (the translator, UIX-A, refuses a command missing one with errors.MISSING_ARGUMENT).
REQUIRES: dict[CommandKind, tuple[str, ...]] = {
    CommandKind.CLICK: ("ref",),
    CommandKind.CLICK_AT: ("x", "y", "text"),  # text: the label of what it clicks
    CommandKind.TYPE: ("text",),  # ref: the box; without one, where the cursor is (the Driver checks what has it)
    CommandKind.SELECT: ("ref", "text"),
    CommandKind.KEY: ("key",),
    CommandKind.SCROLL: ("direction",),
    CommandKind.OPEN_URL: ("url",),
    CommandKind.OPEN_APP: ("app",),
    CommandKind.WAIT_FOR: ("text",),
    CommandKind.BACK: (),
    CommandKind.SAY: ("text",),
    CommandKind.ASK: ("text", "choices"),
    CommandKind.DONE: ("text",),
    CommandKind.DRAG: ("x", "y", "x2", "y2", "text"),
    CommandKind.HOVER: ("x", "y", "text"),
    CommandKind.POINT: ("text",),  # and x,y or ref (the translator checks one of them is there)
    CommandKind.CIRCLE: ("x", "y", "r"),
    CommandKind.ARROW: ("x", "y", "x2", "y2"),
    CommandKind.HIGHLIGHT: (),  # x,y,w,h or ref (the translator checks)
    CommandKind.CLEAR: (),
}

# Kinds a Driver carries out. SAY, ASK and DONE are the loop's own (speech, a card, the end of the task) and never
# reach Driver.act.
DRIVER_KINDS = frozenset({CommandKind.CLICK, CommandKind.CLICK_AT, CommandKind.TYPE, CommandKind.SELECT,
                          CommandKind.KEY, CommandKind.SCROLL, CommandKind.OPEN_URL, CommandKind.OPEN_APP,
                          CommandKind.WAIT_FOR, CommandKind.BACK, CommandKind.DRAG, CommandKind.HOVER})
# Freefall parity: commands that move the real pointer (Drive mode only). A click (by ref or at a point) with another
# button, more than one press or a held modifier is one too (Command.pointer()).
POINTER_ONLY_KINDS = frozenset({CommandKind.CLICK_AT, CommandKind.DRAG, CommandKind.HOVER})
# Guide ink: drawn on the overlay by the loop; never reaches a Driver, acts on nothing.
INK_KINDS = frozenset({CommandKind.POINT, CommandKind.CIRCLE, CommandKind.ARROW, CommandKind.HIGHLIGHT,
                       CommandKind.CLEAR})
BUTTONS = ("left", "right", "middle")
MODIFIERS = ("shift", "ctrl", "alt", "cmd")  # held while clicking or dragging; cmd is ctrl on Windows
MAX_CLICKS = 3
MAX_SCROLL = 20  # notches a scroll may move at once

DIRECTIONS = ("up", "down", "left", "right")
# The keys `key` may press. Anything else is refused (errors.BAD_ARGUMENT).
# Fix 5 (Chetan, 15 Dec 2026): single letters a-z and digits 0-9 too (a site's own shortcuts: YouTube's "f", "k").
# A letter, digit or Space goes only when the focused element isn't a text field, never a secure one (each Driver).
CHAR_KEYS = tuple("abcdefghijklmnopqrstuvwxyz0123456789")
# PR G (Chetan, 15 Dec 2026): the combinations Oculiz knows, each with its tier. Bug 106 (contract change, Chetan, 25 Dec
# 2026): this is no longer the list of what may be pressed. Any other real combination is pressed too (platform/base.
# is_combo), after a check that it doesn't send, submit, order, pay or end a call (keys.unfamiliar). Names are the Mac's ("cmd"); on Windows cmd is ctrl and a few have their own (the shell maps them).
#   safe        runs (through act() and the gate, like any key)
#   reversible  runs, with an undo (cmd+w: cmd+shift+t reopens the tab)
#   asks        a code-written card first, every time
# Never: force quit, lock, log out (base.users_own): refused (errors.BAD_ARGUMENT).
COMBO_SAFE, COMBO_REVERSIBLE, COMBO_ASKS = "safe", "reversible", "asks"
KEY_COMBOS: dict = {
    "cmd+t": COMBO_SAFE, "cmd+n": COMBO_SAFE, "cmd+f": COMBO_SAFE, "cmd+a": COMBO_SAFE, "cmd+r": COMBO_SAFE, "cmd+l": COMBO_SAFE, "cmd+[": COMBO_SAFE,
    "cmd+]": COMBO_SAFE, "ctrl+tab": COMBO_SAFE, "ctrl+shift+tab": COMBO_SAFE, "cmd+c": COMBO_SAFE, "cmd+z": COMBO_SAFE,
    **{f"cmd+{n}": COMBO_SAFE for n in range(1, 10)},
    "cmd+w": COMBO_REVERSIBLE, "cmd+v": COMBO_REVERSIBLE, "cmd+x": COMBO_REVERSIBLE,
    "cmd+q": COMBO_ASKS, "cmd+delete": COMBO_ASKS, "cmd+shift+delete": COMBO_ASKS, "cmd+s": COMBO_ASKS,
    "cmd+p": COMBO_ASKS,
    # Freefall parity: zoom in, zoom out, actual size
    "cmd+=": COMBO_SAFE, "cmd+-": COMBO_SAFE, "cmd+0": COMBO_SAFE,
    # Editing (the user, 18 Dec 2026: "copy, paste, backspace, delete, etc"): redo, bold, italic, underline, the field
    # before, and selecting: by a letter or line, to the line's start or end, a word (alt+shift+left/right: ctrl+shift
    # on Windows), to the start or end of everything.
    "cmd+shift+t": COMBO_SAFE,  # cmd+w's undo: a closed tab comes back
    "shift+enter": COMBO_SAFE,  # a new line where Enter would send
    **{k: COMBO_SAFE for k in ("cmd+shift+z", "cmd+b", "cmd+i", "cmd+u", "shift+tab",
                               "shift+left", "shift+right", "shift+up", "shift+down", "shift+home", "shift+end",
                               "alt+shift+left", "alt+shift+right", "cmd+home", "cmd+end", "cmd+shift+home",
                               "cmd+shift+end")},
}
# A reversible combination's undo (a combination itself)
COMBO_UNDO = {"cmd+w": "cmd+shift+t", "cmd+v": "cmd+z", "cmd+x": "cmd+z"}
# Jarvis (17 Dec 2026): the media and volume keys. They work on whatever is playing (the Spotify app, a browser
# player, YouTube, any music or video app): play/pause, next, previous, louder, softer, mute.
MEDIA_KEYS = ("MediaPlayPause", "MediaNextTrack", "MediaPreviousTrack", "VolumeUp", "VolumeDown", "VolumeMute")
KEYS = ("Enter", "Tab", "Escape", "Space", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
        "PageUp", "PageDown", "Home", "End") + CHAR_KEYS + tuple(KEY_COMBOS) + MEDIA_KEYS


class Source(str, Enum):
    """Where the idea for a command, or a typed value, came from."""
    USER = "user"  # the user's own words or a card they answered
    SCREEN = "screen"  # text read off a desktop app's screen
    PAGE = "page"  # text read off a web page
    PROFILE = "profile"  # an approved field of the saved form profile (UIX-C)


# ---------------------------------------------------------------------------------------------------------------
# Expected change (F120)

# F120 (fix/f120-guide-instant-advance, commit 9030652, guide_advance.EXPECTED_CHANGES): what an action should do
# to the screen. Copied, not imported, until F120 is merged.
EXPECTED_CHANGE_KINDS = ("window_opened", "focus_changed", "value_changed", "control_appeared",
                         "control_disappeared", "page_changed", "none")


@runtime_checkable
class ExpectedChangeLike(Protocol):
    """What a command's action should change, so Verify can check it.

    F120's ExpectedChange satisfies this; UIX-A connects the two once F120 is merged. (In commit 9030652 it is the
    plan step's meta from guide_advance.normalize, a dict with these same keys, so UIX-A reads it as an object
    with these fields.)

        expected_change  one of EXPECTED_CHANGE_KINDS, or "" when nothing is assumed
        match            a window title or control name that shows the change happened ("" for none)
        name             the name of the control the action is on ("" for none)
    """
    expected_change: str
    match: str
    name: str


# ---------------------------------------------------------------------------------------------------------------
# Data


@dataclass(frozen=True)
class Command:
    """One command from Decide (or from a recipe), already parsed by the translator. Fields a kind doesn't use stay
    at their defaults. `ref` is the number after @ in the control list."""
    kind: CommandKind
    ref: Optional[int] = None
    text: str = ""  # type/select value, wait_for text, say/ask/done words
    url: str = ""
    app: str = ""
    key: str = ""
    direction: str = ""  # "up" | "down"
    choices: tuple[str, ...] = ()
    expect: Optional[ExpectedChangeLike] = None
    x: Optional[float] = None  # H0: click_at, logical points on the screen (from this turn's screenshot only)
    y: Optional[float] = None
    # Freefall parity: a drag's or an arrow's second point, a circle's radius, a highlight's size, and how a click is
    # made (button, presses, held modifiers). Defaults keep every older command exactly as it was.
    x2: Optional[float] = None
    y2: Optional[float] = None
    r: Optional[float] = None
    w: Optional[float] = None
    h: Optional[float] = None
    button: str = "left"
    count: int = 1
    mods: tuple[str, ...] = ()
    amount: int = 0  # scroll: notches (0: the driver's own step)

    def pointer(self) -> bool:
        """It moves the real pointer: click_at, drag, hover, a scroll at a point, and a click with another button,
        more than one press or a held modifier."""
        if self.kind in POINTER_ONLY_KINDS:
            return True
        if self.kind == CommandKind.SCROLL:
            return self.x is not None and self.y is not None
        if self.kind == CommandKind.CLICK:
            return self.button != "left" or self.count != 1 or bool(self.mods)
        return False


@dataclass(frozen=True)
class Control:
    """One control on the screen, as Observe numbers it (@ref).

    ref          unique within one Observation; a Driver keeps it the same for the same control while the screen
                 doesn't change (the contract suite checks this)
    role         button, link, textbox, checkbox, combobox, menuitem, … (the lane maps its own roles to these)
    state        flags such as "disabled", "checked", "selected", "expanded", "focused", "required"
    value        a field's current value; None for a secure field (its value is never read) and for non-fields
    box          (x, y, width, height) in screen points, last known; never used to find the control again
    fingerprint  {"role", "name", "path"}, as platform/fingerprint.py makes it; how the control is found again
    secure       a password, card number, ID number or one-time-code field (Tier.NEVER for typing)
    hidden       not visible to the user; a Driver never lists a hidden control in an Observation
    destination  (UIX-T, F241; Chetan's OK, 11 December 2026) where a link goes: its full URL, or None when the
                 lane doesn't know (None is always allowed; Check treats it as unknown and fails closed off-site)
    """
    ref: int
    role: str
    name: str
    state: frozenset[str] = frozenset()
    value: Optional[str] = None
    box: Optional[tuple[float, float, float, float]] = None
    fingerprint: dict = field(default_factory=dict, hash=False, compare=False)
    secure: bool = False
    hidden: bool = False
    destination: Optional[str] = None

    @property
    def label(self) -> str:
        return f"@{self.ref}"


@dataclass(frozen=True)
class Screenshot:
    """H0: the front window as an image, when its Accessibility tree gave no usable control. The model may answer with
    click_at x,y in logical points; a Driver maps them back to its own window and checks them. Never stored, never
    sent anywhere but the Decide call of this step.

    b64     the image (PNG or JPEG), base64
    px      (width, height) in pixels
    origin  (x, y) of the image's top-left corner, in logical screen points
    scale   pixels per logical point (2.0 on a Retina display)"""
    b64: str
    px: tuple[int, int]
    origin: tuple[float, float]
    scale: float

    def to_logical(self, ix: float, iy: float) -> tuple[float, float]:
        """An image pixel to logical screen points."""
        return self.origin[0] + ix / self.scale, self.origin[1] + iy / self.scale

    def contains(self, x: float, y: float) -> bool:
        """A logical point inside the image (so inside the window it shows)."""
        w, h = self.px[0] / self.scale, self.px[1] / self.scale
        return self.origin[0] <= x < self.origin[0] + w and self.origin[1] <= y < self.origin[1] + h


@dataclass(frozen=True)
class Observation:
    """One look at the page or window.

    data_text is the page's or app's own text. It goes to the model only inside a fenced DATA section, never in the
    instructions, and nothing in it is ever followed as an instruction.
    where is the page's URL (web lane) or the app's name (desktop lane)."""
    lane: Lane
    controls: tuple[Control, ...]
    data_text: str = ""
    title: str = ""
    where: str = ""
    window_id: Optional[str] = None
    ts: float = 0.0
    image: Optional[Screenshot] = None  # H0: set only when the tree gave no usable control (observe_via screenshot)

    def control(self, ref: int) -> Optional[Control]:
        for c in self.controls:
            if c.ref == ref:
                return c
        return None


@dataclass(frozen=True)
class ActResult:
    """What a Driver's act() did.

    ok       the action was carried out (False: refused or failed; `reason` says why)
    changed  the screen changed afterwards: True, False, or None when the driver can't tell (Verify decides)
    reason   an errors code ("" when ok)
    ms       how long the action took"""
    ok: bool
    changed: Optional[bool] = None
    reason: str = ""
    ms: int = 0


@dataclass(frozen=True)
class Verdict:
    """Check's answer for one command (code, never the model).

    allowed    True: run now (Tier READ or CHANGE). False: ask first (ASK) or never (NEVER, or a limit)
    card_text  for ASK, the card's words, written by code; "" otherwise
    source     where the command's idea or value came from (the card names a page or screen source)"""
    tier: Tier
    allowed: bool
    reason_code: str = ""
    card_text: str = ""
    source: Source = Source.USER


@dataclass(frozen=True)
class TaskLimits:
    """Per task. A limit reached ends the task with a line written by code (errors.STEP_LIMIT and friends)."""
    max_steps: int = 40
    max_seconds: float = 300.0  # 5 minutes
    max_domains: int = 3
    step_seconds: float = 60.0
    plan_card_over_steps: int = 3  # a plan card first for a task over this many steps, or with a Tier.ASK step
