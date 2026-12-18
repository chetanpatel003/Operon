"""Profiles: the six settings that make one shared loop behave as Guide, Look
or Query (docs/companion-architecture.md, sections 1-2).

A profile is data. It never calls OS code: the loop's host does (loop.py).

    instructions     the system prompt
    tools            the script commands its answers may use (drawing and
                     speech are output; copy/open_url/handoff/set_value/click
                     are actions and go through act())
    tiers            the permission tiers its actions may reach (the trust
                     gate enforces them in phase 4; recorded now)
    looks_at_screen  whether the observe step captures the screen
    model            "light" or "premium"
    data             what it sends, and to whom

Each profile also carries its context budget: a token cap per section of
the prompt (context.py), under a ceiling of half the smallest context window
among the models it can reach (context_windows.py).
"""

from __future__ import annotations

from dataclasses import replace, dataclass

from . import context_windows, prompt, tasks

# Script commands, grouped. Output streams to the overlay; actions are tool calls.
SPEECH = frozenset({"say", "next", "title", "card"})
MARKS = frozenset({"point", "ring", "box", "arrow", "num", "underline", "note", "target"})
GUIDING = frozenset({"plan", "step", "wait_for_user", "done"})
ACTIONS = frozenset({"copy", "open_url", "handoff", "set_value", "click"})


@dataclass(frozen=True)
class DataPolicy:
    sends: tuple[str, ...]
    to: str


@dataclass(frozen=True)
class Caps:
    """Token cap per prompt section. `screen` covers the screenshot line,
    the pointer line and the CONTROLS list; the screenshot's own image
    tokens are counted separately, per model (context_windows.image_cost)."""
    system: int
    task: int
    turns: int
    screen: int
    data: int


@dataclass(frozen=True)
class Profile:
    name: str
    instructions: str
    tools: frozenset[str]
    tiers: frozenset[str]
    looks_at_screen: bool
    model: str  # "light" | "premium"
    data: DataPolicy
    caps: Caps
    needs: tasks.Needs = tasks.Needs()  # which task entries it is given (by kind and source), phase 3

    @property
    def ceiling(self) -> int:
        return context_windows.ceiling(self.name)

    def with_instructions(self, text: str) -> "Profile":
        """The same profile with other instructions (Present mode is Look with
        its own prompt and no drawing)."""
        from dataclasses import replace

        return replace(self, instructions=text)


_TO = ("the AI that answers: Oculiz AI (through the Oculiz server to Cloudflare Workers AI, OpenRouter, "
       "or Google Gemini) or the user's own connected AI with their key")
_TO_SCREEN = _TO + "; on Oculiz AI a screenshot goes to Google Gemini first"

QUERY = Profile(
    name="query",
    instructions=prompt.SYSTEM_BLIND,
    # Phase 8 (F79): no open_url: opening pages, files and apps is Files' (need_files hands it over).
    tools=SPEECH | frozenset({"need_screen", "need_files", "copy", "handoff"}),
    tiers=frozenset({"read_only", "reversible"}),
    looks_at_screen=False,
    model="light",
    data=DataPolicy(sends=("question", "recent turns", "local time and OS", "connected app names",
                           "active window title", "remembered facts"), to=_TO),
    # Ceiling 4,096 (Ollama's num_ctx 8192 / 2): these add up to 3,400, leaving room for the user's words.
    caps=Caps(system=600, task=700, turns=1800, screen=0, data=300),
    needs=tasks.Needs(sources=frozenset(tasks.SOURCES) - {"screen"}),  # Query never sees the screen, nor what was read off it
)

LOOK = Profile(
    name="look",
    instructions=prompt.SYSTEM + prompt.LOOK_HINT,  # F16: answers and points; never starts a walkthrough
    tools=SPEECH | MARKS | frozenset({"need_files"}),  # F16: read-only; copy, open_url and handoff go to Query or Guide; need_files to Files (phase 8)
    tiers=frozenset({"read_only", "reversible"}),
    looks_at_screen=True,
    model="light",
    data=DataPolicy(sends=("question", "recent turns", "local time and OS", "connected app names",
                           "active window title", "remembered facts", "screenshot", "controls"), to=_TO_SCREEN),
    caps=Caps(system=3000, task=1500, turns=4000, screen=4000, data=1000),
)

GUIDE = Profile(
    name="guide",
    instructions=prompt.SYSTEM,
    tools=SPEECH | MARKS | GUIDING | ACTIONS,
    tiers=frozenset({"read_only", "reversible"}),
    looks_at_screen=True,
    model="premium",
    data=LOOK.data,
    caps=Caps(system=3000, task=3000, turns=4000, screen=4000, data=1000),
)

# F16: "copy that address", "open this link": Guide looks once and does the one
# action through act(); no plan, no steps, no walkthrough (a target is a ring).
GUIDE_ONE_ACTION = Profile(
    name="guide",
    instructions=prompt.SYSTEM + prompt.ONE_ACTION_HINT,
    tools=SPEECH | MARKS | frozenset({"copy", "open_url"}),
    tiers=GUIDE.tiers,
    looks_at_screen=True,
    model="premium",
    data=LOOK.data,
    caps=LOOK.caps,
)

