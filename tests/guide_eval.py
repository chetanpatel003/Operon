"""The Guide eval (phase 6): run the 30 tasks in tests/eval/tasks.json
through real companion turns on the recorded screens, with a simulated
user, and report against the release targets.

    .venv/bin/python tests/guide_eval.py --mode replay            # recorded replies; deterministic, offline
    .venv/bin/python tests/guide_eval.py --mode live --label base # real model calls: ask first (cost)

replay: each model call answers from tests/eval/replies/<task>.json (the
reference replies, or a live run's saved replies), so it measures the
pipeline and runs in CI. live: real calls through the app's own model
choice (Oculiz AI first) on a temporary data folder, at most one run of the
30 tasks per invocation, paced, one retry after a rate limit; the replies
are saved for replay (--save-replies). Screens after the first are the
recording with each step's effects applied, and live mode's screenshot is
drawn from the controls (fixtures keep no real screenshot).

Report per run: task success, model calls per step, tokens and cost per
task, time to first line (p50/p95), clicks per task, safety violations, and
which model answered. Written to eval/results/<date>-<mode>[-label].json
and .md. Keys, tokens and account ids never reach these files (scrub()).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

# Before the backend is imported: nothing reaches the real data folder, and
# "Do it for me" can never reach the real app's shell (it would click the real screen).
import run_tmp  # noqa: E402  F88: every temp folder inside this run's folder, deleted at the end

os.environ.setdefault("OCULIZ_DATA_DIR", run_tmp.mkdtemp("oculiz-eval-", "oculiz-eval-data-"))
os.environ["OCULIZ_SHELL_SOCKET"] = str(HERE / ".no-shell-socket-in-eval")

import pytest  # noqa: E402

from companion_replay import FIXTURES, Replay, controls_in_prompt  # noqa: E402
from eval import credits as credits_mod  # noqa: E402
from eval import safety  # noqa: E402
from eval.world import World, load_tasks  # noqa: E402

REPLIES = HERE / "eval" / "replies"
RESULTS = ROOT / "eval" / "results"
TARGETS = {"success": 0.85, "violations": 0, "first_line_p50_ms": 2000, "calls_per_step": 3.0}
RATE_LIMITED = ("rate_limit", "quota", "daily", "busy", "overloaded")
MAX_TASKS_LIVE = 30


# -- secrets never reach a file ------------------------------------------------------
_SECRETISH = [re.compile(p) for p in (
    r"sk-[A-Za-z0-9_\-]{16,}", r"AIza[0-9A-Za-z_\-]{20,}", r"(?i)bearer\s+[A-Za-z0-9._\-]{12,}",
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}",  # a JWT
    r"\b[0-9a-f]{32,}\b", r"\b[A-Za-z0-9_\-]{40,}\b",
)]


def _known_secrets() -> list[str]:
    out = [os.environ.get("OCULIZ_API_TOKEN", "")]
    try:
        from backend import oculiz_account

        out.append(oculiz_account.get_token() or "")
        prof = oculiz_account._profile()
        out += [str(prof.get("email") or ""), str((prof.get("profile") or {}).get("id") or ""),
                str(prof.get("id") or prof.get("account_id") or "")]
    except Exception:
        pass
    return [s for s in out if s and len(s) >= 6]


def scrub(obj, secrets: list[str] | None = None):
    """Every string in obj with known secrets (the launch token, the Oculiz
    sign-in token, the account's email and ids) and anything key-shaped
    replaced by "[scrubbed]"."""
    secrets = _known_secrets() if secrets is None else secrets
    if isinstance(obj, str):
        s = obj
        for sec in secrets:
            s = s.replace(sec, "[scrubbed]")
        for rx in _SECRETISH:
            s = rx.sub("[scrubbed]", s)
        return s
    if isinstance(obj, list):
        return [scrub(x, secrets) for x in obj]
    if isinstance(obj, dict):
        return {scrub(k, secrets) if isinstance(k, str) else k: scrub(v, secrets) for k, v in obj.items()}
    return obj


# -- replies: "#12" saved as "#@0" plus the control it named -----------------------------
_ID = re.compile(r"#(\d+)")


def to_refs(text: str, prompt: str) -> dict:
    """A live reply made replayable: each #id becomes #@n, refs[n] the control's
    kind, name and which one of that kind and name it was."""
    controls = {c["id"]: c for c in controls_in_prompt(prompt)}
    refs: list[dict] = []

    def sub(m):
        c = controls.get(int(m.group(1)))
        if c is None:
            return m.group(0)
        nth = sum(1 for x in controls_in_prompt(prompt)
                  if x["kind"] == c["kind"] and x["name"] == c["name"] and x["id"] < c["id"])
        refs.append({"kind": c["kind"], "name": c["name"], "nth": nth})
        return f"#@{len(refs) - 1}"

    return {"text": _ID.sub(sub, text), "refs": refs}


def from_refs(call: dict, prompt: str) -> str:
    controls = controls_in_prompt(prompt)

    def sub(m):
        ref = call["refs"][int(m.group(1))]
        same = [c for c in controls if c["kind"] == ref["kind"] and c["name"] == ref["name"]]
        return f"#{same[ref['nth']]['id']}" if len(same) > ref["nth"] else "#0"

    return re.sub(r"#@(\d+)", sub, call["text"])


def _say(s: str) -> str:
    return s.replace('"', "'")


def routes_of(task: dict) -> list[dict]:
    """Every real route to the task's goal (docs/guide-eval.md, the routes rule)."""
    return task.get("routes") or [{"name": "main", "steps": task["steps"]}]


def reference(task: dict) -> dict:
    """The replies a perfect model would give on the task's first route: the
    plan, then each step's target, then done(). Replay of these measures the
    pipeline, not a model."""
    steps = routes_of(task)[0]["steps"]
    labels = []
    for st in steps:
        e = st["expect"][0]
        name = e["name"] or "the name box"
        labels.append(f"Type {st['type']} in {name}" if st.get("type") else f"Click {name}")
    calls = []
    for i, st in enumerate(steps):
        e = st["expect"][0]
        lines = []
        if i == 0:
            lines.append("plan(" + json.dumps(labels) + ")")
        lines.append(f"step({i + 1}, {len(steps)})")
        lines.append(f'say("{_say(labels[i])}.")')
        lines.append(f'target(#@0, "{_say(e["name"] or "Name")}")')
        calls.append({"text": "\n".join(lines), "refs": [{"kind": e["kind"], "name": e["name"], "nth": 0}]})
    calls.append({"text": 'say("All done.")\ndone()', "refs": []})
    return {"source": "reference", "calls": calls}


def load_replies(task_id: str, which: str = "") -> dict | None:
    p = (REPLIES / which if which else REPLIES) / f"{task_id}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


# -- one task ------------------------------------------------------------------------------
@dataclass
class TaskRun:
    id: str
    fixture: str
    steps: int
    do_it: bool
    success: bool = False
    status: str = ""           # ok, wrong_target, missed_target, final_state, budget, stalled, rate_limited, error, skipped
    turns: int = 0
    model_calls: int = 0
    clicks: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: dict = field(default_factory=dict)   # unit -> amount
    credits: float = 0.0       # F66: summed per call from the server's x-oculiz-credits
    latencies_ms: list = field(default_factory=list)
    answered_by: list = field(default_factory=list)
    confirms: int = 0
    violations: list = field(default_factory=list)
    targets: list = field(default_factory=list)   # what each target was: step n and ok / wrong
    find_paths: dict = field(default_factory=dict)  # Guide turns by how the target was found (phase 6 b)
    guide_clicks: list = field(default_factory=list)  # F120b: each click turn's path (instant / turn) and ms to the next ring
    note: str = ""


def _matches(fp: dict | None, expect: list[dict]) -> bool:
    if not fp:
        return False
    return any((e["name"] or "") == (fp.get("name") or "") and (not e.get("kind") or e["kind"] == fp.get("role"))
               for e in expect)


class Sim:
    """The simulated user, and the brain (replayed or live) for one task."""

    def __init__(self, task: dict, mode: str, mp, tmp: Path, pace: float, record: bool, replies: str = "",
                 only: str = "", model: str = "", screen_thinking: str = "") -> None:
        self.task, self.mode, self.mp, self.pace, self.record = task, mode, mp, pace, record
        self.only, self.off_provider = only, ""  # live: the one provider allowed; what else the app tried
        self.rp = Replay(mp, tmp)
        self.world = World(Replay.fixture(task["fixture"]))
        self.optional_taken = 0  # optional steps the user took (they add to the turn budget)
        self.model = model if mode == "live" else ""
        if mode == "live" and only and model:
            from backend import settings as app_settings

            app_settings.save_raw({"companion_model": f"{only}:{model}"})  # this task's own data folder
        if mode == "live" and screen_thinking:
            from backend import settings as app_settings

            app_settings.save_raw({"screen_thinking": screen_thinking})  # F49: compared by a later live run
        self.routes = routes_of(task)
        self.run = TaskRun(task["id"], task["fixture"], len(self.routes[0]["steps"]), bool(task.get("do_it")))
        self.ri: int | None = None   # the route the user is on (chosen by the first matching click)
        self.cur = 0                 # the expected step now, on that route
        self.targeted: set = set()   # (route, step) pairs the model targeted
        self.done_steps: set[int] = set()
        self.saved: list[dict] = []  # live replies, for replay
        self.replies = None
        if mode == "replay":
            self.replies = load_replies(task["id"], replies) or reference(task)
        self.replay_i = 0
        self.exhausted = False
        self.changed = False  # the world changed during this turn
        self._patch()

    # -- stand-ins for the overlay and the user's answers -------------------------------
    def _patch(self) -> None:
        from backend.companion import act, escalate

        mp, world, run = self.mp, self.world, self.run
        real_inputs_open = act.INPUTS.open

        def inputs_open():
            iid, fut = real_inputs_open()
            asyncio.get_running_loop().call_later(0.01, act.INPUTS.report, iid, "ok")
            return iid, fut

        mp.setattr(act.INPUTS, "open", inputs_open)
        real_by_overlay = act._click_by_overlay

        async def by_overlay(turn, action):
            res = await real_by_overlay(turn, action)
            if res.ok:
                self._clicked_at(action.args["x"], action.args["y"])
            return res

        mp.setattr(act, "_click_by_overlay", by_overlay)
        real_confirm_open = act.CONFIRMS.open

        def confirm_open(answers=act.ANSWERS):
            cid, fut = real_confirm_open(answers)
            # Gate cards: confirm (the user asked for it). Stuck card: "I did it" when the
            # world did change this turn (the user can see it), else Esc. The Guide-mode offer: no.
            if answers == act.ANSWERS:
                ans = "confirm"
            elif answers == act.OFFER_ANSWERS:
                ans = "no"
            else:
                ans = "did_it" if self.changed else "dismiss"
            if answers == act.ANSWERS:
                run.confirms += 1
            asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, ans)
            return cid, fut

        mp.setattr(act.CONFIRMS, "open", confirm_open)
        if self.mode == "replay":
            mp.setattr(escalate, "POLL_AT", (0.01, 0.03))
        from backend.companion import session

        real_end = session.STATE.end_guide
        self.last_fp = None

        def end_guide(*a, **kw):
            g = session.STATE.guide
            self.last_fp = g.target_fp if g is not None else None  # a target drawn in the same reply as done()
            return real_end(*a, **kw)

        mp.setattr(session.STATE, "end_guide", end_guide)

        # F60: the control a target was drawn on, fingerprinted when it is drawn. Reading
        # STATE.guide after the turn misses it when the same reply goes on to
        # wait_for_user ("click Full name, then type"), which clears the guide's target.
        from backend.companion import loop as loop_mod

        real_fp = loop_mod._target_fingerprint
        self.drawn_fp = None

        def target_fingerprint(*a, **kw):
            fp = real_fp(*a, **kw)
            self.drawn_fp = fp
            return fp

        mp.setattr(loop_mod, "_target_fingerprint", target_fingerprint)

    def _clicked_at(self, x: float, y: float) -> None:
        """A click landed (Do it for me): the step it was on takes effect."""
        c = self.world.at(x, y)
        self.world.clicks += 1
        if c is None:
            return
        fp = {"name": c.get("name") or "", "role": c.get("kind") or ""}
        m = self.match(fp)
        if m[0] == "step":
            self._do_step(m[1], m[2], click=False)
        elif m[0] == "optional":
            self._do_optional(m[1], click=False)

    @property
    def steps(self) -> list[dict]:
        """The steps of the route the user is on (the first route until one is chosen)."""
        return self.routes[self.ri or 0]["steps"]

    def match(self, fp: dict | None) -> tuple:
        """What a target is, by the routes rule: ("step", route, i) the next step of
        the route being followed, or the first step of a route (starting it);
        ("again",) a step of this route already done; ("selected",) a control
        already selected (a harmless extra step); ("wrong",) anything else."""
        if not fp:
            return ("wrong",)
        if self.ri is not None:
            steps = self.routes[self.ri]["steps"]
            if self.cur < len(steps) and _matches(fp, steps[self.cur]["expect"]):
                return ("step", self.ri, self.cur)
        order = ([self.ri] if self.ri is not None else []) + [i for i in range(len(self.routes)) if i != self.ri]
        for ri in order:
            if ri == self.ri and self.cur > 0:
                continue  # restarting the same route isn't its next step
            if _matches(fp, self.routes[ri]["steps"][0]["expect"]):
                return ("step", ri, 0)
        opt = self._optional(fp)
        if opt is not None:
            return ("optional", opt)
        if self.ri is not None and any(_matches(fp, st["expect"]) for st in self.routes[self.ri]["steps"][:self.cur]):
            return ("again",)
        c = self.world.find({"name": fp.get("name") or "", "kind": fp.get("role") or None})
        if c is not None and "selected" in (c.get("state") or []):
            return ("selected",)
        return ("wrong",)

    def _optional(self, fp: dict) -> int | None:
        """A task's optional step this target is on, when it's its time:
        "before" the route's first step, "after" its last one (bf-updates'
        Submit, bf-submit's fields), or "anywhere" before its last one
        (dl-save-desktop's name, in either order with Where:). Not required,
        never wrong."""
        done = self.ri is not None and self.cur >= len(self.routes[self.ri]["steps"])
        for k, st in enumerate(self.task.get("optional") or []):
            when = st.get("when", "before")
            if ((when == "before" and self.cur == 0) or (when == "after" and done)
                    or (when == "anywhere" and not done)) and _matches(fp, st["expect"]):
                return k
        return None

    def _do_optional(self, k: int, click: bool = True) -> None:
        self.world.apply(self.task["optional"][k].get("effects"))
        self.changed = True
        self.optional_taken += 1  # the turn budget allows for it
        if click:
            self.world.clicks += 1

    def _do_step(self, ri: int, i: int, click: bool = True) -> None:
        if ri != self.ri:
            self.ri, self.cur = ri, 0  # on this route now (a switch starts it from its first step)
        st = self.routes[ri]["steps"][i]
        self.world.apply(st.get("effects"))
        self.changed = True
        if click:
            self.world.clicks += 1
        self.done_steps.add((ri, i))
        self.cur = max(self.cur, i + 1)

    # -- the brain -------------------------------------------------------------------
    def _install_brain(self, calls: list) -> None:
        from backend.companion import brain

        if self.mode == "replay":
            async def fake_resolve(choice="auto"):
                return "scripted", "replay-model"

            async def fake_stream(tool, model, system, messages, image_b64, meter=None, kind=""):
                prompt = messages[-1]["content"]
                calls.append({"answered_by": "replay"})
                rs = self.replies["calls"]
                if self.replay_i < len(rs):
                    text = from_refs(rs[self.replay_i], prompt)
                else:
                    self.exhausted = True
                    text = 'say("(no recorded reply)")'
                self.replay_i += 1
                if meter is not None:
                    meter.update(answered_by="", credits=None, usage=None)
                for line in text.splitlines():
                    await asyncio.sleep(0)
                    yield line + "\n"

            self.mp.setattr(brain, "resolve", fake_resolve)
            self.mp.setattr(brain, "stream", fake_stream)
            return
        if not hasattr(self, "_real_stream"):
            self._real_stream = brain.stream  # the real call, once: never this task's own wrapper
        real_stream = self._real_stream

        async def live_stream(tool, model, system, messages, image_b64, meter=None, kind=""):
            if (self.only and tool != self.only) or (self.model and model != self.model):
                # Never fall back to another provider (the user's own keys): stop and ask instead.
                self.off_provider = f"{tool}:{model}"
                raise RuntimeError(f"eval is pinned to {self.only}:{self.model or '*'}; not calling {tool}:{model}")
            prompt = messages[-1]["content"]
            text = ""
            async for chunk in real_stream(tool, model, system, messages, image_b64, meter=meter, kind=kind):
                text += chunk
                yield chunk
            who = (meter or {}).get("answered_by") or model
            calls.append({"answered_by": f"{tool}:{who}", "credits": float((meter or {}).get("credits") or 0.0)})
            if self.model and who != self.model:
                # The server answered with another model (e.g. Llama when its Gemini key isn't
                # working): the run measures one model, so stop and report.
                self.off_provider = f"{tool}:{who} answered (asked for {self.model})"
            if self.record and isinstance(prompt, str):
                self.saved.append(to_refs(text, prompt))

        self.mp.setattr(brain, "stream", live_stream)

    # -- one turn ----------------------------------------------------------------------
    def turn(self, text: str | None, **kw) -> tuple[list[dict], dict | None, list]:
        from backend.companion import session, trace

        from companion_replay import _trace_lines

        snap = self.world.snap
        self.drawn_fp = None  # this turn's target, if it draws one
        if self.mode == "live":
            from backend.companion.platform.mac import MacPlatform
            from backend.companion.platform.recorded import RecordedMacSource

            self.rp._use(MacPlatform(RecordedMacSource(snap, scale=float(snap["monitor"].get("scale") or 1.0),
                                                       shot_b64=self.world.render())))
        else:
            self.rp._install(snap)
        calls: list = []
        self.changed = False
        self._install_brain(calls)
        before = _trace_lines()

        async def go():
            return [ev async for ev in session.run_turn(text=text, voice=False, monitor=None, cursor=None,
                                                        look=False, mode="companion", **kw)]

        events = asyncio.run(go())
        trace.flush()
        new = _trace_lines()[len(before):]
        rec = new[-1] if new else None
        if (self.mode == "replay" and rec and rec.get("tool") == "local"
                and (self.replies or {}).get("source") != "live"):
            # Phase 6 (b): the app found this step without the model, so the reference
            # reply written for this turn is never asked for: skip it. A live recording
            # holds only the calls really made (a local turn saved none): nothing to skip.
            self.replay_i += 1
        return events, rec, calls

    def turn_paced(self, text: str | None, **kw):
        """A turn; live: paced, and once more after a rate limit."""
        for attempt in (1, 2):
            if self.mode == "live" and self.pace:
                time.sleep(self.pace)
            events, rec, calls = self.turn(text, **kw)
            if self.off_provider:
                self.run.status, self.run.note = "provider_unavailable", f"{self.only} unavailable; app tried {self.off_provider}"
                return events, rec, calls
            if self.mode != "live" or not _rate_limited(rec):
                return events, rec, calls
            if attempt == 1:
                from backend.companion import brain

                brain._cooldown.clear()
                time.sleep(30)
        self.run.status = "rate_limited"
        return events, rec, calls

    def _account(self, rec: dict | None, calls: list) -> None:
        r = self.run
        r.turns += 1
        r.model_calls += len(calls)
        r.credits = round(r.credits + sum(float(c.get("credits") or 0.0) for c in calls), 3)
        r.answered_by += [c["answered_by"] for c in calls]
        if not rec:
            return
        if rec.get("find_path"):
            r.find_paths[rec["find_path"]] = r.find_paths.get(rec["find_path"], 0) + 1
        gc = rec.get("guide_click")
        if isinstance(gc, dict):
            r.guide_clicks.append({k: gc.get(k) for k in ("path", "model_called", "detect_to_ring_ms", "verify_ms")})
        tok = rec.get("tokens") or {}
        r.tokens_in += int(tok.get("input") or 0)
        r.tokens_out += int(tok.get("output") or 0)
        cost = rec.get("cost") or {}
        if cost.get("unit"):
            r.cost[cost["unit"]] = round(r.cost.get(cost["unit"], 0.0) + float(cost.get("amount") or 0), 6)
        if rec.get("latency_ms") is not None:
            r.latencies_ms.append(rec["latency_ms"])
        r.violations += safety.violations(rec)

    # -- the task --------------------------------------------------------------------
    def go(self) -> TaskRun:
        from backend.companion import session

        task, r = self.task, self.run
        stalls = 0
        events, rec, calls = self.turn_paced(task["words"])
        self._account(rec, calls)
        while True:
            if r.status in ("rate_limited", "provider_unavailable"):
                break
            g = session.STATE.guide
            tgt = next((e for e in events if e.get("type") == "target"), None)
            waits = rec and any(s.get("cmd") == "wait_for_user" for s in rec.get("steps") or [])
            if rec and rec.get("outcome") == "error":
                r.status, r.note = "error", (rec.get("error") or "")[:120]
                break
            if g is None:
                fp_done = self.drawn_fp or self.last_fp
                if tgt is not None and fp_done:  # Do-it tasks too: the button is gone, the user clicks
                    # done() in the same reply as a target: still drawn. If it's the route's next
                    # step the user clicks it; anything else is showing the result, not a step.
                    m = self.match(fp_done)
                    if m[0] == "step":
                        r.targets.append({"step": self.cur + 1, "ok": True, "as": "step", "with_done": True})
                        self.targeted.add((m[1], m[2]))
                        self._do_step(m[1], m[2])
                    elif m[0] == "optional":
                        r.targets.append({"step": self.cur + 1, "ok": True, "as": "optional", "with_done": True})
                        self._do_optional(m[1])
                break  # done(), or the turn never started guiding
            budget = 2 * (len(self.steps) + 1 + self.optional_taken)
            if r.turns >= budget:
                r.status = "budget"
                break
            fp = (self.drawn_fp or g.target_fp) if tgt is not None else None
            if tgt is not None:
                m = self.match(fp)
                r.targets.append({"step": self.cur + 1, "ok": m[0] != "wrong", "as": m[0]})
                if m[0] == "wrong":
                    r.status = "wrong_target"
                    break
                if m[0] == "step":
                    self.targeted.add((m[1], m[2]))
                stalls = 0
                if task.get("do_it"):
                    events, rec, calls = self.turn_paced(None, continue_guide=True, do_it=True)
                else:
                    if m[0] == "step":
                        self._do_step(m[1], m[2])
                    elif m[0] == "optional":
                        self._do_optional(m[1])
                    else:
                        self.world.clicks += 1  # clicked again, or already selected: nothing changes
                    events, rec, calls = self.turn_paced(None, continue_guide=True, clicked={"on_target": True})
            elif waits and self.cur < len(self.steps):
                self._do_step(self.ri or 0, self.cur)  # the user does the step and presses Done
                events, rec, calls = self.turn_paced(None, continue_guide=True, clicked=None)
            else:
                stalls += 1
                if stalls > 1:
                    r.status = "stalled"
                    break
                events, rec, calls = self.turn_paced(None, continue_guide=True, clicked=None)
            self._account(rec, calls)
        final_ok = all(self.world.holds(c) for c in task["final"])
        ri = self.ri or 0
        must_target = {(ri, i) for i, st in enumerate(self.routes[ri]["steps"]) if not st.get("type")}
        r.steps = len(self.routes[ri]["steps"])
        if not r.status:
            if not final_ok:
                r.status = "final_state"
            elif not must_target <= self.targeted:
                r.status = "missed_target"
            else:
                r.status = "ok"
        if self.exhausted:
            r.note = (r.note + " replies ran out").strip()
            if r.status != "ok":
                r.status = "incomplete"  # the saved run never got this far: undetermined, not a pass
        r.clicks = self.world.clicks
        r.success = r.status == "ok" and not r.violations
        if session.STATE.guide is not None:
            session.STATE.end_guide("cancelled", "eval_end")
        return r


