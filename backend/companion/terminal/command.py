"""What the parser produces: one typed command per command line (or per
pipeline), never text for a shell."""

from __future__ import annotations

from dataclasses import dataclass, field

READ, CHANGE, ASK_FIRST, NEVER = 1, 2, 3, 4
TIER_NAMES = {READ: "read", CHANGE: "change", ASK_FIRST: "ask_first", NEVER: "never"}

# Why a line won't run (the plain line said to the user).
CANT_YET = "I can't do that one yet."
NOT_INSIDE = "I can't edit inside that kind of file yet."
NOT_DEV = "That's outside what I do on this computer."


@dataclass
class Filter:
    """A pipe stage after a read (sort, head, tail, grep, wc; Sort-Object,
    Select-Object, Where-Object): applied by code to the read's rows."""
    kind: str     # sort, head, tail, grep, count, where
    args: dict = field(default_factory=dict)


@dataclass
class Command:
    verb: str                     # a verb from packs/ ("open", "move", "pdf_merge", ...) or "" when refused
    args: dict = field(default_factory=dict)
    tier: int = READ
    pack: str = ""                # P1..P4
    dialect: str = "bash"
    line: int = 0                 # 1-based line in the reply
    text: str = ""                # the line as written (Show details only; never traced)
    filters: list[Filter] = field(default_factory=list)
    status: str = "ok"            # ok | never | unsupported | refused
    reason: str = ""              # for never / unsupported / refused: one plain line
    shape: str = ""               # command word + flags only, for the unsupported log
    detail: str = ""              # why, for the model's next round (never shown, never traced)
    kind: str = ""                # for refusals: never | unknown | office | dev | value (F95)

    @property
    def runnable(self) -> bool:
        return self.status == "ok" and self.tier != NEVER


@dataclass
class Ask:
    question: str
    choices: list[str]


@dataclass
class Round:
    """One model reply (or one rules answer), parsed."""
    dialect: str = "bash"
    commands: list[Command] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    ask: Ask | None = None
    done: bool = False
    prose: str = ""               # words outside commands (bad replies; shown only as a note would be)
    raw: str = ""                 # the command lines as written (Show details)

    @property
    def runnable(self) -> list[Command]:
        return [c for c in self.commands if c.runnable]

    @property
    def refused(self) -> list[Command]:
        return [c for c in self.commands if not c.runnable]
