"""The pack format. A pack is a table of verbs: what each one is called, its
tier, what it says when it worked (a fact line), what its confirm card says,
whether it can be undone, and which platform executor runs it. Phase 9 adds
packs P5-P10 as more files in packs/ on this same format, plus tests.

Wording here is code's own: fact lines are filled only from what an executor
reported after it succeeded; card lines only from the parsed command.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .command import ASK_FIRST, CHANGE, NEVER, READ


@dataclass(frozen=True)
class Verb:
    name: str
    pack: str
    tier: int
    executor: str                 # "module:function" in backend/companion/platform/ (only the platform layer acts)
    fact: dict = field(default_factory=dict)  # fact-line templates by the result's "form" ("" = default), filled
                                              # from what the executor reported, only after it succeeded
    card: str = ""                # a confirm-card template (tier 3, or tier 2 on a plan card), filled from args
    undo: str = ""                # "" (nothing to undo), "journal" (the undo journal), "none" (irreversible, says so)
    contents: bool = False        # sends a file's text to Oculiz AI (only when the user asked about the contents)
    what: str = ""                # one line for docs and the Settings page


@dataclass(frozen=True)
class Pack:
    id: str                       # P1..P10
    title: str
    line: str                     # one-line description (Settings → What Oculiz can do)
    default_on: bool = True
    always_ask: bool = False      # on, but every change asks first (until the user trusts it)
    verbs: tuple[Verb, ...] = field(default_factory=tuple)


PACKS: dict[str, Pack] = {}
VERBS: dict[str, Verb] = {}


def register(pack: Pack) -> Pack:
    if pack.id in PACKS:
        raise ValueError(f"pack {pack.id} registered twice")
    for v in pack.verbs:
        if v.name in VERBS:
            raise ValueError(f"verb {v.name} is in {VERBS[v.name].pack} and {pack.id}")
        if v.pack != pack.id:
            raise ValueError(f"verb {v.name} says {v.pack}, registered in {pack.id}")
        if v.tier not in (READ, CHANGE, ASK_FIRST, NEVER):
            raise ValueError(f"verb {v.name}: tier {v.tier}")
        if v.tier >= CHANGE and v.undo == "":
            raise ValueError(f"verb {v.name} changes something: say how it is undone (journal) or that it can't (none)")
        if v.tier == ASK_FIRST and not v.card:
            raise ValueError(f"verb {v.name} asks first: it needs card wording")
        VERBS[v.name] = v
    PACKS[pack.id] = pack
    return pack


def verb(name: str) -> Verb | None:
    _load()
    return VERBS.get(name)


def packs() -> dict[str, Pack]:
    _load()
    return PACKS


_loaded = False


def _load() -> None:
    global _loaded
    if not _loaded:
        _loaded = True
        from . import packs as _  # noqa: F401  (registers P1-P4)
