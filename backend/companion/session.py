"""One companion turn, end to end, as a stream of events for the overlay.

    key up -> transcript -> (only if the question is about the screen:
    screenshot + controls) -> model streams lines -> each say() is spoken
    while its marks are drawn -> follow-ups / next step

Privacy: nothing is captured unless the question needs the screen
(intent.needs_screen), the user is being guided, or they said yes / tapped
"Look at my screen" after Oculiz asked (need_screen).

Events (dicts with a "type"):
  status      {state: transcribing|looking|thinking|speaking|idle}
  heard       {text}                       what the user said
  shot        {w, h, monitor}              the coordinate space of every mark
  line        {id, text}                   a spoken line (marks follow it)
  mark        {line, kind, ...}            something to draw, in shot coords
  line_start  {id} / line_end {id}         the voice reached / finished a line
  step        {n, total}
  target      {line, x, y, w, h, label, screen:[x,y,w,h]}  click-to-continue
  wait_user   {label}
  next        {items}
  guide_done  {}
  handoff     {job, title}
  need_screen {question, reason}          Oculiz needs to look; the user decides
  notice      {message}
  error       {message}
  end         {guiding, title}
"""

from __future__ import annotations

import asyncio
import os
import json
import re
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field

from ..same_name import fold
from .. import paths
from .. import apps
from . import anchor, brain, debug_trace, intent, platform, profiles, router, router_fallback, script, snapshot, speech, task_file, tasks, trace
from . import guide_advance
from . import loop as agent_loop
from .terminal import words as files_words
from . import scope as scope_mod
from .platform import fingerprint, shared
from .platform.base import Monitor, Shot, monitor_at, scaled_size
from .recorder import shared as shared_recorder

HISTORY_IDLE_RESET_S = 15 * 60
# F26: a walkthrough nobody clicked, pressed Done on or "Do it for me"-ed for
# this long ends; asides don't keep it alive.
GUIDE_IDLE_END_S = 5 * 60
FAIL_LINES = agent_loop.FAIL_LINES  # F107: one line by code per failure cause
SETTLE_AFTER_CLICK_S = 0.45


class Guide:
    """A walkthrough under way. What the task context keeps (the goal, the
    plan and its current step, the steps clicked) lives on its task record
    (`rec`, phase 3); this object keeps only what the walkthrough needs
    while it runs: the target, its fingerprint, the app, repeats, the
    replayed skill, and when it was last touched."""

    def __init__(self, task: str = "", steps: list | None = None, target: dict | None = None,
                 target_fp: dict | None = None, app: str = "", plan: list | None = None, current: int = 0,
                 repeats: int = 0, skill: dict | None = None, skill_i: int = 0, skill_auto: bool = False,
                 skill_started: float = 0.0, skill_on_step: bool = False, skill_misses: int = 0,
                 trail: list | None = None, touched_at: float | None = None,
                 rec: tasks.TaskRecord | None = None) -> None:
        self.rec = rec if rec is not None else tasks.TaskRecord(task, "guide")
        self.steps: list = list(steps or [])  # labels of the steps left to the user (wait_for_user)
        self.target = target          # last target, shot coords + "screen" rect (for drawing only)
        self.target_fp = target_fp    # the target's fingerprint (C2): "Do it for me" finds it again by this
        self.app = app                # the app being guided (app id): followed to whichever display it opens on (F18)
        self.repeats = repeats        # times in a row the same step came back after a click (F24)
        # Replaying a taught skill: the skill, which step we're on, and whether
        # Oculiz clicks through on its own ("Do it for me").
        self.skill = skill
        self.skill_i = skill_i
        self.skill_auto = skill_auto
        self.skill_started = skill_started
        self.skill_on_step = skill_on_step  # the last target was the step's own control (not a detour)
        self.skill_misses = skill_misses
        self.touched_at = time.time() if touched_at is None else touched_at  # last click / Done / Do it for me (F26)
        self.look = None           # F120: guide_advance.Look of the last drawn step's screen (controls + geometry only)
        self.plan_meta: list = []  # F120: per plan step, what it expects (guide_advance), or None; parallel to plan
        self.plan_structured: bool = False  # F120: the plan came in the object form (the model named controls / changes)
        if plan:
            self.plan = plan
        if current:
            self.current = current
        for a in trail or []:
            self.add_trail(a)
        # Phase 5, escalation: steps handed to the user in this task (c, d, e
        # and F23/F24's), the step handed over now, and the Guide-mode offer (f).
        self.handovers = 0
        self.handed_step: int | None = None
        self.offered_guide_only = False
        self.guide_only = False
        self.ours_dialogs: frozenset = frozenset()  # dialogs our last action opened (sensitive.py)
        self.step_check = None  # phase 6 (c): the shown step's before-look and watch (guide_check.py)

    # -- on the task record --------------------------------------------------
    @property
    def task(self) -> str:
        return self.rec.goal  # the user's words

    @property
    def plan(self) -> list[str]:
        return [s.text for s in self.rec.steps]

    @plan.setter
    def plan(self, texts: list) -> None:
        self.rec.set_steps([str(x) for x in texts], by=self.rec.lead)

    @property
    def current(self) -> int:
        return self.rec.current

    @current.setter
    def current(self, n: int) -> None:
        self.rec.set_current(n, by=self.rec.lead)

    @property
    def trail(self) -> list[dict]:
        """What the walkthrough pointed at, so a finished one can be kept as a skill."""
        return tasks.trail_of(self.rec)

    def add_trail(self, action: dict) -> None:
        self.rec.add(tasks.step_entry(action))


@dataclass
class Prepared:
    """Context captured when the user started (key down / opened the type box),
    before Oculiz's own UI could take focus."""
    window: dict
    monitor: Monitor | None
    cursor: tuple[int, int] | None
    shot: Shot | None = None
    under: dict | None = None  # the app window under the mouse (often what "this" means)
    at: float = field(default_factory=time.time)


def _saved_choice() -> str:
    """The AI chosen last time (settings "companion_choice"), so a restart keeps it."""
    try:
        from .. import settings as _settings

        return str(_settings.load().get("companion_choice") or "auto")
    except Exception:
        return "auto"


class CompanionState:
    def __init__(self) -> None:
        self.history: list[dict] = []
        self.last_turn_at = 0.0
        self.last_look_at = 0.0  # when a turn last took a screenshot
        self.last_front: dict = {}  # Part B: the front app at the last turn (app id and title hash only)
        self.running_autopilot = None  # PR 2: (task id, title) while an Autopilot turn runs
        # The shared task context (phase 3): the active task, pending questions, the last 3 summaries.
        self.tasks = tasks.Store()
        self._guide: Guide | None = None
        self.prepared: Prepared | None = None
        self.speaker: speech.LineSpeaker | None = None
        self.cancel = threading.Event()
        self.turn_id = ""
        self.lock = threading.Lock()
        # Questions Oculiz asked that the next turn may answer live in the task
        # store (phase 3): "look" (need_screen's "Do you mean your screen?"),
        # "new_task" ("Stop that and ... instead?", F26) and "guide" (Look's
        # "Want me to walk you through it?", F16). The pending_* properties below read them.
        # The last real question asked, so "try again" can re-ask it (even
        # when that turn failed and never made it into the history).
        self.last_question: str = ""
        self.last_question_pill = ""  # the suggestion pill it was, if any: "try again" doesn't make it the user's
        # Which AI answers, chosen in the model picker or by voice ("switch to
        # Claude", "route to the best model"): "auto" (Oculiz AI first), "best",
        # or a tool id. Kept per mode, so Present and the companion each remember theirs.
        self.choice: dict[str, str] = {"companion": _saved_choice(), "present": "auto"}
        # Present mode: the last screenshot kept in the Library, and a tiny
        # fingerprint of it, so an unchanged screen isn't saved twice.
        self.present_last: tuple[bytes, str] | None = None
        # The last finished AI walkthrough, offered as a skill (last_trail reads its step entries).
        self._trail_rec: tasks.TaskRecord | None = None

    # -- pending questions (in the task store) -----------------------------
    def _pending(self, kind: str) -> str:
        p = self.tasks.peek(kind)
        return p.text if p else ""

    def _set_pending(self, kind: str, text: str) -> None:
        if text:
            self.tasks.ask(kind, text)
        else:
            self.tasks.pending.pop(kind, None)

    pending_look = property(lambda self: self._pending("look"), lambda self, v: self._set_pending("look", v))
    pending_new_task = property(lambda self: self._pending("new_task"),
                                lambda self, v: self._set_pending("new_task", v))
    pending_guide = property(lambda self: self._pending("guide"), lambda self, v: self._set_pending("guide", v))

    @property
    def pending_guide_at(self) -> float:
        p = self.tasks.peek("guide")
        return p.at if p else 0.0

    # -- the last finished walkthrough, as "Keep as skill" wants it ----------
    def keep_trail(self, rec: tasks.TaskRecord) -> None:
        self._trail_rec = rec

    @property
    def last_trail(self) -> dict | None:
        rec = self._trail_rec
        if rec is None:
            return None
        return {"task": rec.goal, "steps": tasks.trail_of(rec), "at": rec.active_at}

    @last_trail.setter
    def last_trail(self, value: None) -> None:
        if value is not None:
            raise ValueError("last_trail comes from a finished task: use keep_trail(record)")
        self._trail_rec = None

    # The walkthrough under way. Setting one makes its task the active task;
    # replacing or clearing it without end_guide() cancels its task ("replaced").
    @property
    def guide(self) -> Guide | None:
        return self._guide

    @guide.setter
    def guide(self, g: Guide | None) -> None:
        old = self._guide
        self._guide = g
        if old is not None and old is not g and old.rec is not None and (g is None or g.rec is not old.rec):
            self.tasks.end(old.rec, "cancelled", "replaced")
        if g is not None:
            self.tasks.adopt(g.rec)

    def resume_guide(self, rec: tasks.TaskRecord) -> None:
        """A walkthrough's task restored after a restart (task_file): its
        plan and step come back; the target is found again on the next look."""
        self._guide = Guide(rec=rec)

    def end_guide(self, state: str, reason: str) -> None:
        """End the walkthrough and its task: done, cancelled or expired, and why."""
        g, self._guide = self._guide, None
        if g is not None:
            from . import guide_check

            guide_check.stop(g)
        if g is not None and g.rec is not None:
            if g.app and not g.rec.app:
                g.rec.app = apps.name(g.app) or g.app
            self.tasks.end(g.rec, state, reason)

    def reset_if_idle(self) -> None:
        """At the start of a turn: a task left alone for 15 minutes expires
        (tasks.IDLE_EXPIRE_S), and so do the recent turns (as before)."""
        self.tasks.tick()
        if self._guide is not None and self._guide.rec.state != "active":
            self._guide = None  # its task just expired
        if time.time() - self.last_turn_at > HISTORY_IDLE_RESET_S:
            self.history.clear()
            if self._guide is not None:
                self.end_guide("expired", "idle")

    def stop(self) -> None:
        self.cancel.set()
        sp = self.speaker
        if sp is not None:
            sp.stop()


STATE = CompanionState()