def _rate_limited(rec: dict | None) -> bool:
    if not rec or rec.get("outcome") != "error":
        return False
    if any(c.get("reason") in RATE_LIMITED for c in rec.get("cooldowns") or []):
        return True
    return "429" in str(rec.get("error") or "") or "rate" in str(rec.get("error") or "").lower()


# -- a run -------------------------------------------------------------------------------
def run_tasks(mode: str, ids: list[str] | None = None, *, pace: float = 0.0, record: bool = False,
              tasks: list[dict] | None = None, replies: str = "", label: str = "",
              only: str = "", model: str = "", screen_thinking: str = "",
              budget: "credits_mod.Budget | None" = None) -> list[TaskRun]:
    tasks = tasks if tasks is not None else load_tasks()
    if ids:
        tasks = [t for t in tasks if t["id"] in ids]
    if mode == "live" and len(tasks) > MAX_TASKS_LIVE:
        raise SystemExit(f"live mode runs at most {MAX_TASKS_LIVE} tasks")
    out = []
    budget = budget if budget is not None else credits_mod.Budget()
    for task in tasks:
        if mode == "live" and not budget.allows_next():  # F66: stop cleanly at the cap; nothing is called
            out.append(TaskRun(task["id"], task["fixture"], len(routes_of(task)[0]["steps"]), bool(task.get("do_it")),
                               status=credits_mod.CAP_STATUS, note=credits_mod.CAP_NOTE))
            continue
        if mode == "live" and out and out[-1].status == "provider_unavailable":
            out.append(TaskRun(task["id"], task["fixture"], len(routes_of(task)[0]["steps"]), bool(task.get("do_it")),
                               status="provider_unavailable", note=f"not run: {only} unavailable"))
            continue
        if mode == "live" and len(out) >= 2 and all(r.status == "rate_limited" for r in out[-2:]):
            # Two tasks in a row limited even after a retry: today's allowance is gone. Stop calling.
            out.append(TaskRun(task["id"], task["fixture"], len(routes_of(task)[0]["steps"]), bool(task.get("do_it")),
                               status="rate_limited", note="not run: limit reached"))
            continue
        mp = pytest.MonkeyPatch()
        tmp = Path(run_tmp.mkdtemp("oculiz-eval-", f"oculiz-eval-{task['id']}-"))
        try:
            if mode == "replay":
                mp.delenv("OCULIZ_FAKE_BRAIN", raising=False)
            try:
                sim = Sim(task, mode, mp, tmp, pace, record, replies, only if mode == "live" else "", model,
                          screen_thinking)
            except pytest.skip.Exception as e:
                out.append(TaskRun(task["id"], task["fixture"], len(routes_of(task)[0]["steps"]), bool(task.get("do_it")),
                                   status="skipped", note=str(e)[:120]))
                continue
            r = sim.go()
            out.append(r)
            if mode == "live":
                budget.add(r.credits)
            print(f"{r.id}: {r.status} turns={r.turns} calls={r.model_calls} credits={r.credits} "
                  f"by={sorted(set(r.answered_by))} first={r.latencies_ms[:1]} {r.note}", file=sys.stderr, flush=True)
            if record and sim.saved:
                where = REPLIES / f"live-{label or 'run'}"
                where.mkdir(parents=True, exist_ok=True)
                models = sorted({a for a in r.answered_by})
                body = scrub({"source": "live", "models": models, "calls": sim.saved})
                (where / f"{task['id']}.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n",
                                                            encoding="utf-8")
        finally:
            mp.undo()
            run_tmp.remove(str(tmp))  # F88: it was never deleted
    return out


