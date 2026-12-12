"""The one context builder every profile uses (K1).

It assembles five sections, in this order:

    1. system      the profile's instructions (the system message)
    2. task        the task slice (tasks.slice): the goal, the walkthrough's
                   plan and step, per-turn facts (time, OS, connected apps),
                   the last tasks' summaries, hints, entries. The user's own
                   entries (and remembered facts, a skill's context) are
                   plain text; entries read from a screen, page or file, or
                   reasoned by a model, are fenced as data with their source
    3. turns       recent turns: spoken text only, never screenshots
    4. screen      the screenshot (its image tokens, per model) and the
                   numbered CONTROLS list, the control under the pointer first
    5. data        text from screens, pages and files, fenced as data

Each section has a token cap set by the profile (profiles.Caps). The total
(image tokens included) stays under the profile's ceiling (half the smallest
context window it can reach). When it is over, sections are trimmed in a
fixed order:

    data text (cut to its cap, still fenced) -> the lowest-priority controls
    (shared.prioritise keeps what the question names and what's under the
    pointer) -> the oldest recent turns -> task entries.

The goal always stays, as do the system instructions and the user's words.
Tokens are estimated as characters / 4, like the trace's estimate.

Rendering keeps today's message shape: the system message, then recent turns
as chat messages, then one user message holding task, screen and data, then
"User: <words>". (Recent turns are chat messages, so they sit before that
message; the budget and trim order follow the section order above.)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import prompt
from .platform import shared
from .profiles import Profile


def tokens(text: str) -> int:
    from .trace import estimate_tokens

    return estimate_tokens(len(text or ""))


# Entries that go in as plain text: the user's own words (and remembered
# facts), and "skill", Oculiz's own instructions about a taught skill. Every
# other source (screen, web, file, model) is fenced as data, its source shown.
PLAIN_SOURCES = frozenset({"user", "skill"})


@dataclass
class Task:
    goal: str = ""                                    # in the user's words; always kept
    guide: list[str] = field(default_factory=list)    # the walkthrough: task, plan, step, what was clicked
    facts: list[str] = field(default_factory=list)    # time, OS, connected apps
    hints: list[str] = field(default_factory=list)    # per-turn instructions (GUIDE_HINT, ROUTE_HINT)
    entries: list[tuple[str, str]] = field(default_factory=list)  # (source, text), most important first
    step: str = ""                                    # the task's current step, when no walkthrough lines say it
    recent: list[str] = field(default_factory=list)   # one-line summaries of the last finished tasks, oldest first
    # F105/F106: the task's packet (packet.py). The goal and state are pinned; the rest is budgeted.
    state: str = ""                                   # where the task stands, by code
    lists: str = ""                                   # the lists this task showed (rendered, numbered)
    older: str = ""                                   # this task's older turns, summarised by code
    others: str = ""                                  # other tasks, titles only
    memory: str = ""                                  # remembered facts
    screen: str = ""                                  # Part B: the task's screen note, rendered fenced as data
    working: str = ""                                 # follow-ups PR 1: the task's working state (fenced as data)
    done: str = ""                                    # follow-ups PR 1: what the task's turns did (fenced as data)
    earlier: str = ""                                 # PR 2: a new task's handover (fenced as data)


@dataclass
class Screen:
    shot_w: int
    shot_h: int
    monitor_count: int
    cursor: tuple[float, float] | None
    controls: list[dict]
    query: str = ""          # what the question is about (shared.prioritise)
    image_tokens: int = 0    # the screenshot's cost for the model (context_windows)


@dataclass
class Built:
    system: str
    messages: list[dict]
    sizes: dict                     # section -> tokens, plus image, total, ceiling
    trimmed: list[str]
    controls_kept: list[dict]

    @property
    def prompt(self) -> str:
        return self.messages[-1]["content"]

    @property
    def over(self) -> bool:
        return self.sizes["total"] > self.sizes["ceiling"]

    def trace(self) -> dict:
        return {**self.sizes, "trimmed": list(self.trimmed)}


def _text_only(content) -> str:
    """A history message's text. Screenshots never enter history: image parts are dropped."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return str(content or "")