def log(msg: str) -> None:
    try:
        with open(paths.data_dir() / "companion.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


# -- transcription -------------------------------------------------------------
CLEAR_NO_SPEECH = 0.6     # Whisper's own odds that a segment is no speech; above it, the line isn't clear
CLEAR_LOGPROB = -1.0      # a segment's average log-probability; below it, the words are a guess


def _warm_voice() -> None:
    """The user is talking: the answer will likely be spoken, so the natural voice gets ready meanwhile (if it's the
    voice in use)."""
    try:
        from . import speech
        from ..voice import natural

        if speech.provider() == "natural":
            natural.warm_soon()
    except Exception:
        pass


LAST_HEARD_VIA = ""  # "deepgram" or "whisper": which one heard the last words (the debug log's heard line), and why
                     # it was listened to again (hearing.other_script)


def transcribe(audio, hint_words: list[str] | None = None) -> str:
    return heard(audio, hint_words)[0]


def heard(audio, hint_words: list[str] | None = None) -> tuple[str, bool]:
    """The words, and whether every segment was heard clearly (task-context: only clear words widen a scope).
    F1: `hint_words` (hearing.for_turn: names on screen, open apps, the task's words) and the locale's style line (an
    Indian locale, worked out here) go only to the local speech-to-text, as Whisper's initial_prompt. The signature is
    unchanged (audio, hint_words): callers and test doubles keep working."""
    from . import hearing

    from .. import settings as app_settings
    from ..voice import stt

    if audio is None or audio.size == 0:
        return "", False
    from .wake import loudness_fix

    audio = loudness_fix(audio)
    from .. import priority

    chosen = app_settings.load().get("companion_language")
    lang = hearing.language(chosen)
    loc = hearing.os_locale()
    style_line = hearing.style(loc, chosen)
    # 22 Dec: Deepgram listens first (through the Oculiz server; the names on screen go with it as key terms), in the
    # language the user chose (hearing.listen_as). No answer in time, signed out or offline: Whisper on this computer,
    # as before. Words written in a script none of the user's languages uses are a mishearing (24 Dec: English in
    # Telugu letters): the same clip is heard once more in the chosen language, then by Whisper.
    from ..voice import cloud_stt

    global LAST_HEARD_VIA
    note = ""
    for listen in dict.fromkeys((hearing.listen_as(loc, chosen), lang)):
        got = cloud_stt.transcribe(audio, hint_words, language=listen) if listen else None
        if got is None:
            break
        strange = hearing.other_script(got.text, chosen)
        if not strange:
            LAST_HEARD_VIA = "deepgram" + note
            return got.text, got.clear
        note = f", again after {strange.title()} letters"
    LAST_HEARD_VIA = "whisper" + note
    _warm_voice()
    model = stt._get_model()
    with priority.interactive():
        segments, _info = model.transcribe(
            audio, language=hearing.whisper_language(chosen), vad_filter=True, **stt.FAST,
            initial_prompt=hearing.prompt(list(hint_words or []), style_line),
        )
        segs = list(segments)
    clear = bool(segs) and all(getattr(s, "no_speech_prob", 1.0) <= CLEAR_NO_SPEECH
                               and getattr(s, "avg_logprob", -9.0) >= CLEAR_LOGPROB for s in segs)
    text = " ".join(s.text.strip() for s in segs).strip()
    if hearing.other_script(text, chosen):
        return "", False  # not the user's words, whoever heard them: "I didn't catch that"
    return text, clear


# -- preparing ----------------------------------------------------------------
def prepare(monitor: dict | None, cursor: list | None, with_shot: bool = False) -> Prepared:
    """Remember the user's window (and optionally take the screenshot now)."""
    P = platform.get()
    mon = Monitor.from_dict(monitor) if monitor else None
    cur = (int(cursor[0]), int(cursor[1])) if cursor else P.cursor()
    if mon is None:
        mon = monitor_at(*cur, P.displays())
    try:
        wins = P.windows(area=(mon.x, mon.y, mon.w, mon.h) if mon else None, point=cur)
        prep = Prepared(window=wins.front, monitor=mon, cursor=cur, under=wins.under if wins.under.get("hwnd") else None)
    except Exception:
        prep = Prepared(window={}, monitor=mon, cursor=cur)
    if with_shot:
        from .engine import private

        prep.shot = private.shield(P.capture(mon), prep.window)  # Freefall parity: Private mode
    STATE.prepared = prep
    return prep


def _contains(a: list | None, b: list | None) -> bool:
    return bool(a and b) and a[0] <= b[0] and a[1] <= b[1] and b[0] + b[2] <= a[0] + a[2] and b[1] + b[3] <= a[1] + a[3]


def _front_group(wins: list[dict], prep: Prepared) -> list[dict]:
    """F61: the user's windows only: the one under the mouse and the active
    one (what "this"/"here" can mean; F38 guides in the active app when the
    mouse rests on another), each with the parts of it that are windows of
    their own (a browser's toolbar strip, a sheet and the document it belongs
    to: same app, one inside the other), plus any open menu or popup. Any
    other window in the stack, even one of the same app behind the front
    one, is left out: its controls are never the target."""
    ids = [w.get("hwnd") for w in wins]
    anchors = [w for w in (prep.under, prep.window) if (w or {}).get("hwnd") and w.get("hwnd") in ids]
    if not anchors:
        anchors = [w for w in wins if not w.get("popup")][:1]
    if not anchors or not all(a.get("rect") for a in anchors):
        return wins

    def part_of(w: dict, a: dict) -> bool:
        if w.get("hwnd") == a.get("hwnd"):
            return True
        same = str(w.get("process") or w.get("app") or "") == str(a.get("process") or a.get("app") or "")
        return same and (_contains(a["rect"], w.get("rect")) or _contains(w.get("rect"), a["rect"]))

    return [w for w in wins if w.get("popup") or any(part_of(w, a) for a in anchors)]


def _raw_controls(prep: Prepared, query: str = "", rec: "snapshot.Recorder | None" = None) -> list[dict]:
    """Controls (physical pixels) of the window under the mouse and the active
    window, on the user's display, with their menu bar, sheets and strips and
    any open menu (F61: never a separate window behind them). The window under
    the mouse comes first: it's what "this"/"here" usually means, and the
    active window may be another app. Controls the question names are kept
    first when there are too many."""
    m = prep.monitor
    if m is None:
        return []
    bounds = (m.x, m.y, m.w, m.h)
    # Topmost windows on this display (z-order), plus the one under the mouse
    # and the active one if they aren't among them.
    P = platform.get()
    try:
        wins = P.windows(area=bounds)
        stack, popups = wins.stack[:3], wins.popups[:2]  # popups: an open menu, dropdown or picker
    except Exception:
        stack, popups = [], []
    if rec is not None:
        rec.stack, rec.popups = [dict(w) for w in stack], [dict(w) for w in popups]
        try:  # every display and window, for full-screen and two-display fixtures (F17/F18)
            everything = P.windows()
            rec.displays = [m.to_dict() for m in everything.displays]
            rec.all_windows = [dict(w) for w in [*everything.popups, *everything.stack]]
            rec.off_screen = [dict(w) for w in getattr(P, "other_spaces", lambda: [])()]
        except Exception:
            pass
    wins: list[dict] = []
    for w in [*popups, *stack, prep.under, prep.window]:
        h = (w or {}).get("hwnd") or 0
        if h and h not in [x["hwnd"] for x in wins] and len(wins) < 3 + len(popups):
            wins.append(w)
    wins = _front_group(wins, prep)
    surfaces = _shell_surfaces(P, bounds, prep, query)
    # The taskbar stays on top of app windows; the desktop is under all of them.
    popped = [w for w in wins if w.get("popup")]
    wins = (popped + [w for w in surfaces if w["surface"] == "taskbar"] + [w for w in wins if not w.get("popup")]
            + [w for w in surfaces if w["surface"] == "desktop"])
    t0 = time.perf_counter()

    def read(i: int, w: dict) -> list[dict]:
        t = time.perf_counter()
        first = not w.get("popup") and not w.get("surface") and not any(
            x.get("popup") for x in wins[:i]) and not any(not x.get("popup") and not x.get("surface") for x in wins[:i])
        raw = P.snapshot(w, bounds, timeout=0.6 if w.get("popup") else 2.0 if first else
                         1.2 if w.get("surface") == "desktop" else 0.6,
                         keep_unnamed=bool(w.get("popup")))
        if rec is not None:
            rec.got_elements(w["hwnd"], raw)
        raw = fingerprint.tag_paths([dict(c) for c in raw], w)  # C2: each control's place, for find()
        for c in raw:
            c.setdefault("app", str(w.get("process") or w.get("app") or ""))  # F38: the window it came from
        if w.get("popup"):
            for c in raw:
                c["popup"] = True
        if first and len(raw) < 6 and time.perf_counter() - t < 0.8:
            # Browsers and web-based apps build their accessibility tree on
            # the first request: ask once more and keep the better answer.
            again = P.snapshot(w, bounds, timeout=1.0)
            if rec is not None:
                rec.got_elements(w["hwnd"], again)
            if len(again) > len(raw):
                raw = fingerprint.tag_paths([dict(c) for c in again], w)
        return raw

    results = [read(i, w) for i, w in enumerate(wins)]
    out: list[dict] = []
    names = []
    above: list[list[int]] = []
    chrome = {"minimise", "minimize", "maximise", "maximize", "restore", "restore down", "close", "system"}
    for w, raw in zip(wins, results):
        # The window frame's own buttons are never what someone needs help with.
        if w.get("rect"):
            top = w["rect"][1]
            raw = [c for c in raw if not ((c.get("name") or "").strip().lower() in chrome and c["rect"][1] < top + 48)]
        # Controls covered by a window above this one aren't visible: skip them.
        raw = [c for c in raw if not any(
            r[0] <= c["rect"][0] + c["rect"][2] / 2 < r[0] + r[2] and r[1] <= c["rect"][1] + c["rect"][3] / 2 < r[1] + r[3]
            for r in above)]
        out.extend(raw)
        names.append(f"{len(raw)} from {w.get('process') or '?'}")
        if w.get("rect"):
            above.append(w["rect"])
    log(f"controls: {', '.join(names) or 'no window'} in {round((time.perf_counter() - t0) * 1000)} ms")
    return shared.prioritise(out, query, shared.MAX_ELEMENTS)


_DESKTOP_WORDS = re.compile(r"\b(desktop|recycle bin|shortcut|icons? on (?:my|the) screen)\b", re.I)


def _shell_surfaces(P, bounds, prep: Prepared, query: str) -> list[dict]:
    """The taskbar, and the desktop's icons when the mouse is on the desktop or the words are about it."""
    read = getattr(P, "shell_surfaces", None)
    if read is None:
        return []
    try:
        on_desktop = not (prep.under or {}).get("hwnd")
        return read(bounds, desktop=on_desktop or bool(_DESKTOP_WORDS.search(query or "")))
    except Exception:  # noqa: BLE001 - extra controls only: the turn goes on without them
        return []


def _skill_fast(prep: Prepared, step: dict):
    """A replayed skill step, the quick way: read only the taught app's
    windows (and any open menu), match the recorded control, and skip the
    screenshot (nothing needs to look at pixels). None when the control isn't
    there; the normal look (screenshot + AI) takes over then."""
    from .. import skills as skills_mod

    m = prep.monitor
    if m is None:
        return None
    bounds = (m.x, m.y, m.w, m.h)
    proc = (step.get("window") or {}).get("process") or ""
    P = platform.get()
    try:
        listed = P.windows(area=bounds)
        popups = listed.popups[:2]
        # F12: the same app whatever key the skill was saved with ("explorer.exe" on an old Mac skill is Finder).
        wins = [w for w in listed.stack[:8] if apps.same(w.get("process") or w.get("app") or "", proc)][:2]
    except Exception:
        return None
    if not wins and not popups:
        return None
    raw: list[dict] = []
    for w in [*popups, *wins]:
        try:
            raw += fingerprint.tag_paths(P.snapshot(w, bounds, timeout=0.6 if w.get("popup") else 1.2,
                                                    keep_unnamed=bool(w.get("popup"))), w)
        except Exception:
            continue
    if not raw:
        return None
    sw, sh = scaled_size(m.w, m.h)
    shot = Shot(b64="", w=sw, h=sh, monitor=m)
    controls = _controls_for(prep, shot, raw)
    hit = skills_mod.match_control(step, controls)
    return (shot, controls, hit) if hit is not None else None


def _fingerprint(jpeg: bytes) -> bytes:
    """A 32x18 greyscale thumbnail: enough to tell whether the screen changed."""
    import io

    from PIL import Image

    return Image.open(io.BytesIO(jpeg)).convert("L").resize((32, 18)).tobytes()


def _keep_present_shot(shot: Shot, question: str) -> str:
    """Save the screenshot a Present-mode question was asked about to the
    Library (shown with the question in the chat afterwards). If the screen
    hasn't changed since the last question, reuse that one instead of saving
    the same picture again. Returns the Library id ("" on failure)."""
    import base64

    try:
        jpeg = base64.b64decode(shot.b64)
        fp = _fingerprint(jpeg)
        last = STATE.present_last
        if last and len(last[0]) == len(fp):
            diff = sum(abs(a - b) for a, b in zip(fp, last[0])) / len(fp)
            if diff < 4:  # same screen (a blinking cursor or clock tick doesn't count)
                return last[1]
        from .. import hub

        entry = hub.lib_save(time.strftime("Screen %Y-%m-%d %H-%M-%S.jpg"), jpeg, source="upload",
                             origin="present", prompt=question or "")
        STATE.present_last = (fp, entry["id"])
        return entry["id"]
    except Exception as e:
        log(f"present screenshot not kept: {e!r}")
        return ""


def pick_display(windows, app: str):
    """The display holding the guided app's frontmost window (F18): its
    Monitor, or None when the app has no window on screen."""
    mine = [w for w in [windows.front, *windows.stack]
            if w.get("rect") and apps.same(w.get("process") or w.get("app") or "", app)]
    if not mine:
        return None
    idx = mine[0].get("display", 0)
    return next((m for m in windows.displays if m.index == idx), None)


def _follow_guided(prep: Prepared, guide) -> "Monitor | str | None":
    """Where the walkthrough's app is now: a different display to look at,
    "space" when its only windows are on another Space (macOS can't capture
    those, and Oculiz never switches Spaces), or None to stay put."""
    app = getattr(guide, "app", "") if guide is not None else ""
    if not app:
        return None
    P = platform.get()
    try:
        wins = P.windows()
    except Exception:
        return None
    mon = pick_display(wins, app)
    if mon is None:
        others = [w for w in getattr(P, "other_spaces", lambda: [])()
                  if apps.same(w.get("process") or w.get("app") or "", app)]
        return "space" if others else None
    cur = prep.monitor
    if cur is not None and (mon.x, mon.y, mon.w, mon.h) == (cur.x, cur.y, cur.w, cur.h):
        return None
    return mon


def _focus_window(prep: Prepared) -> dict:
    """The app window this answer is about (not Oculiz's own windows): the
    overlay hides its marks while the user is in another window or tab."""
    import os

    me = fold(os.path.basename(sys.executable))
    for w in (prep.window, prep.under):
        proc = (w or {}).get("process") or ""
        if w and w.get("hwnd") and apps.canonical(proc or w.get("app") or "") not in apps.OWN and fold(proc) != me:
            return {"hwnd": w["hwnd"], "title": w.get("title") or "", "process": w.get("process") or ""}
    return {}


def _controls_for(prep: Prepared, shot: Shot, raw: list[dict] | None = None) -> list[dict]:
    """The controls, numbered, in screenshot coordinates."""
    if raw is None:
        raw = _raw_controls(prep)
    out = []
    for i, c in enumerate(raw, 1):
        x, y, w, h = c["rect"]
        sx, sy = shot.to_shot(x, y)
        out.append({**c, "id": i, "rect": [round(sx), round(sy), round(w / shot.sx), round(h / shot.sy)]})
    return out


# A screenshot older than this when its mark is drawn is checked again at the target (the model took a while).
STALE_S = 2.5


def _snap(cmd: script.Command, shot: Shot, controls: list[dict] | None = None) -> dict:
    """The one gate every ring, target and point passes before it is drawn: the mark's box, and how it is known
    (source): "control" (the computer's own control list or hit-test), "choice" (several controls carry that very
    name: "choices" lists them), "text" (that text read on the screen),
    "guess" (the model's numbers, nothing confirms them) or "none" (numbers off the screen: draw nothing).
    Only "control" marks are snapped, so only those can ever be clicked for the user."""
    a = dict(cmd.args)
    if cmd.cmd not in ("ring", "target", "point"):
        return a
    if a.get("snapped") or a.get("source") == "control":
        if a.get("snapped") and _moved(a, shot, controls):
            a.update(snapped=False, source="guess")
        else:
            a.setdefault("source", "control")
        return a  # by control number or by its name: already exact
    point = cmd.cmd == "point"
    offscreen = bool(a.get("offscreen"))
    if point:
        cx, cy = a["x"], a["y"]
        box = (cx - 12.0, cy - 12.0, 24.0, 24.0)
    else:
        box = (a["x"], a["y"], a["w"], a["h"])
        cx, cy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    if not offscreen:
        # The model copied an exact box from the CONTROLS list: already right.
        # (Re-snapping could only make it worse, e.g. onto a popup from another
        # app that happens to cover that spot.)
        for c in [] if point else controls or []:
            if shared.iou(box, tuple(c["rect"])) >= 0.8:
                a.update(snapped=True, source="control")
                return a
        real = platform.get().element_at(*shot.to_screen(cx, cy))
        if real:
            rx, ry, rw, rh = real["rect"]
            sx, sy = shot.to_shot(rx, ry)
            real_shot = (sx, sy, rw / shot.sx, rh / shot.sy)
            # Under the spot, the right size, and not named as something else: a ring around "Share" labelled
            # "Print" stays where the model put it unless the two boxes are all but the same.
            agree = script.names_agree(a.get("label", ""), real.get("name", ""))
            if (agree is not False and shared.should_snap(box, real_shot)) or shared.iou(box, real_shot) >= 0.8:
                if point:
                    a.update(x=round(real_shot[0] + real_shot[2] / 2, 1), y=round(real_shot[1] + real_shot[3] / 2, 1))
                else:
                    a.update(x=round(real_shot[0], 1), y=round(real_shot[1], 1),
                             w=round(real_shot[2], 1), h=round(real_shot[3], 1), snapped=True)
                a["source"] = "control"
                return a
    same = [] if point else script.twins(a.get("label", ""), controls or [])
    if same:
        boxes = [dict(zip(("x", "y", "w", "h"), (round(float(v), 1) for v in c["rect"]))) for c in same]
        a.update(boxes[0], choices=boxes, source="choice")
        a.pop("offscreen", None)
        return a
    found = _by_text(a.get("label", ""), shot, None if offscreen else (cx, cy))
    if found:
        x, y, w, h = (round(float(v), 1) for v in found)
        if point:
            a.update(x=round(x + w / 2, 1), y=round(y + h / 2, 1))
        else:
            a.update(x=x, y=y, w=w, h=h)
        a.pop("offscreen", None)
        a["source"] = "text"
        return a
    a["source"] = "none" if offscreen else "guess"
    return a


def _by_text(label: str, shot: Shot, near: tuple[float, float] | None):
    """Where the label's own words are written on the screen (read on this computer), or None."""
    from . import ocr

    index = ocr.for_shot(shot)
    return index.find(label, near) if index is not None and label else None


def _moved(a: dict, shot: Shot, controls: list[dict] | None) -> bool:
    """The screen changed under a confirmed target while the model was thinking: something else, somewhere
    else, is at its centre now."""
    if shot is None or time.time() - shot.taken_at < STALE_S or a.get("control") is None:
        return False
    ctl = next((c for c in controls or [] if c.get("id") == a.get("control")), None)
    if ctl is None or not ctl.get("name"):
        return False
    box = tuple(ctl["rect"])
    real = platform.get().element_at(*shot.to_screen(box[0] + box[2] / 2, box[1] + box[3] / 2))
    if not real or script.names_agree(ctl["name"], real.get("name", "")) is not False:
        return False
    rx, ry, rw, rh = real["rect"]
    sx, sy = shot.to_shot(rx, ry)
    return shared.iou(box, (sx, sy, rw / shot.sx, rh / shot.sy)) < 0.2


_GENERIC_NAMES = {"close", "minimise", "minimize", "maximise", "maximize", "restore", "system", "back", "forward",
                  "more", "menu", "ok", "yes", "no", "open", "new", "edit", "view", "help", "home", "search", "go"}


def _control_named_in(text: str, controls: list[dict]) -> dict | None:
    """The on-screen control a spoken line talks about, by name ("click
    'Save'", "the Terminal tab"). Longest name wins; very generic words only
    count when they're quoted."""
    import re as _re

    low = (text or "").lower()
    if not low:
        return None
    quoted = {q.strip().lower() for q in _re.findall(r"[\"'“‘]([^\"'”’]{2,60})[\"'”’]", text)}
    best = None
    for c in controls:
        name = (c.get("name") or "").strip()
        n = name.lower()
        if len(n) < 3 or len(n) > 60:
            continue
        if n in _GENERIC_NAMES and n not in quoted:
            continue
        if _re.search(r"(?<![\w])" + _re.escape(n) + r"(?![\w])", low):
            if best is None or len(n) > len(best["name"]):
                best = c
    if best is not None:
        same = best["name"].strip().lower()
        twins = [c for c in controls if (c.get("name") or "").strip().lower() == same and c is not best
                 and shared.iou(tuple(c["rect"]), tuple(best["rect"])) < 0.8]
        if twins:
            return None  # two things go by that name: ringing one would be a coin toss
    return best


def _screen_rect(a: dict, shot: Shot) -> list[float]:
    x, y = shot.to_screen(a["x"], a["y"])
    return [round(x), round(y), round(a["w"] * shot.sx), round(a["h"] * shot.sy)]


def _set_clipboard(text: str) -> bool:
    return platform.get().input("clipboard", text=text)


# -- the turn ----------------------------------------------------------------
@dataclass
class TurnInput:
    """One request from the overlay (routes.TurnBody, or a test)."""
    text: str | None = None
    voice: bool = False
    monitor: dict | None = None
    cursor: list | None = None
    continue_guide: bool = False   # the user clicked (or pressed Done on) a guided step
    clicked: dict | None = None
    look: bool = False             # the user said Oculiz may look at the screen for this question
    mode: str = "companion"        # "companion" (points and guides) or "present" (looks, answers, never draws)
    skill: str = ""                # run a taught skill (its id)
    auto: bool = False             # ...clicking through on its own ("Do it for me")
    do_it: bool = False            # "Do it for me" on a guided step
    suggested: bool = False        # a follow-up pill the model wrote, clicked: never widens a task's scope


def _input_kind(inp: "TurnInput") -> str:
    """PR I: how the words came: voice, a follow-up pill, a card or a guided step (a click), else typed."""
    if inp.voice:
        return "voice"
    if inp.suggested:
        return "pill"
    if inp.continue_guide or inp.do_it or inp.clicked or inp.skill:
        return "card"
    return "typed"


def _debug_event(turn_id: str, ev: dict) -> None:
    try:
        t = ev.get("type")
        if t in ("line", "error", "toast", "notice") and (ev.get("text") or ev.get("message")):
            debug_trace.said(str(ev.get("text") or ev.get("message")), request_id=turn_id)
        elif t == "confirm" and ev.get("id"):
            debug_trace.card(str(ev["id"]), ev, request_id=turn_id)
    except Exception:
        pass


async def run_turn(**kw):
    """The same as handle(TurnInput(...)); kept for callers that pass keywords."""
    async for ev in handle(TurnInput(**kw)):
        yield ev


async def handle(inp: TurnInput):
    """Async generator of event dicts for one request: sets up the turn, its
    trace and its stream; _request does the work."""
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    t0 = time.perf_counter()
    timings: dict[str, int] = {}

    def mark_time(name: str) -> None:
        timings[name] = round((time.perf_counter() - t0) * 1000)

    # A new turn interrupts whatever was being said (and an Autopilot run: PR 2 says so if the turn is a new task).
    interrupted = STATE.running_autopilot
    STATE.stop()
    STATE.cancel = threading.Event()
    cancel = STATE.cancel
    STATE.turn_id = turn_id = uuid.uuid4().hex[:10]
    task_file.start(STATE)  # the saved task, once per process; every change saved from now on
    STATE.reset_if_idle()
    # The turn's trace: one line, written off the hot path when the turn ends.
    tr = trace.Trace(turn_id, inp.mode, inp.voice, t0=t0)
    tinfo: dict = {"outcome": "", "error": "", "called": False, "prompt_chars": 0, "output_chars": 0,
                   "dropped": 0, "saw": False}

    said_lines: list[str] = []

    def emit(ev: dict) -> None:
        if ev.get("type") == "line" and ev.get("text"):
            said_lines.append(str(ev["text"]))
        _debug_event(turn_id, ev)  # PR I: lines, errors and cards, in full (debug trace only)
        loop.call_soon_threadsafe(q.put_nowait, ev)

    def on_voice(kind: str, line_id: str) -> None:
        if kind in ("start", "end"):
            emit({"type": f"line_{kind}", "id": line_id})

    turn = agent_loop.Turn(turn_id=turn_id, mode=inp.mode, voice=inp.voice, emit=emit, on_voice=on_voice,
                           mark_time=mark_time, timings=timings, tr=tr, tinfo=tinfo, meter={}, cancel=cancel,
                           snap_rec=snapshot.Recorder() if snapshot.enabled() else None, reply_parts=[],
                           text=inp.text, continue_guide=inp.continue_guide, clicked=inp.clicked,
                           present=inp.mode == "present", do_it=inp.do_it, skill_auto=bool(inp.auto),
                           said_lines=said_lines)
    turn.interrupted = interrupted
    debug_trace.begin_turn(turn_id, turn, inp.text or "", _input_kind(inp), t0=t0)  # PR I: the user's exact words

    async def produce() -> None:
        try:
            await _request(turn, inp)
        except asyncio.CancelledError:
            tinfo["outcome"] = "cancelled"
            raise
        except Exception as e:  # any model/provider error, in plain words
            msg = str(e)
            if hasattr(e, "detail"):
                msg = getattr(e, "detail") or msg
            log(f"turn {turn_id} failed: {e!r}")
            _activity(turn.user_text or (inp.text or ""), turn.tool, turn.model, "error",
                      timings, turn.shot is not None, inp.voice, inp.continue_guide, error=_friendly_error(msg, e))
            said = _friendly_error(msg, e)
            if turn.start_plan and agent_loop.plan_waiting(STATE.guide):
                # F107: a start that failed: the panel goes back to the plan, and the line says so.
                emit({"type": "plan", "steps": STATE.guide.plan, "current": 0})
                said = f"{said} {agent_loop.PLAN_KEPT}"
            emit({"type": "error", "message": said})
            tinfo["outcome"] = "error"
            tinfo["error"] = said
        finally:
            if turn.speaker is not None and cancel.is_set():
                turn.speaker.stop()
            try:
                outcome = "cancelled" if cancel.is_set() else (tinfo["outcome"] or "answered")
                _write_log(turn, inp, said_lines)  # follow-ups PR 1: the one writer, every lane (memory only)
                _settle_task(turn, outcome)
                tr.task(turn.task, STATE.tasks)
                tr.finish(outcome, timings=timings, meter=turn.meter, prompt_chars=tinfo["prompt_chars"],
                          output_chars=tinfo["output_chars"], called_model=tinfo["called"],
                          error=tinfo["error"], saw_screen=tinfo["saw"], dropped=tinfo["dropped"])
                tr.submit()  # queued for the writer thread: never waits on the disk
                debug_trace.end(turn_id, outcome, tr.rec.get("latency_ms"))
            except Exception:
                pass
            emit({"type": "end", "guiding": bool(STATE.guide) and turn.guiding_after, "title": turn.title,
                  "timings": timings})

    task = asyncio.create_task(produce())
    try:
        while True:
            ev = await q.get()
            yield ev
            if ev.get("type") == "end":
                break
    finally:
        if not task.done():
            STATE.stop()
            task.cancel()


def _settle_task(turn: "agent_loop.Turn", outcome: str) -> None:
    """A turn that ended without an answer leaves no task hanging: an error
    or Stop cancels it. A walkthrough's task lives on with the walkthrough;
    one sent to look first (look_now) is picked up by the next turn."""
    rec = turn.task
    if rec is None or rec.state != "active" or outcome in ("answered", "look_now", "unconfirmed"):
        return
    if STATE.guide is not None and STATE.guide.rec is rec:
        return
    if not turn.task_new:
        return  # F105: a Stop or an error in a later turn of a task leaves the task itself alone
    STATE.tasks.end(rec, "cancelled", "stopped" if outcome == "cancelled" else outcome)


async def _request(turn: "agent_loop.Turn", inp: TurnInput) -> None:
    """One request, in order: hear it, shortcuts, "Do it for me", the
    router, then the lead profile through the loop."""
    # What was captured when the user started (key down / type box opened)
    # belongs to this turn only; anything else (a follow-up pill, the next
    # guided step) looks at the screen afresh.
    prep, STATE.prepared = STATE.prepared, None
    if prep is None or time.time() - prep.at > 120 or inp.continue_guide:
        prep = await asyncio.to_thread(prepare, inp.monitor, inp.cursor)
        STATE.prepared = None
    turn.prep = prep

    heard = await _hear(turn, inp)
    if heard is None:
        return
    user_text, skill_start = heard
    turn.heard = user_text
    if (not inp.continue_guide and not skill_start and STATE.guide is not None and STATE.guide.target is not None
            and not turn.present and not inp.skill and guide_advance.advance_words(user_text)):
        # F120: "continue", "next", "done" alone while a step is showing: the same as pressing Done on it.
        inp.continue_guide = turn.continue_guide = True
        inp.text = turn.text = user_text = ""
        turn.clicked = inp.clicked = None
    # F105/F106: which task this turn belongs to, decided in code before anything is routed.
    user_text = await _resolve(turn, inp, user_text, skill_start)
    if user_text is None:
        return  # "new task" alone: the next request starts it
    STATE.tasks.asking_pill = turn.pill  # a question Oculiz asks back remembers whose words it is about
    shortcut = await _shortcuts(turn, inp, user_text, skill_start)
    if shortcut is None:
        return  # a shortcut answered
    user_text, skill_start = shortcut

    # The engine (Chetan, 16 Dec 2026): a free new request goes to the engine unless the legacy flag is on (Settings
    # → Engine). Shortcuts above still run first (stop, undo, model switch); the old companion below is parked.
    from .engine import entry as engine_entry

    if not skill_start and engine_entry.takes(turn, inp):
        await _engine_setup(turn, inp, user_text)
        await engine_entry.run(turn, HOST, user_text)
        return

    # F26: a walkthrough doesn't linger. Acting on it keeps it open; one left
    # alone for GUIDE_IDLE_END_S ends before this request is routed.
    if STATE.guide is not None:
        if inp.continue_guide:
            STATE.guide.touched_at = time.time()
        elif time.time() - STATE.guide.touched_at > GUIDE_IDLE_END_S:
            _end_guide(turn, "idle")

    if inp.do_it and inp.continue_guide:
        # "Do it for me": click the step's target (through act()) before
        # anything else; unconfirmed, the turn stops and asks.
        if not await agent_loop.do_it_for_me(turn, HOST):
            return
    elif inp.continue_guide and STATE.guide is not None:
        STATE.guide.ours_dialogs = frozenset()  # the user did that step, not us
    if not inp.do_it and inp.continue_guide and STATE.guide is not None and STATE.guide.handed_step is not None:
        # Phase 5 (d): a step handed to the user. Their click off the ringed
        # control means the hand-off failed: ask. On it (or Done): carry on.
        if agent_loop.handoff_failed(turn.clicked):
            if not await agent_loop.stuck(turn, HOST, "off_target"):
                return
        else:
            STATE.guide.handed_step = None

    # Replaying a taught skill: which step comes next, now that the user
    # (or "Do it for me") has done the last one?
    turn.skill_start = skill_start
    sg, skill_step = await agent_loop.advance_skill(turn, HOST)

    # The router (router.py): one lead profile, and whether to look.
    # Pending questions are answered by this turn or not at all (used up either way).
    pills_asked = {p.text: p.pill for p in STATE.tasks.pending.values() if p.pill}
    pending = STATE.tasks.take("look")
    pending_task = STATE.tasks.take("new_task")
    if not turn.present and sg is None and not inp.continue_guide and router.rules.start_plan(user_text):
        if not await _plan_to_start(turn):
            return  # F107: no plan to start from: said so, no model call
    # F16: a "yes" soon after Look offered a walkthrough starts Guide; anything else clears the offer.
    pending_guide = STATE.tasks.take("guide", max_age_s=router.rules.LOOK_FOLLOW_UP_S)
    req = _router_request(inp, user_text, skill_start, skill=sg is not None,
                          skill_finished=sg is not None and skill_step is None,
                          guide_active=STATE.guide is not None, pending_look=pending,
                          guide_goal=STATE.guide.task if STATE.guide is not None else "",
                          pending_new_task=pending_task, pending_guide=pending_guide,
                          has_history=bool(STATE.history),
                          since_look_s=time.time() - STATE.last_look_at,
                          recent_tasks=tuple(STATE.tasks.recent), files_recent=_files_memory(turn),
                          files_automation=bool(getattr(_resolved_task(turn), "automation", "")),
                          plan_waiting=tuple(STATE.guide.plan) if agent_loop.plan_waiting(STATE.guide) else (),
                          autopilot=_autopilot_on(), autopilot_off=_autopilot_off_mode())
    route = router.route(req)
    turn.start_plan = route.rule == "words:start_plan"
    if route.text != user_text and route.text in pills_asked:  # "yes" to a question about a pill's request
        turn.pill = STATE.tasks.asking_pill = pills_asked[route.text]
    if route.rule == "words:this_file":
        # Phase 8: "open this file": Finder's or Explorer's selection when it is in front (read only),
        # else the screen (Look).
        sel = await asyncio.to_thread(_front_selection)
        if sel:
            turn.files_selection = sel
        else:
            turn.files_open_doc = await asyncio.to_thread(_front_document)
        if not sel and not turn.files_open_doc:
            route = router.Route(profile="look", capture=True, rule="words:this_file:look",
                                 capture_rule="words:this_file", text=route.text)
    # "add a total column", "chart qty against stop": with a spreadsheet or document in front, that is work on it
    # (Files), not something to point at on the screen.
    free = not (inp.look or inp.continue_guide or inp.mode == "present" or STATE.guide is not None or sg is not None)
    if free and not turn.files_open_doc and files_words.edits_document(route.text) \
            and route.profile in ("files", "look", "query"):
        turn.files_open_doc = await asyncio.to_thread(_front_document, route.text)
        if turn.files_open_doc and route.profile != "files":
            route = router.Route(profile="files", capture=False, rule="words:open_document",
                                 capture_rule="none:files", text=route.text)
    from . import intent_config

    if intent_config.intent_on() and _intent_eligible(turn, req, route, sg, pending, pending_task, pending_guide):
        route = await _intent_route(turn, req, route)
    if intent_config.intent_on():
        route = _answer_lane_route(turn, route, sg)  # Part D: no Query in intent mode; Look becomes Answer
    fallback = None
    kind = router.wants_fallback(req, route) if turn.intent is None or turn.intent.outcome != "label" else ""
    if kind:
        # F31: no rule could place it: one light-model label (2 s at most; never a cooldown).
        fallback = await router_fallback.classify(route.text, req.guide_goal if kind == "walkthrough" else "")
        route = router.with_label(req, route, fallback["label"], kind)
    turn.tr.router(stage=1, profile=route.profile, capture=route.capture, rule=route.rule,
                   capture_rule=route.capture_rule, routed=route.routed, fallback=fallback)
    if turn.intent is not None:
        _trace_intent(turn)
    if route.line:
        # Part A (F262): Autopilot is off: the code's line first. autopilot_off_mode "line": that's all (no model
        # call, nothing opened); "files": Files then does what opening can do, told so by code.
        turn.tr.step("autopilot", {}, result=SETTING_OFF_REASON)
        turn.tinfo["outcome"] = "answered"
        await _say_once(turn, "autopilot_off", route.line, 10)
        if route.profile != "files":
            return
        turn.files_note = router.rules.AUTOPILOT_OFF_FILES_NOTE
    if route.ends_guide:
        _end_guide(turn, "new_task")  # "yes": the new request replaces the walkthrough
    turn.task = _bind_task(turn, inp, route, sg)
    await _trace_front(turn)  # Part B: trace only
    turn.lists_before = len(getattr(turn.task, "lists", []) or []) if turn.task is not None else 0
    if turn.task is not None and turn.intent is not None and turn.intent.outcome == "label" and turn.intent.goal:
        turn.task.goal_now = turn.intent.goal  # follow-ups PR 2: the goal as it stands (memory only; first request kept)
    if turn.task is not None and turn.asked_lane:
        turn.task.asked_lanes.add(turn.asked_lane)  # guard (b): only from the user's own words, memory only
    if turn.task is not None and turn.task_new and getattr(turn, "handover_from", None) is not None:
        turn.task.handover = _handover_lines(turn.handover_from, turn.task.id)  # fenced as data in its packet
    if turn.task is not None and turn.intent is not None and turn.intent.screen_note and turn.intent_shot is not None:
        turn.task.set_screen_note(turn.intent.screen_note, turn.front)  # Part C: replaced, from the screenshot seen
    if turn.task is not None and turn.own_words and turn.heard:
        turn.task.add_user_words(turn.heard)  # F117: a link's data is the user's only when it is in these words
    if turn.task is not None:
        # F106: the overlay's task chip: this task's title, and "New task" when one starts.
        turn.emit({"type": "task", "title": turn.task.title, "new": turn.task_new,
                   "back": bool(turn.resolved is not None and turn.resolved.action == "back")})
    turn.one_action = route.rule == "words:action_on_screen"  # F16: look, act once, done
    turn.routed_guide = route.rule == "words:wants_send"
    if route.profile == "files":
        await _files_prep(turn, route.text, route.rule)
    if turn.task is not None:
        scope_mod.begin(turn.task)  # phase 4: what the user's words allow, once per task
        if not turn.task_new and route.text and route.profile != "files" and turn.task.scope.set_at:
            quick = scope_mod.from_rules(route.text)
            _widen(turn, quick)  # F105: a later turn's own words (obvious phrasings)
            if quick is None and turn.own_words and not turn.pill:
                # Live, 19 Dec: "drag to select the words ..." in a task begun with "write a letter" asked "Drag
                # across ...?": only obvious phrasings widened a later turn. Its words now get the same reading as a
                # first turn's, beside the plan; the gate waits for it only when it needs it.
                scope_mod.widen_later(turn.task, route.text,
                                      keep=lambda rules: scope_mod.within_task(rules, _task_folders(turn.task, "")))
        if not turn.task.app and turn.task.lead in ("look", "query", "answer") and turn.prep is not None:
            # F38: a question's task is in the front app (a walkthrough's is the guided app: loop.Output).
            front = turn.prep.window or {}
            name = str(front.get("process") or front.get("app") or "")
            turn.task.app = apps.name(name) or name
    turn.user_text, turn.sg = route.text, sg
    turn.see, turn.skill_step = route.capture, skill_step
    if route.rule in ("intent:answer", "intent:ask") and turn.intent is not None:
        # Part C: the intent call answered a plain question (or asks one short question) itself: no second call
        msg = turn.intent.say if route.rule == "intent:answer" else turn.intent.ask
        turn.tinfo["outcome"] = "answered"
        await agent_loop._say(turn, HOST, msg, 30)
        if turn.task is not None:
            turn.task.add_turn(turn.user_text or "", msg, "answer")
        return
    if route.ask:
        # Still unclear: one short question. A "yes" next turn looks (yes_to_look),
        # or, for "Stop that and ... instead?", starts the new request (F26).
        if route.rule == "ask:new_task":
            STATE.pending_new_task = route.text
            turn.guiding_after = True  # the walkthrough stays on screen until they answer
        else:
            STATE.pending_look = route.text
        await _say_once(turn, "ask", route.ask, 30)
        return
    if route.profile == "connected":
        # PR D2: "open the email from Sam", "open my budget file on drive": the connected account's search, by code.
        # Not connected any more (the router read the last known state): Files, as before.
        from . import connected as connected_mod

        if not await connected_mod.open_run(turn, HOST):
            await agent_loop.run_loop(profiles.FILES, turn, HOST)
            _keep_files_turn(turn)
        return
    if route.profile == "play":
        # PR D1: "play X on youtube / spotify": code finds it (the site's own API, else a paid search) and opens it
        from . import play as play_mod

        await play_mod.run(turn, HOST)
        return
    if route.profile == "autopilot":
        # UIX-Z Z2: reachable only while the click-only setting is on (the router's rule needs req.autopilot).
        from .autopilot import turn as autopilot_turn

        STATE.running_autopilot = (turn.task.id, turn.task.title) if turn.task is not None else ("", "the task")
        try:
            await autopilot_turn.run(turn, HOST)
        finally:
            STATE.running_autopilot = None
        return
    if route.profile == "answer":
        # Part D: intent mode's Answer lane: Look with an optional image (blind prompt without one)
        turn.answer_lane = True
        if route.capture and not await _screen_model_ok(turn, False):
            return
        await agent_loop.run_loop(profiles.ANSWER, turn, HOST)
        await _files_now(turn)
        return
    if route.profile == "query":
        await agent_loop.run_loop(profiles.QUERY, turn, HOST)  # one model call, no screen
        await _files_now(turn)
        return
    if route.profile == "files":
        await agent_loop.run_loop(profiles.FILES, turn, HOST)  # phase 7: no screen; folder card, reads, changes
        _keep_files_turn(turn)
        return
    if sg is None and not await _screen_model_ok(turn, route.profile == "guide"):
        return  # only a local model is connected: it never gets the screen, and nothing was captured
    # Look (and Present, a Look with its own prompt), or Guide (and a replayed
    # skill, whose waits for clicks are the overlay's continue_guide turns).
    await agent_loop.run_loop(profiles.LOOK if route.profile == "look" else profiles.GUIDE, turn, HOST)
    await _files_now(turn)


def _front_document(words: str = "") -> str:
    """The document in the Office window in front, or "". With the request's `words`: "" too when they ask for a new
    file or name another open window, as the engine's Office path does on Windows (office_live.pick, entry._office):
    "make an excel sheet ... save as Sales Test 5" never works in the workbook that happens to be open."""
    from .platform import office

    front = office.front()
    if front and words:
        from .engine.entry import _names_another_window
        from .platform import office_live

        if office_live.makes_new(words, office.documents() or [front]) or _names_another_window(words):
            return ""
    return front


async def _files_prep(turn: "agent_loop.Turn", text: str, rule: str = "") -> None:
    """Phase 7: the folder the words name (or Finder's front window), and what they allow there."""
    turn.files_folder = await _files_folder(text)
    rec = turn.task
    if rec is not None and not turn.task_new and rec.files_memory:
        # F101/F105: "it" is what this task opened or changed, by task membership (no time window); a new task
        # starts with none of an older task's files.
        turn.files_automation = rec.automation
        turn.files_earlier = [] if rec.automation else list(rec.files)[-5:]
        turn.files_offered = list(rec.files_offered)[:5]
    if turn.files_selection and not turn.files_folder:
        turn.files_folder = os.path.dirname(turn.files_selection[0])
    if turn.files_open_doc and not turn.files_folder:
        turn.files_folder = os.path.dirname(turn.files_open_doc)
    labelled = turn.intent is not None and turn.intent.outcome == "label"
    if not turn.files_rules and not turn.files_selection and not turn.files_open_doc and not labelled:
        # PR E1: only when the intent call didn't route the turn (it failed, or rules mode): then the Files model
        # decides the commands, not word patterns
        # Phase 8 (f): the rules fast path: a clear request is answered by code, with no model call
        # ("open youtube" (F27), "open f1 wikipedia page", "open my Downloads folder", "open reports").
        from .terminal import rules as files_rules

        win = platform.get().name.lower().startswith("win")
        from . import terminal

        turn.files_rules = await asyncio.to_thread(files_rules.answer, text, terminal.home(), win)
    if turn.task is not None:
        base = scope_mod.files_rules(text, turn.files_folder) + scope_mod.settings_rules(text)
        rules = base + scope_mod.terminal_rules(text, turn.files_folder, base)
        rules = await asyncio.to_thread(_settled, turn, rules)
        pills_task = bool(turn.task.goal_pill)
        if not turn.task.scope.set_at and (turn.task_new or not pills_task):
            turn.task.set_scope(tasks.Scope(rules, set_at=time.time()))
        elif turn.task_new:
            # Jarvis (17 Dec 2026): this task's own first words, with its scope already started (the engine seeded
            # the sites they name, or scope.begin set the obvious phrasings): what they allow in files is added, as
            # set_scope would have. Before, it was dropped, so "save it as a PDF in my Downloads folder" still
            # showed a "Make … in Downloads" card.
            turn.task.add_word_rules(rules)
        else:
            _widen(turn, rules, files_named=bool(intent.files_folder(text)) and bool(turn.files_folder))
    # the folder these words name, resolved (folders.ensure: allowed once for this task, no card)
    turn.files_folder_named = bool(turn.files_folder) and intent.files_folder(text) not in ("", "front") \
        and turn.own_words and not turn.pill


def _settled(turn: "agent_loop.Turn", rules):
    """Bug 139: the rules, with what the user's own words, as typed or heard, settle marked (scope.settled). Never a
    suggestion's, an unclear line's, the model's or a question's words they only said "yes" to. The row they point at
    is worked out once: a later step of the same turn may have shown another list."""
    from . import refs

    rec, words = turn.task, turn.heard
    if not words or _not_own(turn, words) or not any(scope_mod.names_kind(r.on) for r in (*rules, *rec.scope.rules)):
        return rules
    if turn.pointed is None:
        turn.pointed = refs.pointed(words, rec)
    items = list(dict.fromkeys([*turn.pointed, *refs.named(words, rec, _task_folders(rec, turn.files_folder))]))
    rec.open_for_now(scope_mod.opened(rules, words, items))
    return scope_mod.settled(rules, words, items)


def _widen(turn: "agent_loop.Turn", rules, *, files_named: bool = False) -> None:
    """F105/F106: a later turn of a task widens its scope with what this turn's words allow, only when they are
    the user's own (typed, or heard clearly; never a suggestion pill the model wrote, a screen, a page or a file:
    those never reach here as words), and only over folders this task has named or shown (a folder these words
    name counts). The gate's rows still apply after it: F94's card for whole and protected folders, F97's for a
    target this task never named or showed, F85's for a target traced to a file. Words that aren't the user's own
    allow nothing more, but the kind of file they name limits the task as typed words would."""
    rec = turn.task
    if rec is None or not rules:
        return
    keep = scope_mod.within_task(rules, _task_folders(rec, turn.files_folder if files_named else ""))
    words = _not_own(turn, turn.user_text)
    if words:
        rec.limit_by(words, [r for r in keep if scope_mod.names_kind(r.on)])  # bug 115: "trash the pdfs": only pdfs
        turn.tr.rec["widen"] = "not_own_words"
        return
    n = rec.add_user_rules(keep)
    turn.tr.rec["widen"] = {"rules": n, "dropped": len(tuple(rules)) - len(keep)}


def _task_folders(rec, named: str = "") -> list[str]:
    """The folders a task has named (its scope's folders, this turn's named one) or shown (where its lists,
    picker rows and files are)."""
    out = [named] if named else []
    out += [scope_mod.folder_of(r.on) for r in rec.scope.rules]
    for p in rec.shown():
        out += [os.path.dirname(str(p))]
    return [f for f in dict.fromkeys(out) if f]


async def _files_now(turn: "agent_loop.Turn") -> None:
    """Phase 8 (F79): Query or Look wrote need_files("what"): the same request goes on in Files (router
    stage 2, rule model:need_files). The user's own words stay the request; the model's "what" never
    widens the scope."""
    if turn.files_now is None or turn.cancel.is_set():
        return
    if turn.task is not None:
        turn.task.lead = "files"  # F105: the hand-off keeps its Files memory on this task
        if "files" not in turn.task.profiles:
            turn.task.profiles.append("files")
    await _files_prep(turn, turn.user_text)
    turn.see, turn.shot = False, None
    await agent_loop.run_loop(profiles.FILES, turn, HOST)
    _keep_files_turn(turn)


def _write_log(turn: "agent_loop.Turn", inp: TurnInput, said_lines: list[str]) -> None:
    """The turn's entry in the conversation log (convlog.py): its words and how they came, the lane, what act() ran,
    what was said, the lists shown, the front app. Memory only; never fails the turn."""
    from . import convlog

    try:
        src = "voice" if inp.voice else "click" if (inp.continue_guide or inp.clicked or inp.do_it) else "typed"
        convlog.write(turn, words=turn.user_text or (inp.text or ""), source=src,
                      lane=str(turn.tr.rec.get("path") or (turn.tr.rec.get("router") or {}).get("profile") or ""),
                      said=list(said_lines), lists_before=turn.lists_before)
    except Exception as e:  # noqa: BLE001
        log(f"turn {turn.turn_id}: conversation log not written ({type(e).__name__})")


def _keep_files_turn(turn: "agent_loop.Turn") -> None:
    """F105: a Files turn's record on its task (its words and the lines code said), like loop.py's for the others."""
    rec = turn.task
    if rec is None or rec.state != "active":
        return
    lines = list(turn.said_lines)
    term = turn.tr.rec.get("terminal") or {}
    rec.ended_on = str(term.get("ended") or "")
    rec.add_turn(turn.user_text or "", " ".join(lines)[:600], "files")
    if lines:
        rec.outcomes = [*rec.outcomes, lines[-1][:300]][-5:]


async def _plan_to_start(turn: "agent_loop.Turn") -> bool:
    """F107: "guide me through it" / "start". A plan shown and not started: go on (the router starts it). A
    walkthrough that ended (idle) whose task, still this one, kept its plan: that plan again, at its start. No
    plan, and nothing else this could be about: the no-plan line by code, and False. Otherwise (a Look answer
    that offered a walkthrough, a task under way) the router places it as before."""
    g = STATE.guide
    if agent_loop.plan_waiting(g):
        return True
    rec = _resolved_task(turn)
    if g is None and rec is not None and rec.lead == "guide" and rec.steps and rec.state == "active":
        STATE.guide = Guide(rec=rec)
        STATE.guide.current = 0
        return True
    if g is None and (rec is None or rec.lead == "guide") and not STATE.tasks.pending:
        turn.tr.set_path("no_plan")
        turn.tr.router(stage=1, profile="none", capture=False, rule="words:start_plan:no_plan")
        turn.tinfo["outcome"] = "answered"
        await _say_once(turn, "no_plan", FAIL_LINES["no_plan"], 10)
        return False
    return True


def _end_guide(turn: "agent_loop.Turn", why: str) -> None:
    """End the walkthrough under way (F26): idle, or replaced by a new task."""
    STATE.end_guide("cancelled" if why == "new_task" else "expired", why if why == "new_task" else "guide_idle")
    turn.emit({"type": "guide_end", "reason": why})
    log(f"turn {turn.turn_id}: walkthrough ended ({why})")


def _front_app() -> dict | None:
    """Part B: the front app (platform/front.py): app, window title, focused role; None when it can't be read."""
    try:
        return platform.get().front_app()
    except Exception:
        return None


FRONT_TIMEOUT_S = 0.3  # the read aims for 50 ms; a slow one is dropped, never waited on


async def _trace_front(turn: "agent_loop.Turn") -> None:
    """Part B (trace only, nothing uses it yet): did the front app or its window change since the task's screen note
    (or, with no note, since the last turn)? The trace keeps {"changed": bool} only: no app names, no titles."""
    from .platform import front as front_mod

    if getattr(turn, "front_read", False):
        f = turn.front  # Part C: read already, for the intent call
    else:
        try:
            f = await asyncio.wait_for(asyncio.to_thread(_front_app), FRONT_TIMEOUT_S)
        except Exception:
            f = None
        turn.front = f
    if f is None:
        return
    task = turn.task
    if task is not None and getattr(task, "screen_seen", None):
        changed = front_mod.stale(task, f)
    else:
        last = STATE.last_front
        changed = bool(last) and (last.get("app_id") != f.get("app_id")
                                  or last.get("window_title_hash") != front_mod.title_hash(f.get("window_title", "")))
    STATE.last_front = {"app_id": f.get("app_id", ""), "window_title_hash": front_mod.title_hash(f.get("window_title", ""))}
    turn.tr.rec["front"] = {"changed": bool(changed)}
    debug_trace.front(turn.turn_id, f)  # PR I: the front app's name and title (debug trace only)


# -- Part C: the intent call --------------------------------------------------------------------------------------------
# Rules that stay code in intent mode: walkthrough answers and plans (F26, F107), pending answers.
_CODE_RULES = ("words:start_plan", "ask:new_task", "ask:new_task:no")
# PR E1 (Chetan, 15 Dec 2026: "let the LLM decide the intent"): words:play_media and words:open_connected are back-up
# rules now. The intent call decides play / open / site; they route a turn only when it fails.


def _intent_eligible(turn, req, route, sg, pending, pending_task, pending_guide) -> bool:
    """Free words (no walkthrough, skill, Present, Look button or click) with nothing pending: the intent call routes
    them. Code shortcuts already ran (_shortcuts) and never get here."""
    return bool(router.rules._free(req) and not turn.present and sg is None and not pending and not pending_task
                and not pending_guide and not turn.start_plan and route.rule not in _CODE_RULES)


def _screen_reason(turn) -> str:
    """Part C: should the intent call get a screenshot? screen_at_task_start off (the default): never (the call gets
    the words, the front app's name and title, and the task's note). On: by screen_policy."""
    from . import intent_config
    from .platform import front as front_mod

    if not intent_config.get("screen_at_task_start"):
        return "none"
    policy = intent_config.get("screen_policy")
    new = turn.resolved is None or turn.resolved.action == "new"
    if policy == "never":
        return "none"
    if policy == "every":
        return "new_task" if new else "look_again"
    if new:
        return "new_task"
    if policy == "start":
        return "none"
    task = _resolved_task(turn)
    if task is not None and front_mod.stale(task, turn.front):
        return "app_changed"
    if turn.resolver_unsure and intent_config.get("resolver_unsure") == "capture":
        return "resolver_unsure"
    return "none"


def _small(shot) -> tuple[str, list]:
    """intent_image "small": the longest side 768 px (pending decision 2). The full image when it can't be shrunk."""
    from . import intent_config

    try:
        import base64
        import io

        from PIL import Image

        img = Image.open(io.BytesIO(base64.b64decode(shot.b64)))
        img.thumbnail((intent_config.SMALL_EDGE, intent_config.SMALL_EDGE))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=80)
        return base64.b64encode(out.getvalue()).decode("ascii"), [img.width, img.height]
    except Exception:
        return shot.b64, [shot.w, shot.h]