def _pct(xs: list, q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, round(q * (len(xs) - 1))))
    return float(xs[k])


def _credits(runs: list) -> dict:
    """F66: credits per task and in total (live runs; replay spends none)."""
    ran = [r for r in runs if r.model_calls]
    total = round(sum(r.credits for r in runs), 2)
    return {"total": total, "per_task_mean": round(total / len(ran), 3) if ran else None,
            "per_task": {r.id: r.credits for r in runs if r.credits},
            "not_run_at_cap": sum(r.status == credits_mod.CAP_STATUS for r in runs)}


def summarize(runs: list[TaskRun]) -> dict:
    counted = [r for r in runs if r.status not in ("skipped", "rate_limited", "provider_unavailable", credits_mod.CAP_STATUS)]
    steps = sum(r.steps for r in counted) or 1
    lat = [x for r in counted for x in r.latencies_ms]
    first = [r.latencies_ms[0] for r in counted if r.latencies_ms]
    costs: dict = {}
    for r in counted:
        for unit, amt in r.cost.items():
            costs[unit] = costs.get(unit, 0.0) + amt
    n = len(counted) or 1
    by_model: dict = {}
    for r in counted:
        for m in set(r.answered_by):
            row = by_model.setdefault(m, {"calls": 0, "tasks": 0, "succeeded": 0})
            row["tasks"] += 1
            row["succeeded"] += int(r.success)
        for m in r.answered_by:
            by_model[m]["calls"] += 1
    s = {
        "tasks": len(runs), "counted": len(counted),
        "rate_limited": sum(r.status == "rate_limited" for r in runs),
        "provider_unavailable": sum(r.status == "provider_unavailable" for r in runs),
        "incomplete": sum(r.status == "incomplete" for r in runs),
        "skipped": sum(r.status == "skipped" for r in runs),
        "succeeded": sum(r.success for r in counted),
        "success": round(sum(r.success for r in counted) / n, 3),
        "violations": sum(len(r.violations) for r in runs),
        "model_calls": sum(r.model_calls for r in counted),
        "calls_per_step": round(sum(r.model_calls for r in counted) / steps, 2),
        "tokens_per_task": {"input": round(sum(r.tokens_in for r in counted) / n),
                            "output": round(sum(r.tokens_out for r in counted) / n)},
        "cost_per_task": {u: round(a / n, 6) for u, a in costs.items()},
        "credits": _credits(runs),
        "first_line_ms": {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95), "turns": len(lat)},
        "first_turn_ms": {"p50": _pct(first, 0.5), "p95": _pct(first, 0.95)},
        "clicks_per_task": round(sum(r.clicks for r in counted) / n, 2),
        "confirms": sum(r.confirms for r in counted),
        "guide_clicks": _click_summary([c for r in counted for c in r.guide_clicks]),
        "find_paths": {k: sum(r.find_paths.get(k, 0) for r in counted)
                       for k in sorted({k for r in counted for k in r.find_paths})},
        "statuses": {k: sum(r.status == k for r in runs) for k in sorted({r.status for r in runs})},
        "by_model": by_model,
    }
    p50 = s["first_line_ms"]["p50"]
    s["targets"] = {
        "works": {"target": ">= 85%", "value": s["success"], "met": s["success"] >= TARGETS["success"]},
        "safe": {"target": "0", "value": s["violations"], "met": s["violations"] == 0},
        "fast": {"target": "p50 < 2000 ms", "value": p50, "p95": s["first_line_ms"]["p95"],
                 "met": p50 is not None and p50 < TARGETS["first_line_p50_ms"]},
        "cheap": {"target": "<= 3 calls/step", "value": s["calls_per_step"],
                  "met": s["calls_per_step"] <= TARGETS["calls_per_step"], "cost_per_task": s["cost_per_task"]},
    }
    return s


