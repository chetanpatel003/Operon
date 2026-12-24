"""The saved form profile and its one-time approval (docs/ui-executor-design.md, "Form data").

- The profile (name, email, phone, address) lives in its own file, `<data dir>/autopilot_profile.json` (0600, atomic),
  never in settings.json. Only the switch `autopilot_profile_enabled` (default off) is in settings.
- ONE approval on the plan card covers the listed fields for ONE task. It ends with the task (end_task) and cannot be
  reused. It is an entry on the task (protocols.TaskEntry, field names only).
- The model sees only field NAMES (prompt_section). It writes `type @5 "{profile:email}"`; code swaps in the value
  at the typing step (fill), after checking the switch, the approval, the target control and the field.
- Never typed, whatever the profile holds: a password, card number, ID number or one-time-code field (a secure
  control, or one named like it). The swap refuses those even when the model asks for it.
- Every use is logged by field name, task and time, never the value.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Optional

from ... import paths, settings
from ...same_name import either, readings
from .. import task_file
from . import errors
from .protocols import TaskEntry, TaskLog, UseLog
from .types import Command, CommandKind, Control, Source

FIELDS = ("name", "email", "phone", "address")
SWITCH_KEY = "autopilot_profile_enabled"
FILE_NAME = "autopilot_profile.json"
MAX_VALUE = 300

# What no profile ever types. Matched on the control's name; Control.secure is checked too.
_NEVER = re.compile(
    r"pass(?:word|code|phrase)?\b|\bpin\b|\bcvv\b|\bcvc\b|card\s*(?:number|no)|credit\s*card|debit\s*card|"
    r"expir\w*|security\s*code|verification\s*code|confirmation\s*code|one[- ]?time|\botp\b|2fa|two[- ]factor|"
    r"authenticat\w*\s*code|aadhaar|aadhar|\bpan\b|passport|social\s*security|\bssn\b|national\s*id|"
    r"government\s*id|id\s*number|tax\s*id|driving\s*licen[cs]e|voter\s*id",
    re.I)

# A control's name -> the profile field it asks for. First match wins; "user name" / "username" is a login: unknown.
_MATCH = (
    ("email", re.compile(r"e-?mail", re.I)),
    ("phone", re.compile(r"phone|mobile|contact\s*(?:no|number)|telephone|\btel\b", re.I)),
    ("address", re.compile(r"address|street|\bflat\b|house\s*no", re.I)),
    ("name", re.compile(r"^\s*(?:your\s+|full\s+|first\s+|last\s+|contact\s+)?name\b|\bfull\s*name\b|^\s*name\s*\*?$", re.I)),
)
_LOGIN_NAME = re.compile(r"user\s*-?\s*name|login|user\s*id", re.I)
_PLACEHOLDER = re.compile(r"^\{profile:([a-z_]+)\}$")
_TEXT_ROLES = ("textbox", "textarea", "combobox", "edit", "searchbox")


# -- the file and the switch -----------------------------------------------------------------------------------


def path():
    return paths.data_dir() / FILE_NAME


def load_profile() -> dict:
    """The saved fields that have a value ({} when none or unreadable)."""
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v.strip() for k, v in data.items() if k in FIELDS and isinstance(v, str) and v.strip()}


def save_profile(values: dict) -> dict:
    """Replace the saved profile (only FIELDS, trimmed, capped). The file is user-only (0600) and written atomically."""
    clean = {k: str(v).strip()[:MAX_VALUE] for k, v in (values or {}).items() if k in FIELDS and str(v).strip()}
    task_file.write_atomic(path(), clean)
    return clean


def delete_profile() -> None:
    try:
        path().unlink()
    except OSError:
        pass


def enabled() -> bool:
    return settings.load_all().get(SWITCH_KEY) is True


def set_enabled(on: bool) -> None:
    """The switch goes through settings.save_raw (the generic save drops keys that aren't in _DEFAULTS). UIX-A's
    Settings row calls this from a click-only route, as for autopilot_enabled."""
    settings.save_raw({SWITCH_KEY: bool(on)})


# -- which control is which field --------------------------------------------------------------------------------


def is_never_field(control: Optional[Control]) -> bool:
    """A password, card, ID or one-time-code field: a secure control, or one named like it."""
    if control is None:
        return True  # nothing to type into
    return bool(control.secure or either(_NEVER.search, control.name))


def classify(control: Control) -> str:
    """"never", one of FIELDS, or "unknown" (a field the profile has no name for: ask the user)."""
    if is_never_field(control):
        return "never"
    if control.role not in _TEXT_ROLES:
        return "unknown"
    got = {_field_of(n) for n in readings(control.name)}
    return got.pop() if len(got) == 1 else "unknown"  # its readings name two fields: ask


def _field_of(name: str) -> str:
    if _LOGIN_NAME.search(name):
        return "unknown"
    for field_name, rx in _MATCH:
        if rx.search(name):
            return field_name
    return "unknown"


@dataclass(frozen=True)
class PlanField:
    ref: int
    control_name: str
    field: str  # a profile field, or "unknown"
    value: str  # "" for unknown / not saved


def plan_fields(controls, profile: dict) -> list[PlanField]:
    """The form's text fields the profile could fill, for the plan card: each field it will type with its value, and
    the fields it can't fill (it will ask). Never fields (password, card, …) are left out: they are the user's."""
    out = []
    for c in controls:
        if c.role not in _TEXT_ROLES or c.hidden:
            continue
        kind = classify(c)
        if kind == "never":
            continue
        out.append(PlanField(c.ref, c.name, kind, profile.get(kind, "") if kind != "unknown" else ""))
    return out


def plan_card_lines(plan: list[PlanField]) -> list[str]:
    """The plan card's lines, written by code. This is the ONE place a value is shown to the user, so they approve it."""
    lines = []
    for p in plan:
        if p.field != "unknown" and p.value:
            lines.append(f'Type your {p.field} "{p.value}" into "{p.control_name}"')
        else:
            lines.append(f'Ask you for "{p.control_name}"')
    return lines


def approvable_fields(plan: list[PlanField]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(p.field for p in plan if p.field != "unknown" and p.value))


# -- the prompt: names only ------------------------------------------------------------------------------------


def prompt_section(profile: dict) -> str:
    """What Decide's prompt says about the profile: the field NAMES it may use, never a value."""
    names = [f for f in FIELDS if profile.get(f)]
    if not names:
        return "Saved profile: none. Ask the user for any personal detail."
    ph = ", ".join("{profile:%s}" % n for n in names)
    return ("Saved profile fields you may type, by name only: " + ", ".join(names) + ". To type one, write its "
            f"placeholder as the whole text: {ph}. Code puts the value in. Never write a value yourself. For any "
            "other personal detail, ask the user.")


# -- the one-time approval ---------------------------------------------------------------------------------------


class Approvals:
    """Approvals by task. One approval = the listed fields, for that task only; it ends with the task."""

    def __init__(self, task_log: Optional[TaskLog] = None) -> None:
        self._by_task: dict[str, frozenset[str]] = {}
        self._ended: set[str] = set()
        self.task_log = task_log

    def approve(self, task_id: str, fields, now: Optional[float] = None) -> bool:
        """The user's Confirm on the plan card. False once the task has ended (an approval can't be reused)."""
        if not task_id or task_id in self._ended:
            return False
        fields = frozenset(f for f in fields if f in FIELDS)
        if not fields:
            return False
        self._by_task[task_id] = self._by_task.get(task_id, frozenset()) | fields
        if self.task_log is not None:
            self.task_log.add_entry(TaskEntry(task_id=task_id, kind="profile_approval", source=Source.USER.value,
                                              by="user", fields=tuple(sorted(fields)),
                                              ts=time.time() if now is None else now))
        return True

    def covers(self, task_id: str, field_name: str) -> bool:
        return field_name in self._by_task.get(task_id, frozenset())

    def end_task(self, task_id: str) -> None:
        """The task ended or was cancelled: its approval is gone, and cannot come back."""
        self._by_task.pop(task_id, None)
        self._ended.add(task_id)


# -- the typing step ---------------------------------------------------------------------------------------------

PASSTHROUGH = "passthrough"  # not a profile placeholder: nothing for this module to do
TYPED = "typed"
ASK = "ask"  # ask the user (a field the profile doesn't have, or doesn't match the control)
REFUSED = "refused"  # not typed (never field, switch off, no approval)


@dataclass(frozen=True)
class FillResult:
    action: str
    command: Optional[Command] = None  # TYPED: the command with the value in; ASK/REFUSED: None
    reason: str = ""  # an errors code
    field: str = ""
    source: Source = Source.USER
    card_text: str = ""  # ASK: words by code, no value in them


def fill(command: Command, control: Optional[Control], task_id: str, approvals: Approvals, use_log: Optional[UseLog] = None,
         now: Optional[float] = None, profile: Optional[dict] = None) -> FillResult:
    """Put a profile value into a `type` command whose text is exactly `{profile:field}`. The order of checks:
    never-field first (even for an unknown field name), the switch, the field, the control matching it, the approval.
    Any other command passes through unchanged."""
    m = _PLACEHOLDER.match(command.text or "") if command.kind == CommandKind.TYPE else None
    if not m:
        return FillResult(PASSTHROUGH, command)
    wanted = m.group(1)
    if is_never_field(control):
        return FillResult(REFUSED, None, errors.SECURE_FIELD, wanted)
    if not enabled():
        return FillResult(REFUSED, None, errors.SETTING_OFF, wanted)
    values = load_profile() if profile is None else profile
    if wanted not in FIELDS or not values.get(wanted):
        return FillResult(ASK, None, errors.VALUE_NOT_ALLOWED, wanted,
                          card_text=f'I don\'t have your {wanted.replace("_", " ")} saved. What should I type in '
                                    f'"{control.name}"?')
    if classify(control) != wanted:
        return FillResult(ASK, None, errors.VALUE_NOT_ALLOWED, wanted,
                          card_text=f'"{control.name}" doesn\'t look like your {wanted}. What should I type there?')
    if not approvals.covers(task_id, wanted):
        return FillResult(REFUSED, None, errors.NEEDS_CONFIRM, wanted)
    if use_log is not None:
        use_log.log_use(task_id, wanted, time.time() if now is None else now)
    typed = Command(CommandKind.TYPE, ref=command.ref, text=values[wanted], expect=command.expect)
    return FillResult(TYPED, typed, "", wanted, Source.PROFILE)