async def _intent_route(turn, req, rules_route):
    """Part C: one intent call picks the lane; code checks it. Any failure: the backup rules' route, unchanged."""
    from . import intent_call, intent_config
    from . import packet as packet_mod
    from . import resolve as resolve_mod
    from . import terminal as terminal_mod

    try:
        turn.front = await asyncio.wait_for(asyncio.to_thread(_front_app), FRONT_TIMEOUT_S)
    except Exception:
        turn.front = None
    turn.front_read = True
    debug_trace.front(turn.turn_id, turn.front)  # PR I: before the intent call's line, so the turn line has it
    reason = _screen_reason(turn)
    turn.intent_capture = reason
    b64, px, kind = None, [], "none"
    if reason != "none" and turn.prep is not None:
        try:
            shot = await asyncio.to_thread(HOST.capture, turn.prep.monitor)
        except Exception:
            shot = None  # no permission or a failed capture: no image, and the answer says it can't see
        if shot is not None:
            turn.intent_shot = shot
            STATE.last_look_at = time.time()
            if intent_config.get("intent_image") == "small":
                b64, px, kind = *_small(shot), "small"
            else:
                b64, px, kind = shot.b64, [shot.w, shot.h], "full"
    task = _resolved_task(turn)
    from .platform import front as front_mod

    try:
        changed = front_mod.stale(task, turn.front) if task is not None and getattr(task, "screen_seen", None) else None
        context, sizes = intent_call.context_block(STATE.tasks, task, front=turn.front, front_changed=changed)
    except Exception:
        context, sizes = "", {}
    turn.tr.rec["intent_context"] = sizes  # follow-ups PR 2: the DATA block's section sizes (tokens) only
    res = await intent_call.call(rules_route.text or req.text, context=context, autopilot_on=bool(req.autopilot),
                                 image_b64=b64, image_px=px, image=kind)
    turn.intent = res
    if res.outcome != "label":
        if turn.followup_open and turn.backup_decision is not None:
            turn.resolved = turn.backup_decision  # the backup word rules decide the task too, only now
            turn.tr.rec["resolver"] = {**turn.resolved.trace(), "stage": "backup"}
        return rules_route  # the backup rules (Part A)
    if turn.followup_open:
        _apply_followup(turn, res, resolve_mod)
    # The guard, after the task is decided (Chetan's decision (b)): a continue or back turn, in the user's own words,
    # may carry the acting lane their earlier words in that task asked for. A new task carries nothing.
    carry: frozenset = frozenset()
    d = turn.resolved
    if d is not None and d.action in ("continue", "back") and turn.own_words and not turn.pill:
        t = STATE.tasks.find(d.task_id)
        carry = frozenset(getattr(t, "asked_lanes", set()) or set()) if t is not None else frozenset()
    res = intent_call.checked(res, req.text, carry)
    if res.lane in intent_call.ACTING and res.guard_row == "words_ask_action" and turn.own_words \
            and not turn.pill:
        turn.asked_lane = res.lane  # this turn's own words asked for it: its task remembers (after binding)
    if turn.resolved is not None and turn.resolved.action == "new" and turn.interrupted:
        # PR 2: a new task stops what the old one ran first, and says so (the cancel already stopped it; a pending
        # card was cancelled with it, nothing done)
        await agent_loop._say(turn, HOST, f"I stopped {turn.interrupted[1]}.", 10)
    text = rules_route.text or req.text
    lane = res.lane
    if res.site:
        turn.intent_site = res.site  # PR E1: where the task happens (Autopilot starts there; checked as a bare host)
    if res.play and lane in intent_call.ACTING:
        # PR E1: the model read a play request (what, on which service); code finds it and plays it (play.py)
        turn.play_req = (res.play["what"], res.play["on"])
        turn.tr.set_path("intent:play")
        return router.Route(profile="play", capture=False, rule="intent:play", capture_rule="none:play", text=text)
    if res.open and lane in intent_call.ACTING:
        from . import connected as connected_mod

        if connected_mod.ready_cached(res.open["service"]):
            # PR E1: one email or Drive file, from the connected account (connected.py); not connected: the lane below
            turn.open_req = res.open
            turn.tr.set_path("intent:open")
            return router.Route(profile="connected", capture=False, rule="intent:open", capture_rule="none:connected",
                                text=text)
    turn.tr.set_path(f"intent:{lane}")
    if lane == "answer":
        if res.look_again and turn.intent_shot is None:
            turn.tr.step("look_again", {}, "capture")
            return router.Route(profile="look", capture=True, rule="intent:look_again", capture_rule="look_again",
                                text=text)
        if intent_config.get("intent_answers") and res.say:
            return router.Route(profile="look", capture=False, rule="intent:answer", capture_rule="none", text=text)
        return router.Route(profile="look" if turn.intent_shot is not None else "query",
                            capture=turn.intent_shot is not None, rule="intent:answer_call",
                            capture_rule="intent" if turn.intent_shot is not None else "none", text=text)
    if lane == "ask":
        return router.Route(profile="none", capture=False, rule="intent:ask", capture_rule="none", text=text)
    if lane == "guide":
        return router.Route(profile="guide", capture=True, rule="intent:guide", capture_rule="intent", text=text)
    if lane == "files" and not (not req.autopilot and rules_route.rule == "words:autopilot_off"):
        return router.Route(profile="files", capture=False, rule="intent:files", capture_rule="none:files", text=text)
    # files on words the backup rules send to the off line (a web task, Autopilot off), or autopilot: the off line first,
    # so the user always hears why it can't drive
    # autopilot: only with the setting on; off, the F262 path (the label never turns it on)
    if req.autopilot and lane == "autopilot":
        return router.Route(profile="autopilot", capture=False, rule="intent:autopilot", capture_rule="none:autopilot",
                            text=text)
    from .autopilot import errors as ap_errors

    turn.tr.set_path("intent:autopilot_off")  # Autopilot didn't run: the off line, then Files (or the line only)
    turn.tr.rec["profile"] = "none" if req.autopilot_off == "line" else "files"
    return router.Route(profile="none" if req.autopilot_off == "line" else "files", capture=False,
                        rule="intent:autopilot_off", capture_rule="none" if req.autopilot_off == "line" else "none:files",
                        text=text, line=ap_errors.line(ap_errors.SETTING_OFF))