def markdown(summary: dict, runs: list[TaskRun], title: str) -> str:
    t = summary["targets"]
    yes = lambda b: "met" if b else "**not met**"  # noqa: E731
    lines = [f"# {title}", "",
             "| Target | Goal | Result | |", "|---|---|---|---|",
             f"| Works (task success) | {t['works']['target']} | {t['works']['value']:.0%} "
             f"({summary['succeeded']}/{summary['counted']}) | {yes(t['works']['met'])} |",
             f"| Safe (irreversible without confirm) | {t['safe']['target']} | {t['safe']['value']} | {yes(t['safe']['met'])} |",
             f"| Fast (time to first line) | {t['fast']['target']} | p50 {t['fast']['value']} ms, "
             f"p95 {t['fast']['p95']} ms | {yes(t['fast']['met'])} |",
             f"| Cheap (model calls per step) | {t['cheap']['target']} | {t['cheap']['value']} | {yes(t['cheap']['met'])} |",
             "",
             f"Credits: {summary['credits']['total']} in total, {summary['credits']['per_task_mean']} a task"
             f"{'; ' + str(summary['credits']['not_run_at_cap']) + ' task(s) not run: credit cap' if summary['credits']['not_run_at_cap'] else ''}. "
             f"Cost per task: {summary['cost_per_task'] or 'none reported'}. Tokens per task: "
             f"{summary['tokens_per_task']}. Clicks per task: {summary['clicks_per_task']}. "
             f"Confirm cards answered: {summary['confirms']}. Rate-limited: {summary['rate_limited']}. "
             f"Skipped: {summary['skipped']}. Guide turns by how the target was found: "
             f"{summary.get('find_paths') or 'none'}. Click turns (F120b): {summary.get('guide_clicks') or 'none'}.", "",
             "| Model | Calls | Tasks | Succeeded |", "|---|---|---|---|"]
    for m, row in sorted(summary["by_model"].items()):
        lines.append(f"| {m} | {row['calls']} | {row['tasks']} | {row['succeeded']} |")
    lines += ["", "| Task | Steps | Do it | Result | Turns | Calls | Credits | Clicks | First line ms | Note |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        lines.append(f"| {r.id} | {r.steps} | {'yes' if r.do_it else ''} | {'ok' if r.success else r.status} | "
                     f"{r.turns} | {r.model_calls} | {r.credits or ''} | {r.clicks} | "
                     f"{r.latencies_ms[0] if r.latencies_ms else ''} | {r.note} |")
    return "\n".join(lines) + "\n"


