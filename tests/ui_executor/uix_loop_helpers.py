"""Fakes for the loop tests: a scripted Decider that fails when called unexpectedly, a Host, sinks, a clock."""

from __future__ import annotations

from backend.companion.autopilot import loop as L
from backend.companion.autopilot.decide import DecideReply
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Lane, TaskLimits

START = "https://flights.example.com/search"
GOAL = "find flights from Delhi to Mumbai on the 20th on flights.example.com"


def ref(obs, name):
    return next(c.ref for c in obs.controls if c.name == name)


class NoDecider:
    """The model must not be called: any call fails the test."""
    calls = 0

    async def decide(self, request):
        raise AssertionError("the model was called when it should not have been")


class ScriptDecider:
    """Replies from a script: each item a string, or a callable(observation) -> string. Counts calls."""

    def __init__(self, script, tokens=None, cost=None):
        self.script, self.calls, self.requests = list(script), 0, []
        self.tokens, self.cost = tokens or {"input": 100, "output": 5}, cost

    async def decide(self, request):
        self.requests.append(request)
        i = self.calls
        self.calls += 1
        if i >= len(self.script):
            raise AssertionError("the model was called more often than the script has replies")
        item = self.script[i]
        text = item(request.observation) if callable(item) else item
        return DecideReply(text=text, tokens=self.tokens, cost=self.cost, ms=3)


class FakeHost:
    def __init__(self, *, confirm=True, plan=True, ask=None, user="done", carry="carry_on", on_confirm=None,
                 on_user=None, on_carry=None):
        self.confirm_answer, self.plan_answer, self.ask_answer = confirm, plan, ask
        self.user_answer, self.carry_answer = user, carry
        self.on_confirm, self.on_user, self.on_carry = on_confirm, on_user, on_carry
        self.cards, self.plans, self.said, self.asked, self.users, self.guides, self.carries = [], [], [], [], [], [], 0

    async def confirm(self, card_text, *, source):
        self.cards.append((card_text, source))
        if self.on_confirm:
            self.on_confirm()
        return self.confirm_answer

    async def plan_card(self, lines, fields):
        self.plans.append((list(lines), list(fields)))
        return self.plan_answer

    async def say(self, text):
        self.said.append(text)

    async def ask(self, question, choices):
        self.asked.append((question, list(choices)))
        return self.ask_answer

    async def hand_to_user(self, code, line):
        self.users.append((code, line))
        if self.on_user:
            self.on_user()
        return self.user_answer

    async def hand_to_guide(self, control, line):
        self.guides.append((control, line))

    async def wait_carry_on(self):
        self.carries += 1
        if self.on_carry:
            self.on_carry()
        return self.carry_answer


class Trace:
    def __init__(self):
        self.rows = []

    def step(self, rec):
        self.rows.append(rec)


class Did:
    def __init__(self):
        self.rows = []

    def add(self, line, *, verb, task_id):
        self.rows.append((line, verb, task_id))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def verify_by_change(cmd, before, after, result, **_):
    """A test verify: nothing changed -> failed; unknown -> done."""
    return "failed" if result.changed is False else "done"


def form_driver(**kw):
    form = Screen("form", [FakeControl("textbox", "From"), FakeControl("textbox", "To"), FakeControl("textbox", "Date"),
                           FakeControl("combobox", "Class", options=("Economy", "Business")),
                           FakeControl("button", "Search"), FakeControl("button", "Book now")],
                  data_text="Search flights", where=START, on={"Search": "results", "Book now": "results"})
    results = Screen("results", [FakeControl("link", "Flight 1"), FakeControl("button", "Search")],
                     data_text="3 flights found", where=START + "?r=1")
    extra = [Screen("c", [FakeControl("button", "Search")], where="https://c.test/"),
             Screen("d", [FakeControl("button", "Search")], where="https://d.test/")]
    return FakeDriver([form, results, *extra], **kw)


def make(driver, decider, host=None, *, goal=GOAL, verify=verify_by_change, **kw):
    host = host or FakeHost()
    trace, did, clock = kw.pop("trace", Trace()), kw.pop("did", Did()), kw.pop("clock", Clock())
    kw.setdefault("enabled", lambda: True)
    ap = L.Autopilot(goal=goal, driver=driver, decider=decider, host=host, trace=trace, did=did, clock=clock,
                     verify=verify, **kw)
    return ap, host, trace, did, clock