def _apply_followup(turn, res, resolve_mod) -> None:
    """Follow-ups PR 2: the intent call's "task" decides this turn's task. "back" only to a real paused task (else
    continue). Deciding never acts: binding happens after, the guard and the Autopilot check still run."""
    store, active = STATE.tasks, STATE.tasks.active
    ms = turn.resolved.ms if turn.resolved is not None else 0
    ended = getattr(turn, "just_ended", None)
    if ended is not None and active is None:
        # F269: continue (or back naming it) resumes the task that just ended, with its own scope; new leaves it
        if res.task == "continue" or (res.task == "back" and res.back_to == ended.id):
            if store.revive(ended) is not None:
                d = resolve_mod.Decision("back", "intent:resume_ended", ended.id, ms=ms)
                turn.resolved = d
                turn.tr.rec["resolver"] = {**d.trace(), "stage": "intent"}
                return
        d = resolve_mod.Decision("new", "intent:new", ms=ms)
        turn.resolved = d
        turn.tr.rec["resolver"] = {**d.trace(), "stage": "intent"}
        return
    d = resolve_mod.Decision("continue", "intent:continue", active.id if active is not None else "", ms=ms)
    if res.task == "new":
        d = resolve_mod.Decision("new", "intent:new", ms=ms)
        if active is not None:
            turn.handover_from = active
    elif res.task == "back":
        t = store.find(res.back_to) if res.back_to else None
        if t is not None and t.state == "paused" and t is not active:
            d = resolve_mod.Decision("back", "intent:back", t.id, ms=ms)
    turn.resolved = d
    turn.tr.rec["resolver"] = {**d.trace(), "stage": "intent"}