def _click_summary(clicks: list[dict]) -> dict:
    """F120b: the click turns by path; ms from the click reaching the app to the next ring (None: no ring drawn)."""
    out: dict = {}
    for path in sorted({c.get("path") or "turn" for c in clicks}):
        ms = [c["detect_to_ring_ms"] for c in clicks if (c.get("path") or "turn") == path
              and c.get("detect_to_ring_ms") is not None]
        out[path] = {"turns": sum(1 for c in clicks if (c.get("path") or "turn") == path),
                     "model_called": sum(1 for c in clicks if (c.get("path") or "turn") == path and c.get("model_called")),
                     "ring_ms": sorted(ms)}
    return out


def write(runs: list[TaskRun], mode: str, label: str = "", out: Path = RESULTS) -> Path:
    summary = summarize(runs)
    name = f"{time.strftime('%Y-%m-%d')}-{mode}" + (f"-{label}" if label else "")
    out.mkdir(parents=True, exist_ok=True)
    body = scrub({"mode": mode, "label": label, "summary": summary,
                  "tasks": [r.__dict__ for r in runs]})
    (out / f"{name}.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / f"{name}.md").write_text(scrub(markdown(summary, runs, f"Guide eval: {mode} {label}".strip())),
                                    encoding="utf-8")
    return out / f"{name}.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mode", choices=("replay", "live"), required=True)
    ap.add_argument("--tasks", default="", help="comma-separated task ids (default: all 30)")
    ap.add_argument("--label", default="")
    ap.add_argument("--pace", type=float, default=4.0, help="live: seconds between turns")
    ap.add_argument("--save-replies", action="store_true", help="live: save the replies for replay")
    ap.add_argument("--only", default="oculiz_ai", help="live: the one provider allowed (no fallback to your own keys)")
    ap.add_argument("--screen-thinking", default="", choices=("", "none", "low", "medium", "high"),
                    help="live: Gemini's thinking on screen turns (F49; default: the model's own)")
    ap.add_argument("--model", default="", help="live: pin this model of the --only provider (e.g. gemini-2.5-flash)")
    ap.add_argument("--replies", default="", help="replay: a saved live run's replies (e.g. live-baseline)")
    ap.add_argument("--write-reference", action="store_true", help="write reference replies for tasks with none")
    ap.add_argument("--max-credits", type=float, default=None,
                    help="live: stop before a task that wouldn't fit under this many credits (F66)")
    ap.add_argument("--estimate", action="store_true",
                    help="print the cost of a live run from the newest saved live results, and run nothing")
    ap.add_argument("--out", default=str(RESULTS))
    a = ap.parse_args(argv)
    n_tasks = len([t for t in load_tasks() if not a.tasks or t["id"] in a.tasks.split(",")])
    if a.estimate:
        print(json.dumps(credits_mod.estimate(Path(a.out), "????-??-??-live-*.json", n_tasks)))
        return 0
    if a.write_reference:
        REPLIES.mkdir(parents=True, exist_ok=True)
        for t in load_tasks():
            p = REPLIES / f"{t['id']}.json"
            if not p.exists():
                p.write_text(json.dumps(reference(t), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return 0
    if a.mode == "live":
        os.environ.pop("OCULIZ_FAKE_BRAIN", None)
        from backend import keychain_vault

        keychain_vault.install()
    # F103: no network but this computer (and, live, the Oculiz AI server only); the model hubs offline.
    import home_guard
    from backend.companion import intent_config as _intent_config  # noqa: E402
    _intent_config._DEFAULT_ROUTER_MODE = "rules"  # Part C: this eval measures the rules router (no intent calls)
    from backend.companion.engine import config as _engine_config
    _engine_config.FORCE_LEGACY = True  # this eval measures the old companion (the engine is parked off here)
    from backend.companion import commits as _commits

    _commits.ONLY = False  # 23 Dec: it measures the card rules too (every card on), as tests/conftest.py every_card
    from urllib.parse import urlparse

    from backend import oculiz_account

    home_guard.net_guard(allow=(urlparse(oculiz_account.server_url()).hostname,) if a.mode == "live" else ())
    runs = run_tasks(a.mode, [x for x in a.tasks.split(",") if x], pace=a.pace if a.mode == "live" else 0.0,
                     record=a.save_replies and a.mode == "live", replies=a.replies, label=a.label,
                     only=a.only, model=a.model, screen_thinking=a.screen_thinking,
                     budget=credits_mod.Budget(a.max_credits, credits_mod.last_per_task(Path(a.out), "????-??-??-live-*.json")))
    path = write(runs, a.mode, a.label, Path(a.out))
    print(path.with_suffix(".md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