def _cut(text: str, cap: int) -> str:
    if tokens(text) <= cap:
        return text
    return text[: max(0, cap * 4 - 6)].rstrip() + " [cut]"


class _Parts:
    """The sections as data, re-rendered after every trim."""

    def __init__(self, profile: Profile, system: str, task: Task, turns: list[dict], screen: Screen | None,
                 data: list[str], ask: str) -> None:
        self.profile = profile
        self.system = system
        self.task = task
        self.facts = list(task.facts)
        self.hints = list(task.hints)
        self.entries = list(task.entries)
        self.recent = list(task.recent)
        self.state = task.state
        self.lists = task.lists
        self.older = task.older
        self.others = task.others
        self.memory = task.memory
        self.screen_note = task.screen
        self.working = task.working
        self.done = task.done
        self.earlier = task.earlier
        self.turns = [{"role": m.get("role", "user"), "content": _text_only(m.get("content"))} for m in turns]
        self.screen = screen
        self.controls = list(screen.controls) if screen else []
        self.under = prompt.control_under(self.controls, screen.cursor) if screen else None
        self.data = [x for x in data if x]
        self.ask = ask
        self.trimmed: list[str] = []

    # -- rendering --------------------------------------------------------
    def task_text(self) -> str:
        recent = ("Recent tasks (oldest first):\n" + "\n".join(f"- {r}" for r in self.recent)) if self.recent else ""
        t = self.task
        # The goal, unless the user just said it or the walkthrough's lines already do.
        goal = f"Task: {t.goal}" if t.goal and t.goal != self.ask and not t.guide else ""
        step = t.step if not t.guide else ""
        plain = [x for s, x in self.entries if s in PLAIN_SOURCES]
        fenced = [f"[{s}] {x}" for s, x in self.entries if s not in PLAIN_SOURCES]
        blocks = ["\n".join(self.facts), goal, self.state, step, recent, "\n".join(t.guide), "\n".join(self.hints),
                  self.working, self.earlier, self.screen_note, self.done, self.lists, self.older, self.others, self.memory,
                  "\n\n".join(plain),
                  prompt.fence_data(fenced)]
        return "\n\n".join(b for b in blocks if b)

    def task_sections(self) -> dict:
        """F105: the packet's sections inside the task section (already counted in "task")."""
        t = self.task
        goal = f"Task: {t.goal}" if t.goal and t.goal != self.ask and not t.guide else ""
        return {"task_goal": tokens(goal), "task_state": tokens(self.state), "task_lists": tokens(self.lists),
                "task_older": tokens(self.older), "task_others": tokens(self.others),
                "task_memory": tokens(self.memory), "task_screen": tokens(self.screen_note),
                "task_working": tokens(self.working), "task_done": tokens(self.done),
                "task_earlier": tokens(self.earlier)}

    def screen_text(self) -> str:
        if self.screen is None:
            return ""
        s = self.screen
        return "\n".join(prompt.screen_lines(shot_w=s.shot_w, shot_h=s.shot_h, monitor_count=s.monitor_count,
                                             cursor=s.cursor, controls=self.controls))

    def data_text(self) -> str:
        return prompt.fence_data(self.data)

    def ask_text(self) -> str:
        return f"User: {self.ask}"

    def sizes(self) -> dict:
        task = tokens(self.task_text()) + tokens(self.ask_text())
        out = {
            "system": tokens(self.system),
            "task": task,
            "turns": sum(tokens(m["content"]) for m in self.turns),
            "screen": tokens(self.screen_text()),
            "image": self.screen.image_tokens if self.screen else 0,
            "data": tokens(self.data_text()),
        }
        out["total"] = sum(out.values())
        out["ceiling"] = self.profile.ceiling
        out.update(self.task_sections())
        return out

    # -- trimming ---------------------------------------------------------
    def cut_data(self, cap: int) -> bool:
        before = self.data_text()
        if not self.data or tokens(before) <= cap:
            return False
        budget = max(0, cap - tokens(prompt.DATA_FENCE_OPEN + prompt.DATA_FENCE_CLOSE) - 2)
        if budget <= 0:
            self.data = []
        else:
            self.data = [_cut("\n".join(self.data), budget)]
        self.trimmed.append("data")
        return True

    def cut_controls(self, cap: int) -> bool:
        if self.screen is None or not self.controls or tokens(self.screen_text()) <= cap:
            return False
        keep = len(self.controls)
        while keep > 0 and tokens(self.screen_text()) > cap:
            keep = max(0, keep - max(1, keep // 8))
            kept = shared.prioritise(self.controls, self.screen.query, keep) if keep else []
            if self.under is not None and self.under not in kept:
                kept = [self.under, *kept[: max(0, keep - 1)]]  # what "this" means always stays
            self.controls = kept
            if keep == 0:
                break
        self.trimmed.append("controls")
        return True

    def cut_turns(self, cap: int) -> bool:
        if not self.turns or sum(tokens(m["content"]) for m in self.turns) <= cap:
            return False
        while self.turns and sum(tokens(m["content"]) for m in self.turns) > cap:
            self.turns = self.turns[2:] if len(self.turns) >= 2 else []  # oldest question + answer
        self.trimmed.append("turns")
        return True

    def cut_task(self, cap: int) -> bool:
        def size() -> int:
            return tokens(self.task_text()) + tokens(self.ask_text())

        if size() <= cap:
            return False
        # F105's fixed order: the older-turns summary, the lists, entries, hints, remembered facts, other tasks'
        # titles, summaries, then the time and OS lines. The goal, the state and the walkthrough always stay.
        for name in ("older", "lists"):
            if size() > cap and getattr(self, name):
                setattr(self, name, "")
        for pool in (self.entries, self.hints):
            while pool and size() > cap:
                pool.pop()
        for name in ("memory", "others"):
            if size() > cap and getattr(self, name):
                setattr(self, name, "")
        for pool in (self.recent, self.facts):
            while pool and size() > cap:
                pool.pop()
        self.trimmed.append("task")
        return True

    def render(self) -> list[dict]:
        body = "\n\n".join(b for b in (self.task_text(), self.screen_text(), self.data_text()) if b)
        return [*self.turns, {"role": "user", "content": f"{body}\n\n{self.ask_text()}" if body else self.ask_text()}]


def build(profile: Profile, *, task: Task, ask: str, turns: list[dict] | None = None, screen: Screen | None = None,
          data: list[str] | None = None, system: str | None = None, helper: bool = False) -> Built:
    """The prompt for one decide step: system + messages, within budget.

    `helper`: a Buddy call gets only its slice (the goal and the entries it
    was given): no recent turns, no screen.
    """
    if helper:
        turns, screen = [], None
        task = Task(goal=task.goal, entries=list(task.entries), recent=list(task.recent), step=task.step)
    if not profile.looks_at_screen:
        screen = None  # Query never gets a screenshot or controls
    p = _Parts(profile, system if system is not None else profile.instructions, task, turns or [], screen,
               data or [], ask)
    caps = profile.caps
    # Every section within its own cap.
    p.cut_data(caps.data)
    p.cut_controls(caps.screen)
    p.cut_turns(caps.turns)
    p.cut_task(caps.task)
    # Still over the ceiling: trim further, in the fixed order.
    for step in (lambda: p.cut_data(0), lambda: p.cut_controls(0), lambda: p.cut_turns(0), lambda: p.cut_task(0)):
        if p.sizes()["total"] <= profile.ceiling:
            break
        step()
    return Built(system=p.system, messages=p.render(), sizes=p.sizes(), trimmed=p.trimmed, controls_kept=p.controls)