def _handover_lines(old, new_id: str) -> list[str]:
    """A new task's one-line handover from the one it set aside, and the last 1-2 log turns of other tasks, marked."""
    from . import convlog

    last = next((d.line() for e in reversed(convlog.LOG.of_task(old.id)) for d in e.done), "") if old else ""
    out = [f"Before this: {old.title}" + (f": last done {last}" if last else "") + f" (task {old.id}, paused)"] \
        if old is not None else []
    for e in convlog.LOG.others(new_id, 2):
        did = "; ".join(d.line() for d in e.done[:3])
        out.append(f"Earlier, another task: \"{e.words[:120]}\"" + (f", did {did}" if did else ""))
    return out


def _answer_lane_route(turn, route, sg):
    """Part D, intent mode only: Query is never chosen and Look becomes Answer (Present mode, skills and Guide are
    unchanged). "Do it" with nothing to refer to asks "Do you mean your screen?" only when there is no screenshot and no
    screen note; with either, it is answered. The Look button is Answer with a capture (capture.reason look_button)."""
    from dataclasses import replace as _replace

    if turn.present or sg is not None:
        return route
    if route.rule == "ask:vague":
        task = _resolved_task(turn) or STATE.tasks.active
        if turn.intent_shot is not None or (task is not None and getattr(task, "screen_note", "")):
            return _replace(route, profile="answer", ask="", rule="intent:answer_from_screen",
                            capture=turn.intent_shot is not None)
        return route
    if route.profile not in ("query", "look"):
        return route
    if route.capture_rule == "look_button":
        turn.tr.rec["capture"] = {"reason": "look_button"}
    return _replace(route, profile="answer")