# Phase 7: Files edits files in folders the user approved (folders.py), through the gate.
FILE_READS = frozenset({"list", "stat", "search", "read_text", "size"})
FILE_CHANGES = frozenset({"move", "rename", "copy_file", "make_folder", "write_text", "trash", "empty_trash"})
FILES_DATA = ("file and folder names, kinds, sizes and dates in the folder you allowed",
              "never what's inside a file",
              "your request")
FILES = Profile(
    name="files",
    instructions=prompt.FILES_SYSTEM,
    # Phase 7.2: read_text and write_text are retired for v1 (the model writes scripts; no file text is read or written).
    tools=frozenset({"say", "done", "setting", "term_read", "term_make", "term_ask"})
    | (FILE_READS | FILE_CHANGES) - {"read_text", "write_text"},
    tiers=frozenset({"read_only", "reversible", "irreversible"}),  # irreversible (empty_trash) always asks
    looks_at_screen=False,
    model="light",
    data=DataPolicy(sends=FILES_DATA, to=_TO),
    caps=Caps(system=900, task=600, turns=0, screen=0, data=8000),
    needs=tasks.Needs(sources=frozenset(tasks.SOURCES) - {"screen"}),
)

# UIX-A (F217): the UI executor's profile (docs/ui-executor-design.md). Its tools are the command language: the nine
# commands a Driver carries out, and say, ask and done, which the loop does itself. A tool in this list doesn't make a
# command allowed: autopilot/tiers.py (Check) and the gate still decide every call. No terminal, file or shell tool.
# It is NOT in PROFILES below, so no rule, label or fallback can route to it; the router reaches it only while the
# setting `autopilot_enabled` is on (router_rules).
# set_value: escalate.run_step (the desktop driver's way to click, type, select and press a key) calls act() with only
# two kinds, click and set_value; typing, selecting and the key ways (focus, Space/Return) all go through those two.
AUTOPILOT_ACTIONS = frozenset({"click", "click_at", "type", "select", "key", "scroll", "open_url", "open_app",
                               "wait_for", "back", "set_value", "drag", "hover"})  # click_at: H0 (a point of this turn's screenshot)
AUTOPILOT_OUTPUT = frozenset({"say", "ask", "done"})
AUTOPILOT = Profile(
    name="autopilot",
    instructions="",  # the Decide prompt is written by autopilot/loop.py from the observation
    tools=AUTOPILOT_ACTIONS | AUTOPILOT_OUTPUT,
    tiers=frozenset({"read_only", "reversible", "irreversible"}),  # irreversible always asks
    looks_at_screen=False,  # it reads the driver's control list, not a screenshot
    model="light",
    data=DataPolicy(sends=("your request", "the page's or window's control names and text, as data",
                           "local time and OS"), to=_TO),
    caps=Caps(system=1500, task=1500, turns=1500, screen=4000, data=3000),
)

# Part D (intent-first routing): the Answer lane. Today's Look with an optional image: with a screenshot it answers and
# points as Look does; without one it answers in words (the blind prompt, no marks) and may ask for a look
# (need_screen). In intent mode it replaces both Look and Query; the rules router keeps them. The worker routes it as
# "look" (screen: Gemini first; text: as Query).
ANSWER = replace(
    LOOK, name="answer", tools=LOOK.tools | frozenset({"need_screen"}),
    data=DataPolicy(sends=("question", "recent turns", "local time and OS", "connected app names",
                           "active window title", "remembered facts", "the task's screen note",
                           "a screenshot and controls, only when one was taken"), to=_TO_SCREEN),
)
ANSWER_BLIND_TOOLS = SPEECH | frozenset({"need_screen", "need_files"})  # no screenshot: nothing to point at

PROFILES: dict[str, Profile] = {p.name: p for p in (GUIDE, LOOK, QUERY, FILES, ANSWER)}

# Profile names taken and not in PROFILES: no rule or fallback label reaches them. "autopilot" is the UI executor's
# (AUTOPILOT above, its tools in tools_of; routable only while its setting is on).
RESERVED: frozenset[str] = frozenset({"autopilot"})

# Turns that act without a profile's model: each shortcut's own tools.
SHORTCUT_TOOLS: dict[str, frozenset[str]] = {
    "shortcut:open_site": frozenset({"open_url"}),
    "play": frozenset({"open_url", "media_play", "app_read", "app_play"}),  # PR D1/D2: play.py, connected.py
    "connected": frozenset({"app_read", "open_url"}),  # PR D2: "open the email from Sam": search, then open one
    "shortcut:undo": frozenset({"set_value", "copy", "files_undo", "office_undo", "setting", "media_play", "app_play", "key"}),  # files_undo: 7 (e); setting: 7.2 (f)
}


def tools_of(name: str) -> frozenset[str]:
    """The tools a profile (or a shortcut) may call; none for anything else."""
    if name in PROFILES:
        return PROFILES[name].tools
    if name == AUTOPILOT.name:
        return AUTOPILOT.tools
    return SHORTCUT_TOOLS.get(name, frozenset())