def _trace_intent(turn) -> None:
    """Part C's trace: the label and numbers, the capture reason, the guard, the router's stage. No words."""
    res = turn.intent
    turn.tr.rec["intent"] = res.trace()
    turn.tr.rec["capture"] = {"reason": getattr(turn, "intent_capture", "none") or "none"}
    turn.tr.rec["guard"] = {"verdict": res.guard, "row": res.guard_row}
    turn.tr.rec["router"]["stage"] = "intent" if res.outcome == "label" else "backup"


def _front_selection() -> list[str]:
    """Finder's or Explorer's selected items when it is the front window (platform layer, read only)."""
    try:
        return list(platform.get().front_selection() or [])[:20]
    except Exception:
        return []


async def _files_folder(text: str) -> str:
    """The folder a Files request is about: one it names, or Finder's front
    window for "this folder" (read only, through Accessibility); "" when
    neither (Files then asks which)."""
    named = intent.files_folder(text)
    if named == "front":
        named = await asyncio.to_thread(platform.get().front_folder) or ""
    else:
        from . import folders as folders_mod

        m = re.fullmatch(r"~[\\/](Downloads|Desktop|Documents|Pictures|Movies|Music)", named or "")
        if m:  # where this computer really keeps it (Windows: OneDrive moves Desktop and Documents)
            named = folders_mod.known_folder(m.group(1)) or named
    if named and re.match(r"^~(?=[\\/]|$)", named):
        from . import terminal

        named = terminal.home() + named[1:]  # Files' home (tests: a temp folder)
    return named or ""


async def _engine_setup(turn: "agent_loop.Turn", inp: TurnInput, user_text: str) -> None:
    """Jarvis (17 Dec 2026): an engine request gets the same setup every request had before the engine: its task (the
    resolver's decision: a new one, or the one it goes on), what the user's words allow (scope: a site they named opens
    without a card), their words kept on the task, the task chip, and turn.user_text, the request every helper the
    engine hands to reads (Files, play, connected apps, the desktop driver). Without it Files got an empty request and
    asked "What would you like me to do?", and every open was out of scope and asked."""
    route = router.Route(profile="engine", capture=False, rule="engine", capture_rule="none:engine",
                         text=user_text or "")
    if turn.followup_open and turn.backup_decision is not None:
        # Live, 18 Dec: no intent call runs on the engine path, so "intent:pending" (continue) was never settled and
        # every request joined the first one's task: "Delete everything in D:\...\sandbox" reached Files with the
        # TASK "Translate ... into Hindi", and Files answered that. The word rules decide here, as when the intent
        # call fails; one they can't call is a new task (a whole request in the user's words).
        b = turn.backup_decision
        if b.action == "unclear" or b.rule == "unclear:continue":
            from . import resolve as resolve_mod

            b = resolve_mod.Decision("new", "engine:unclear_new", ms=getattr(b, "ms", 0))
        turn.resolved = b
        turn.followup_open = False
        turn.tr.rec["resolver"] = {**turn.resolved.trace(), "stage": "engine"}
    try:
        turn.task = _bind_task(turn, inp, route, None)
    except Exception as e:  # noqa: BLE001: never fail the request over its bookkeeping
        log(f"turn {turn.turn_id}: engine task not bound ({type(e).__name__})")
        turn.task = None
    turn.user_text = user_text or ""
    turn.lists_before = len(getattr(turn.task, "lists", []) or []) if turn.task is not None else 0
    if turn.task is None:
        return
    if turn.own_words and turn.heard:
        turn.task.add_user_words(turn.heard)
    turn.emit({"type": "task", "title": turn.task.title, "new": turn.task_new,
               "back": bool(turn.resolved is not None and turn.resolved.action == "back")})
    scope_mod.begin(turn.task)
    if not turn.task_new and user_text and turn.task.scope.set_at:
        _widen(turn, scope_mod.from_rules(user_text))
    try:  # the sites the words name ("on Spotify", "youtube.com") are the task's, as Autopilot seeds them (F237)
        from .autopilot import scope as ap_scope
        from .autopilot.loop import seed_gate_scope

        seed_gate_scope(turn.task, ap_scope.build(user_text or "").all_domains)
    except Exception as e:  # noqa: BLE001
        log(f"turn {turn.turn_id}: engine scope not seeded ({type(e).__name__})")
    # Live, 17 Dec: "Play Shape of You on Spotify" asked "Click 'Clear search field' in Spotify — Confirm?": the
    # engine had judged the click (its own check: low risk) and then the gate asked again, because no rule let the
    # task click in the app it works in. Clicking and typing in the window the task works in IS what the user asked
    # Oculiz to do. What can't be undone (send, pay, submit, delete) is the irreversible tier, which the gate asks
    # about before scope is looked at, so it still asks; so do a link carrying data and anything read off a file.
    # The window it drives, whatever app that is (a control isn't always tagged with its app's name: live, the
    # "Play Perfect By: Ed Sheeran" button had none, and a rule for "the task's app" then matched nothing).
    turn.task.add_user_rules((scope_mod.ScopeRule("click", scope_mod.DRIVEN_WINDOW),
                              scope_mod.ScopeRule("type", scope_mod.DRIVEN_WINDOW)))


def _bind_task(turn: "agent_loop.Turn", inp: TurnInput, route, sg) -> tasks.TaskRecord | None:
    """The task this turn belongs to (_task_for), told the words it asks with when they aren't the user's
    own (_not_own): those allow only their own request. A guided step's click brings no words: it carries on
    with what started the task."""
    rec = _task_for(turn, inp, route, sg)
    if rec is not None:
        rec.asking_pill = rec.goal_pill if inp.continue_guide else _not_own(turn, route.text)
        rec.open_now = ()  # bug 145: the request before this one is over
    return rec


def _not_own(turn: "agent_loop.Turn", words: str) -> str:
    """Whose words this turn asks with, the one answer (bugs 115, 117): "" when they are the user's own (typed, or heard
    clearly), else the words: a suggestion the model wrote, tapped, or a line not heard clearly. Those allow only their
    own request, and the kind of file they name still limits the task (tasks.TaskRecord.scope)."""
    return turn.pill or ("" if turn.own_words else turn.heard or words)


def _task_for(turn: "agent_loop.Turn", inp: TurnInput, route, sg) -> tasks.TaskRecord | None:
    """The task this turn belongs to (phase 3). A walkthrough's own turns
    (clicks, Done, asides) join its task; a question Oculiz asks back joins
    nothing new; anything else starts a task, with the router's lead."""
    store = STATE.tasks
    if turn.present:
        return None  # Present mode keeps its own Library, outside the companion's tasks
    if sg is not None:
        store.adopt(sg.rec)
        store.touch(sg.rec)
        return sg.rec
    g = STATE.guide
    if inp.continue_guide:
        if g is not None:
            store.touch(g.rec)
            return g.rec
        return None
    if route.ask:
        return None  # the pending question remembers the task it belongs to
    if g is not None and not g.skill and route.text:
        # An aside during the walkthrough: answered, and kept as a note on its task
        # ("no" to "Stop that and … instead?" is an answer, not an aside).
        if route.rule not in ("ask:new_task:no", "words:start_plan"):
            g.rec.add(tasks.Entry("note", route.text, "user", "guide"))
        store.touch(g.rec)
        return g.rec
    # F105: the resolver's decision (resolve.py): the active task goes on, a recent one comes back, or a new one.
    d = turn.resolved
    t = None if route.ends_guide or d is None else store.find(d.task_id) if d.action in ("continue", "back") else None
    if t is not None and t.state in ("active", "paused"):
        if d.action == "back":
            store.resume(t)
        store.touch(t)
        if route.profile == "guide":
            t.lead = "guide"  # a walkthrough now leads it (only the lead edits the steps)
        elif route.profile not in t.profiles:
            t.profiles.append(route.profile)
        return t
    turn.task_new = True
    return store.start(route.text, route.profile, pill=_not_own(turn, route.text))


def _resolved_task(turn: "agent_loop.Turn") -> tasks.TaskRecord | None:
    d = turn.resolved
    if d is None or d.action not in ("continue", "back"):
        return None
    return STATE.tasks.find(d.task_id)


def _files_memory(turn: "agent_loop.Turn") -> bool:
    """For routing: the task this turn goes on with has Files memory (F101: membership, not a time window)."""
    t = _resolved_task(turn)
    return t is not None and t.files_memory


NEW_TASK_LINE = "Okay, a new task."


async def _resolve(turn: "agent_loop.Turn", inp: TurnInput, text: str, skill_start: dict | None) -> str | None:
    """The task resolver (resolve.py), traced. Returns the request's words ("new task" taken off), or None when
    "new task" was all that was said (the active task is set aside; the next request starts the new one)."""
    from . import resolve

    if turn.present:
        d = resolve.Decision("none", "present")
    elif skill_start is not None:
        d = resolve.Decision("new", "skill")
    else:
        click = bool(inp.continue_guide or inp.clicked or inp.do_it)
        from . import intent_config

        if intent_config.intent_on():
            # Follow-ups PR 2: code decides only the obvious turns (resolve.OBVIOUS: a click, "new task", a
            # walkthrough, an answer to Oculiz's question, going back by name, no active task or idle). Every other
            # turn is the intent call's to decide (its "task" field): until it answers, the turn continues the
            # active task, so the call sees that task's context. The word rules' own answer is kept, and used only
            # if the intent call fails (timeout, junk, busy, no model). No label call.
            d = resolve.decide(text, STATE.tasks, click=click, guide=STATE.guide is not None)
            turn.resolver_unsure = d.action == "unclear"  # a screenshot trigger (resolver_unsure = capture)
            just = STATE.tasks.just_ended() if d.rule == "no_active" else None
            if just is not None:
                # F269: no active task, but one just ended (failed, cancelled, handed over): the intent call decides
                # whether these words go on with it (continue / back naming it) or start a new one
                turn.backup_decision = d
                turn.followup_open = True
                turn.just_ended = just[0]
            elif d.rule not in resolve.OBVIOUS and STATE.tasks.active is not None:
                turn.backup_decision = d if d.action != "unclear" else resolve.Decision(
                    "continue", "unclear:continue", STATE.tasks.active.id, ms=d.ms)
                turn.followup_open = True
                d = resolve.Decision("continue", "intent:pending", STATE.tasks.active.id, ms=d.ms)
        else:
            d = await resolve.resolve(text, STATE.tasks, click=click, guide=STATE.guide is not None)
    if d.rule == "words:resume":
        # "go on" after a task stopped: that task comes back, with its own words, scope and turns (F269's revive)
        just = STATE.tasks.just_ended()
        if just is None or just[0].id != d.task_id or STATE.tasks.revive(just[0]) is None:
            d = resolve.Decision("new", "no_active", ms=d.ms)
        elif str(getattr(just[0], "goal", "") or "").strip():
            # Live, 22 Dec: "continue" came back as the request itself, so the engine's scope was "continue" and the
            # task's own site asked "Open amazon.in? amazon.in isn't a site you asked for." The task's own words go on.
            turn.resolved = d
            turn.tr.rec["resolver"] = d.trace()
            if just[0].goal_pill:
                turn.pill = just[0].goal_pill
            return resume_request(just[0].goal)
    turn.resolved = d
    turn.tr.rec["resolver"] = d.trace()
    clar = d if d.rule == "words:clarify" else turn.backup_decision if (
        turn.followup_open and getattr(turn.backup_decision, "rule", "") == "words:clarify") else None
    if clar is not None:
        # F108: "on the browser" right after "open my irctc …": the task's last request, with these words.
        rec = STATE.tasks.find(clar.task_id)
        last = str(rec.turns[-1].get("user") or "") if rec is not None and rec.turns else ""
        if last and rec.turns[-1].get("pill"):
            turn.pill = rec.turns[-1]["pill"]
        return f"{last} ({text})" if last else text
    if not d.forced:
        return text
    if d.text:
        return d.text
    if STATE.guide is not None:
        _end_guide(turn, "new_task")
    if STATE.tasks.active is not None:
        STATE.tasks.park(STATE.tasks.active)
    turn.tr.set_path("new_task")
    turn.tr.router(stage=1, profile="none", capture=False, rule="words:new_task")
    turn.emit({"type": "task", "title": "", "new": True})
    await _say_once(turn, "new_task", NEW_TASK_LINE, 10)
    return None


def resume_request(goal: str) -> str:
    """What a resumed task asks: its own words, and that what is already done stays done (the screen shows it)."""
    return f"{goal.strip()} (carry on from where you stopped: what is already done stays done; look at the screen first)"


SETTING_OFF_REASON = "setting_off"  # autopilot/errors.SETTING_OFF: the trace's reason for an R10 line


def _autopilot_off_mode() -> str:
    """Part A (F262): settings.autopilot_off_mode(), "files" or "line"; settings.json only."""
    from .. import settings

    try:
        return settings.autopilot_off_mode()
    except Exception:
        return "files"


def _autopilot_on() -> bool:
    """UIX-Z Z2: the click-only setting, read at each turn. Never from words, a model, a page or a file."""
    from .. import settings

    try:
        return settings.autopilot_enabled() is True
    except Exception:
        return False


def _router_request(inp: TurnInput, text: str, skill_start: dict | None, **kw) -> router.Request:
    return router.Request(text=text, voice=inp.voice, present=inp.mode == "present", look=inp.look,
                          continue_guide=inp.continue_guide, skill_start=skill_start is not None, **kw)


def _hints_for(turn) -> list[str]:
    """F1: hearing.for_turn with the current task's goal; never raises (no hints is fine)."""
    from . import hearing

    try:
        rec = getattr(STATE.tasks, "active", None)
        goal = str(getattr(rec, "goal", "") or "") if rec is not None and not callable(rec) else ""
        return hearing.for_turn(getattr(turn, "prep", None), goal)
    except Exception:
        return []


def _skills_enabled() -> bool:
    from .. import skills

    return skills.ENABLED


async def _hear(turn: "agent_loop.Turn", inp: TurnInput) -> tuple[str, dict | None] | None:
    """The request's words (typed, or transcribed after the talk key) and a
    skill started from the app. None when there is nothing to do (the user
    was told, or the turn just ends)."""
    emit, tinfo = turn.emit, turn.tinfo
    user_text = (inp.text or "").strip()
    turn.own_words, turn.pill = not inp.suggested, user_text if inp.suggested else ""
    skill_start = None
    from .. import skills as _skills

    if inp.skill and not inp.continue_guide and not turn.present and _skills.ENABLED:
        from .. import skills as skills_mod

        skill_start = skills_mod.get(inp.skill)
        if not skill_start or not skill_start.get("steps"):
            turn.tr.set_path("skill")
            tinfo["outcome"] = "error"
            emit({"type": "error", "message": "That skill isn't there any more. Teach it again from the orb menu."})
            return None
        user_text = f"Run my skill: {skill_start['title']}"
    if inp.voice:
        emit({"type": "status", "state": "transcribing"})
        # F1: the names this turn's words likely use, read while the mic stops (local only: they go to the local
        # speech-to-text and nowhere else)
        audio, hints = await asyncio.gather(asyncio.to_thread(shared_recorder().stop),
                                            asyncio.to_thread(_hints_for, turn))
        turn.mark_time("mic_stopped")
        t_stt = time.perf_counter()
        user_text, clear = await asyncio.to_thread(heard, audio, hints)
        turn.own_words = clear and not inp.suggested  # an unclear voice line never widens a task's scope
        turn.mark_time("transcribed")
        try:  # PR I's debug log (local, off by default): what was heard, how long and how loud the clip was
            import numpy as _np

            debug_trace.heard(user_text, clear=clear, audio_s=audio.size / 16000 if audio is not None else 0.0,
                              peak=float(_np.max(_np.abs(audio))) if audio is not None and audio.size else 0.0,
                              hints=len(hints or []), ms=round((time.perf_counter() - t_stt) * 1000),
                              request_id=getattr(turn, "turn_id", None))
        except Exception:
            pass
        if not user_text:
            tinfo["outcome"] = "no_input"
            emit({"type": "error", "message": "I didn't catch that — hold the key while you talk.", "soft": True})
            return None
    if user_text:
        emit({"type": "heard", "text": user_text})
    elif not inp.continue_guide:
        tinfo["outcome"] = "no_input"
        return None
    if user_text and intent.is_retry(user_text) and STATE.last_question:
        user_text = STATE.last_question  # "try again" → the same question, asked again
        if STATE.last_question_pill:
            turn.own_words, turn.pill = False, STATE.last_question_pill
    elif user_text and not inp.continue_guide and skill_start is None:
        STATE.last_question, STATE.last_question_pill = user_text, turn.pill
    return user_text, skill_start


async def _shortcuts(turn: "agent_loop.Turn", inp: TurnInput, user_text: str,
                     skill_start: dict | None) -> tuple[str, dict | None] | None:
    """The router's shortcuts (router_rules.SHORTCUTS), handled as before:
    model switch, bye, teach, and "run my ... skill". None when one answered;
    otherwise the request to route (a model switch's remaining words, or the
    skill it named)."""
    tr = turn.tr
    sc = router.shortcut(_router_request(inp, user_text, skill_start, guide_active=STATE.guide is not None,
                                         can_undo=STATE.tasks.fresh_undo()))
    if sc is not None and sc.name == "model_switch":
        tr.router(stage=1, profile="none", capture=False, rule="shortcut:model_switch")
        msg, rest = await _switch_model(turn, inp.mode, *sc.value)
        if msg:
            await _say_once(turn, "model_switch", msg, 30)
            return None
        user_text = rest
        sc = router.shortcut(_router_request(inp, user_text, skill_start, guide_active=STATE.guide is not None,
                                         can_undo=STATE.tasks.fresh_undo()),
                             after="model_switch")
    if sc is not None and sc.name == "autopilot_setting":
        # Part A (F263): words can't change the Autopilot switch; say where it is. Nothing changes, no model call.
        tr.router(stage=1, profile="none", capture=False, rule="words:autopilot_setting")
        tr.step("autopilot", {}, result=SETTING_OFF_REASON)
        turn.tinfo["outcome"] = "answered"
        await _say_once(turn, "autopilot_off", router.rules.AUTOPILOT_SWITCH_LINE, 10)
        return None
    if sc is not None and sc.name == "bye":
        # "Okay thanks" / "stop" while talking back and forth: end the conversation.
        tr.router(stage=1, profile="none", capture=False, rule="shortcut:bye")
        turn.emit({"type": "convo_end"})
        await _say_once(turn, "bye", "Anytime." if re.search(r"thank|cheers|\bta\b", user_text, re.I)
                        else "Okay.", 10)
        return None
    if sc is not None and sc.name == "teach" and _skills_enabled():
        tr.router(stage=1, profile="none", capture=False, rule="shortcut:teach")
        turn.emit({"type": "teach", "on": True})
        await _say_once(turn, "teach", "Okay, I'm watching. Do the task once, then press Done.", 30)
        return None
    if sc is not None and sc.name == "skill":
        from .. import skills as skills_mod

        name, for_me = sc.value
        found = await asyncio.to_thread(skills_mod.find, name)
        if found and found.get("steps"):
            skill_start = found
            turn.skill_auto = turn.skill_auto or for_me
            user_text = f"Run my skill: {found['title']}"
    named_undo = (turn.resolved is not None and turn.resolved.action == "back" and STATE.tasks.can_undo
                  and intent.is_undo_named(user_text))
    if named_undo or (sc is not None and sc.name == "undo"):
        # "Undo that" (phase 4): the latest undo, through act() as a reversible action. F106: the current task's;
        # "undo the <thing>" naming an older task undoes that task's.
        from . import act as act_mod

        tr.set_path("shortcut:undo")
        tr.router(stage=1, profile="none", capture=False, rule="shortcut:undo")
        u = await _undo_for_this_task(turn)
        if u is None:
            await _say_once(turn, "shortcut:undo", "Okay, I left it as it is.", 30)
            return None
        res = await act_mod.act(turn, HOST, act_mod.Action(u.kind, dict(u.args), label=u.label, control=u.control,
                                                           user_asked=True, undoing=True),
                                profile="shortcut:undo")
        taken = [u.what]
        for more in STATE.tasks.same_request(u) if res.ok else ():  # "volume 30 and brightness 60" is one thing to undo
            STATE.tasks.take_undo(more)
            r2 = await act_mod.act(turn, HOST, act_mod.Action(more.kind, dict(more.args), label=more.label,
                                                              user_asked=True, undoing=True), profile="shortcut:undo")
            if r2.ok:
                taken.append(more.what)
        msg = (f"Undone: {' and '.join(taken)}." if res.ok else "Okay, I left it as it is." if res.status == "declined"
               else "I couldn't undo that.")
        if u.kind == "office_undo" and res.ok and res.detail.get("part"):
            msg = f"I took back most of {u.what}, but not every part of it. Have a quick look at it."
        if u.kind == "files_undo" and res.detail.get("skipped"):
            # Phase 7 (e): the count only, never the names.
            n, k = res.detail.get("restored", 0), res.detail["skipped"]
            msg = (f"Undone: {n} file change{'s' if n != 1 else ''}. {k} file{'s' if k != 1 else ''} changed since, "
                   f"so I left {'them' if k != 1 else 'it'}." if n else
                   f"I couldn't undo those: {k} file{'s' if k != 1 else ''} changed since.")
        await _say_once(turn, "shortcut:undo", msg, 30)
        return None
    return user_text, skill_start


UNDO_OLDER_ANSWERS = ("confirm", "cancel")


async def _undo_for_this_task(turn: "agent_loop.Turn") -> tasks.Undo | None:
    """F106: "undo that" undoes the current task's latest change. When the current task has none and the latest
    belongs to an older task, a card written by code names that task first; None when the user doesn't confirm.
    Naming the older task ("undo the move from the invoices task") makes it the current one (the resolver's back)."""
    from . import act as act_mod

    store = STATE.tasks
    d = turn.resolved
    cur = d.task_id if d is not None and d.action in ("continue", "back") else ""
    if d is not None and d.action == "back":
        t = store.find(cur)
        if t is not None:
            store.resume(t)
    turn.task = store.find(cur) if cur else None  # the trace's task: the one "undo that" was said in
    u = store.undo_for(cur) if cur else None
    if u is not None:
        return store.take_undo(u)
    latest = store.pop_undo()
    if latest is None or not latest.task_id or latest.task_id == cur:
        return latest
    title = store.title_for(latest.task_id) or "an earlier task"
    from . import commits

    if commits.ONLY:
        # 23 Dec (a card only for a submit, a send, an order or a payment): "undo that" undoes the last thing Oculiz
        # did, as an app's Undo does; the reply names the task it came from
        turn.tr.step("undo_older", {}, "no_card")["undo"] = {"older_task": True}
        return latest
    cid, fut = act_mod.CONFIRMS.open(UNDO_OLDER_ANSWERS)
    answer = "timeout"
    try:
        turn.emit({"type": "confirm", "id": cid,
                   "summary": f'Undo {latest.what} from your earlier task "{title}"?',
                   "note": "That isn't the task you're on now.", "timeout_s": act_mod.CONFIRM_TIMEOUT_S})
        answer = await act_mod.CONFIRMS.wait(turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
    finally:
        act_mod.CONFIRMS.close(cid)
        turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
    s = turn.tr.step("undo_older", {}, answer)
    s["undo"] = {"older_task": True}
    if answer == "confirm":
        return latest
    store.push_undo(latest)  # kept for later
    return None


async def _switch_model(turn: "agent_loop.Turn", mode: str, choice: str, rest: str) -> tuple[str, str]:
    """"Route to the best model", "switch to Claude", "go back to Oculiz":
    (what to say, or "" to answer the rest of the request with the new AI)."""
    from .. import edition

    if not edition.own_keys() and choice != "auto":
        # F51: v1 runs on Oculiz AI only: nothing else to switch or route to.
        return edition.V1_SWITCH, ""
    if choice not in ("auto", "best") and not await brain.is_connected(choice):
        # They asked for a specific AI that isn't connected: say so, keep the current one.
        return f"{brain.label(choice)} isn't connected. You can add it in Oculiz, under Settings, Connect AI.", ""
    STATE.choice[mode] = choice
    if mode == "companion":
        brain.set_choice(choice)  # saved: the engine and the orb's menu use it too
    try:
        stool, smodel = await brain.resolve(choice)
    except brain.NoModel:
        stool, smodel = "", ""
    turn.emit({"type": "model", "choice": choice, "tool": stool, "model": smodel,
               "label": brain.label(stool) if stool else "Oculiz AI"})
    if not stool:
        return brain.no_model_message(), ""  # nothing can answer: say why, not "switched to Oculiz AI"
    if rest:
        return "", rest
    if choice == "best":
        return f"Okay, {brain.label(stool)} will handle this from here.", ""
    return f"Okay, switched to {brain.label(stool)}.", ""


async def _say_once(turn: "agent_loop.Turn", path: str, msg: str, wait_s: float) -> None:
    """A shortcut's (or the router's question's) one spoken line."""
    turn.tr.set_path(path)
    await agent_loop._say(turn, HOST, msg, wait_s)


async def _screen_model_ok(turn: "agent_loop.Turn", guiding: bool) -> bool:
    """Before anything is captured: a request that needs the screen never
    goes to a local-only model (Ollama). When that's all there is, say so
    plainly and don't look."""
    choice = STATE.choice.get(turn.mode, "auto")
    try:
        tool, _ = await brain.resolve(choice)
    except brain.NoModel:
        return True  # the decide step says "connect an AI"
    if tool not in brain.LOCAL_ONLY:
        return True
    try:
        await brain.resolve_screen(choice)
        return True
    except brain.NoModel as e:
        turn.tr.set_path("guide" if guiding else "look")
        turn.tinfo["outcome"], turn.tinfo["error"] = "error", "no screen model"
        turn.emit({"type": "error", "no_model": True, "message": str(e) or brain.SCREEN_NEEDS_A_REAL_AI})
        return False


class CompanionHost:
    """What the loop needs from the companion and the OS. Every call looks
    the function up when it runs, so tests' stand-ins apply."""

    Guide = Guide

    @property
    def state(self) -> CompanionState:
        return STATE

    SETTLE_AFTER_CLICK_S = SETTLE_AFTER_CLICK_S

    def front_window(self) -> dict:
        try:
            return dict(platform.get().windows().front or {})
        except Exception:
            return {}

    def watch(self, kinds, callback, element: dict | None = None):
        """Watch events (window opened, focus, value) until the returned stop() is called."""
        P = platform.get()
        try:
            return P.watch(kinds, callback, element)
        except TypeError:
            return P.watch(kinds, callback)

    def skill_fast(self, prep, step):
        return _skill_fast(prep, step)

    def window_under(self, prep):
        P = platform.get()
        return P.windows(point=prep.cursor or P.cursor()).under

    def raw_controls(self, prep, query, rec=None):
        return _raw_controls(prep, query, rec)

    def capture(self, monitor):
        from .engine import private

        if not private.on():
            return platform.get().capture(monitor)
        prep = STATE.prepared  # Freefall parity, Private mode: only the shared app's window, the rest blacked out
        return private.shield(platform.get().capture(monitor), getattr(prep, "window", None) if prep else None)

    def follow_guided(self, prep, guide):
        return _follow_guided(prep, guide)

    def controls_for(self, prep, shot, raw):
        return _controls_for(prep, shot, raw)

    def focus_window(self, prep) -> dict:
        return _focus_window(prep)

    def keep_present_shot(self, shot, question: str) -> str:
        return _keep_present_shot(shot, question)

    def set_value_at(self, x: float, y: float, value: str) -> bool:
        from .platform.base import NotAttempted, Unsure

        try:
            return platform.get().perform({"rect": [x, y, 0, 0]}, "set_value", value)
        except NotAttempted:
            return False
        except Unsure:
            return self.value_at(x, y) == value  # no answer in time: what the field holds says it

    def perform(self, element: dict, action: str, value: str | None = None) -> bool:
        """The accessibility action (phase 5). Raises NotAttempted when refused before acting."""
        return platform.get().perform(element, action, value)

    def focused(self) -> dict | None:
        try:
            return platform.get().focused()
        except Exception:
            return None

    def secure_at(self, x: float, y: float) -> bool:
        """Phase 5 (e): the field at a point is a secure (password) field. When
        it can't be read, False: the OS layer refuses secure fields again."""
        try:
            return bool((platform.get().element_at(x, y, full=True) or {}).get("password"))
        except Exception:
            return False

    def look(self, prep):
        """One look at the screen for escalation's check (phase 5): the
        controls of the step's windows, every window id there, the front
        window and the focused element. ok=False when it can't be read."""
        from .escalate import Look

        P = platform.get()
        try:
            controls = _raw_controls(prep, "") if prep is not None else []
            m = prep.monitor if prep is not None else None
            wins = P.windows(area=(m.x, m.y, m.w, m.h) if m is not None else None)
            ids = tuple(w.get("hwnd") or 0 for w in [*wins.popups, *wins.stack])
            return Look(controls=controls, windows=ids, front=int(wins.front.get("hwnd") or 0), focused=P.focused())
        except Exception:
            return Look(ok=False)

    def record_skill_run(self, skill_id: str, auto: bool, ok: bool, seconds: float) -> None:
        from .. import skills as skills_mod

        skills_mod.record_run(skill_id, auto, ok, seconds)

    def monitor_count(self) -> int:
        return len(platform.get().displays())

    def snap(self, cmd, shot, controls):
        return _snap(cmd, shot, controls)

    def control_named_in(self, text, controls):
        return _control_named_in(text, controls)

    def screen_rect(self, a, shot):
        return _screen_rect(a, shot)

    def anchor(self, screen, source, control, controls):
        """What the overlay sends back to ask whether the ring is still on its target (anchor.check)."""
        try:
            return anchor.make(screen, source, control, controls)
        except Exception:  # noqa: BLE001 - the ring then simply stays where it was drawn
            return None

    def set_clipboard(self, text: str) -> bool:
        return _set_clipboard(text)

    def read_clipboard(self) -> str | None:
        """The clipboard's text before a copy, for its undo (phase 4)."""
        try:
            return platform.get().read_clipboard()
        except Exception:
            return None

    def typed_value(self, box: dict, x: float, y: float) -> str | None:
        """What a box holds after typing: the box itself when it has the cursor (readback.py), else what is at x, y."""
        from . import readback

        where, held = readback.cursor(platform.get(), box)
        return held.info.get("value") if where == readback.HERE else self.value_at(x, y)

    def value_at(self, x: float, y: float) -> str | None:
        """A field's value before set_value, for its undo (phase 4)."""
        try:
            return platform.get().value_of({"rect": [x, y, 0, 0]})
        except Exception:
            return None

    def input(self, kind: str, **args) -> bool:
        """Synthetic input through the shell socket; NoShell when it isn't there (T2)."""
        return platform.get().input(kind, **args)

    def open_url(self, url: str) -> None:
        platform.get().open_url(url)

    async def start_job(self, task: str, title: str) -> dict:
        from ..agents import jobs as agent_jobs

        return await agent_jobs.start(task, title, source="companion")

    def script_stream(self, text: str):
        return _script_stream(text)

    def log(self, msg: str) -> None:
        log(msg)

    def activity(self, *a, **k) -> None:
        _activity(*a, **k)


HOST = CompanionHost()


async def _script_stream(text: str):
    """A skill step's script, fed to the same parser a model's answer goes through."""
    yield text


def _activity(question: str, tool: str, model: str, status: str, timings: dict, saw_screen: bool, voice: bool,
              guiding: bool, error: str = "", mode: str = "companion") -> None:
    """The companion's line in Oculiz's Activity log."""
    try:
        from .. import hub

        if guiding and not question:
            question = "(next guided step)"
        hub.log_activity("app" if mode == "present" else "companion", question=question, tool=tool, model=model, status=status,
                         duration_ms=timings.get("spoken") or timings.get("first_line") or max(timings.values(), default=0),
                         kind="voice" if voice else "typed", saw_screen=saw_screen, error=error,
                         extra={"first_word_ms": timings.get("first_token")})
    except Exception:
        pass


def _friendly_error(msg: str, exc: BaseException | None = None) -> str:
    from .. import edition

    low = (msg or "").lower()
    # F107: a timeout says so, in code's words (in v1 too: it isn't "busy").
    if isinstance(exc, brain.ModelTimeout) or "timed out" in low or "took too long" in low or "timeout" in low:
        return FAIL_LINES["timeout"]
    if not edition.own_keys():
        return edition.busy_message(msg)  # F51: Oculiz AI only; its limits, else "busy"
    if any(k in low for k in ("busy", "capacity", "overloaded", " 503", " 529")):
        return FAIL_LINES["busy"]
    # The Oculiz server already words its own limits for people (daily
    # allowance used, service at capacity): show that, not a generic line.
    if "oculiz ai" in low or "oculiz's free ai" in low:
        import re

        clean = re.sub(r"^.*?error code:\s*\d+\s*-\s*", "", msg, flags=re.I | re.S).strip()
        clean = re.sub(r"^oculiz_ai error:\s*", "", clean, flags=re.I).strip()
        return clean[:300]
    if "402" in low or "credit" in low or "insufficient" in low:
        return "Your AI account is out of credit. Add credit on OpenRouter (or your provider), then try again."
    if "401" in low or "invalid api key" in low or "unauthorized" in low or "no auth" in low:
        return "Your AI key was rejected. Re-paste it in Oculiz → Settings → Connect AI."
    if "429" in low or "rate" in low:
        return "The AI is busy right now (rate limited). Try again in a few seconds."
    if "timeout" in low or "timed out" in low:
        return "The AI took too long to answer. Try again."
    return "Something went wrong talking to the AI: " + msg[:160]
