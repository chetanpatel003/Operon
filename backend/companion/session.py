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
import json
import re
import sys
import threading
import time
import uuid
import webbrowser
from dataclasses import dataclass, field

from .. import paths
from . import brain, capture, displays, intent, prompt, script, snapshot, speech, trace, uia
from .recorder import shared as shared_recorder

HISTORY_TURNS = 6
HISTORY_IDLE_RESET_S = 15 * 60
# A question this soon after one that looked at the screen looks again.
LOOK_FOLLOW_UP_S = 120
SETTLE_AFTER_CLICK_S = 0.45
MAX_MARKS = 4


@dataclass
class Guide:
    task: str
    steps: list[str] = field(default_factory=list)
    target: dict | None = None  # last target, shot coords + "screen" rect
    plan: list[str] = field(default_factory=list)  # the whole walkthrough, as planned up front
    current: int = 0  # which plan step we're on (1-based)
    # Replaying a taught skill: the skill, which step we're on, and whether
    # Oculiz clicks through on its own ("Do it for me").
    skill: dict | None = None
    skill_i: int = 0
    skill_auto: bool = False
    skill_started: float = 0.0
    skill_on_step: bool = False  # the last target was the step's own control (not a detour the AI found)
    skill_misses: int = 0
    # What an AI walkthrough pointed at, so a finished one can be kept as a skill.
    trail: list = field(default_factory=list)


@dataclass
class Prepared:
    """Context captured when the user started (key down / opened the type box),
    before Oculiz's own UI could take focus."""
    window: dict
    monitor: displays.Monitor | None
    cursor: tuple[int, int] | None
    shot: capture.Shot | None = None
    under: dict | None = None  # the app window under the mouse (often what "this" means)
    at: float = field(default_factory=time.time)


class CompanionState:
    def __init__(self) -> None:
        self.history: list[dict] = []
        self.last_turn_at = 0.0
        self.last_look_at = 0.0  # when a turn last took a screenshot
        self.guide: Guide | None = None
        self.prepared: Prepared | None = None
        self.speaker: speech.LineSpeaker | None = None
        self.cancel = threading.Event()
        self.turn_id = ""
        self.lock = threading.Lock()
        # The question Oculiz asked to look at the screen for (need_screen);
        # a "yes" / "go ahead" next turn answers it with the screen.
        self.pending_look: str = ""
        # The last real question asked, so "try again" can re-ask it (even
        # when that turn failed and never made it into the history).
        self.last_question: str = ""
        # Which AI answers, chosen in the model picker or by voice ("switch to
        # Claude", "route to the best model"): "auto" (Oculiz AI first), "best",
        # or a tool id. Kept per mode, so Present and the companion each remember theirs.
        self.choice: dict[str, str] = {"companion": "auto", "present": "auto"}
        # Present mode: the last screenshot kept in the Library, and a tiny
        # fingerprint of it, so an unchanged screen isn't saved twice.
        self.present_last: tuple[bytes, str] | None = None
        # The last finished AI walkthrough ({task, steps}), offered as a skill.
        self.last_trail: dict | None = None

    def reset_if_idle(self) -> None:
        if time.time() - self.last_turn_at > HISTORY_IDLE_RESET_S:
            self.history.clear()
            self.guide = None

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
def transcribe(audio, hint_words: list[str] | None = None) -> str:
    from .. import settings as app_settings
    from ..voice import stt

    if audio is None or audio.size == 0:
        return ""
    from .wake import loudness_fix

    audio = loudness_fix(audio)
    from .. import priority

    model = stt._get_model()
    lang = (app_settings.load().get("companion_language") or "en").strip() or None
    if lang == "auto":
        lang = None
    words = ["Oculiz"] + (hint_words or [])
    with priority.interactive():
        segments, _info = model.transcribe(
            audio, language=lang, vad_filter=True, **stt.FAST,
            initial_prompt="Vocabulary: " + ", ".join(words) + ".",
        )
        return " ".join(seg.text.strip() for seg in segments).strip()


# -- preparing ----------------------------------------------------------------
def prepare(monitor: dict | None, cursor: list | None, with_shot: bool = False) -> Prepared:
    """Remember the user's window (and optionally take the screenshot now)."""
    displays.enable_dpi_awareness()
    mon = displays.Monitor.from_dict(monitor) if monitor else None
    cur = (int(cursor[0]), int(cursor[1])) if cursor else displays.cursor_pos()
    if mon is None:
        mon = displays.monitor_at(*cur)
    prep = Prepared(window=displays.foreground_window(), monitor=mon, cursor=cur)
    try:
        prep.under = displays.window_at(*cur)
    except Exception:
        prep.under = None
    if with_shot:
        prep.shot = capture.capture(mon)
    STATE.prepared = prep
    return prep


def _raw_controls(prep: Prepared, query: str = "", rec: "snapshot.Recorder | None" = None) -> list[dict]:
    """Controls (physical pixels) of the window under the mouse and the active
    window, on the user's display. The window under the mouse comes first: it's
    what "this"/"here" usually means, and the active window may be another app.
    Controls the question names are kept first when there are too many."""
    m = prep.monitor
    if m is None:
        return []
    bounds = (m.x, m.y, m.w, m.h)
    # Topmost windows on this display (z-order), plus the one under the mouse
    # and the active one if they aren't among them.
    try:
        stack = displays.app_windows(bounds, limit=3)
    except Exception:
        stack = []
    try:
        popups = displays.popup_windows(bounds, limit=2)  # an open menu, dropdown or picker
    except Exception:
        popups = []
    if rec is not None:
        rec.stack, rec.popups = [dict(w) for w in stack], [dict(w) for w in popups]
    wins: list[dict] = []
    for w in [*popups, *stack, prep.under, prep.window]:
        h = (w or {}).get("hwnd") or 0
        if h and h not in [x["hwnd"] for x in wins] and len(wins) < 3 + len(popups):
            wins.append(w)
    t0 = time.perf_counter()

    def read(i: int, w: dict) -> list[dict]:
        t = time.perf_counter()
        first = not w.get("popup") and not any(x.get("popup") for x in wins[:i])
        raw = uia.elements(w["hwnd"], bounds, timeout=0.6 if w.get("popup") else 2.0 if first else 0.6,
                           keep_unnamed=bool(w.get("popup")))
        if rec is not None:
            rec.got_elements(w["hwnd"], raw)
        if w.get("popup"):
            for c in raw:
                c["popup"] = True
        if first and len(raw) < 6 and time.perf_counter() - t < 0.8:
            # Browsers and web-based apps build their accessibility tree on
            # the first request: ask once more and keep the better answer.
            again = uia.elements(w["hwnd"], bounds, timeout=1.0)
            if rec is not None:
                rec.got_elements(w["hwnd"], again)
            if len(again) > len(raw):
                raw = again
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
    return uia.prioritise(out, query, uia.MAX_ELEMENTS)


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
    proc = ((step.get("window") or {}).get("process") or "").lower()
    try:
        popups = displays.popup_windows(bounds, limit=2)
        wins = [w for w in displays.app_windows(bounds, limit=8) if (w.get("process") or "").lower() == proc][:2]
    except Exception:
        return None
    if not wins and not popups:
        return None
    raw: list[dict] = []
    for w in [*popups, *wins]:
        try:
            raw += uia.elements(w["hwnd"], bounds, timeout=0.6 if w.get("popup") else 1.2, keep_unnamed=bool(w.get("popup")))
        except Exception:
            continue
    if not raw:
        return None
    sw, sh = capture.scaled_size(m.w, m.h)
    shot = capture.Shot(b64="", w=sw, h=sh, monitor=m)
    controls = _controls_for(prep, shot, raw)
    hit = skills_mod.match_control(step, controls)
    return (shot, controls, hit) if hit is not None else None


def _fingerprint(jpeg: bytes) -> bytes:
    """A 32x18 greyscale thumbnail: enough to tell whether the screen changed."""
    import io

    from PIL import Image

    return Image.open(io.BytesIO(jpeg)).convert("L").resize((32, 18)).tobytes()


def _keep_present_shot(shot: capture.Shot, question: str) -> str:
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


def _focus_window(prep: Prepared) -> dict:
    """The app window this answer is about (not Oculiz's own windows): the
    overlay hides its marks while the user is in another window or tab."""
    import os

    own = {"oculiz.exe", "oculiz-backend.exe", os.path.basename(sys.executable).lower()}
    for w in (prep.window, prep.under):
        if w and w.get("hwnd") and (w.get("process") or "").lower() not in own:
            return {"hwnd": w["hwnd"], "title": w.get("title") or "", "process": w.get("process") or ""}
    return {}


def _controls_for(prep: Prepared, shot: capture.Shot, raw: list[dict] | None = None) -> list[dict]:
    """The controls, numbered, in screenshot coordinates."""
    if raw is None:
        raw = _raw_controls(prep)
    out = []
    for i, c in enumerate(raw, 1):
        x, y, w, h = c["rect"]
        sx, sy = shot.to_shot(x, y)
        out.append({**c, "id": i, "rect": [round(sx), round(sy), round(w / shot.sx), round(h / shot.sy)]})
    return out


def _snap(cmd: script.Command, shot: capture.Shot, controls: list[dict] | None = None) -> dict:
    """ring/target boxes snapped onto the real control under them."""
    a = dict(cmd.args)
    if cmd.cmd not in ("ring", "target") or a.get("snapped"):
        return a  # by control number: already exact
    box = (a["x"], a["y"], a["w"], a["h"])
    # The model copied an exact box from the CONTROLS list: already right.
    # (Re-snapping could only make it worse, e.g. onto a popup from another
    # app that happens to cover that spot.)
    for c in controls or []:
        if uia.iou(box, tuple(c["rect"])) >= 0.8:
            a["snapped"] = True
            return a
    cx, cy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    px, py = shot.to_screen(cx, cy)
    real = uia.clickable_at(px, py)
    if not real:
        return a
    rx, ry, rw, rh = real["rect"]
    sx, sy = shot.to_shot(rx, ry)
    real_shot = (sx, sy, rw / shot.sx, rh / shot.sy)
    if uia.should_snap((a["x"], a["y"], a["w"], a["h"]), real_shot):
        a.update(x=round(real_shot[0], 1), y=round(real_shot[1], 1),
                 w=round(real_shot[2], 1), h=round(real_shot[3], 1), snapped=True)
    return a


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
    return best


def _screen_rect(a: dict, shot: capture.Shot) -> list[float]:
    x, y = shot.to_screen(a["x"], a["y"])
    return [round(x), round(y), round(a["w"] * shot.sx), round(a["h"] * shot.sy)]


def _set_clipboard(text: str) -> bool:
    if sys.platform == "darwin":
        from . import macos

        return macos.set_clipboard(text)
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    data = (text + "\0").encode("utf-16-le")
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.03)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        user32.SetClipboardData(13, h)  # CF_UNICODETEXT
        return True
    finally:
        user32.CloseClipboard()


# -- the turn ----------------------------------------------------------------
async def run_turn(
    *,
    text: str | None,
    voice: bool,
    monitor: dict | None,
    cursor: list | None,
    continue_guide: bool = False,
    clicked: dict | None = None,
    look: bool = False,
    mode: str = "companion",
    skill: str = "",
    auto: bool = False,
):
    """Async generator of event dicts for one turn. `look` = the user has
    said Oculiz may look at the screen for this question. `mode` is
    "companion" (points and guides) or "present" (Present mode: looks every
    time, answers out loud, never draws)."""
    present = mode == "present"
    run_auto = bool(auto)
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    t0 = time.perf_counter()
    timings: dict[str, int] = {}

    def mark_time(name: str) -> None:
        timings[name] = round((time.perf_counter() - t0) * 1000)

    # A new turn interrupts whatever was being said.
    STATE.stop()
    STATE.cancel = threading.Event()
    cancel = STATE.cancel
    STATE.turn_id = turn_id = uuid.uuid4().hex[:10]
    STATE.reset_if_idle()
    # The turn's trace: one line, written off the hot path when the turn ends.
    tr = trace.Trace(turn_id, mode, voice, t0=t0)
    tinfo: dict = {"outcome": "", "error": "", "called": False, "prompt_chars": 0, "output_chars": 0,
                   "dropped": 0, "saw": False}
    meter: dict = {}
    snap_rec = snapshot.Recorder() if snapshot.enabled() else None
    reply_parts: list[str] = []

    def emit(ev: dict) -> None:
        loop.call_soon_threadsafe(q.put_nowait, ev)

    def on_voice(kind: str, line_id: str) -> None:
        if kind in ("start", "end"):
            emit({"type": f"line_{kind}", "id": line_id})

    async def produce() -> None:
        spoken: list[str] = []
        title = ""
        speaker: speech.LineSpeaker | None = None
        guiding_after = False
        nonlocal run_auto
        try:
            # What was captured when the user started (key down / type box
            # opened) belongs to this turn only; anything else (a follow-up
            # pill, the next guided step) looks at the screen afresh.
            prep, STATE.prepared = STATE.prepared, None
            if prep is None or time.time() - prep.at > 120 or continue_guide:
                prep = await asyncio.to_thread(prepare, monitor, cursor)
                STATE.prepared = None

            user_text = (text or "").strip()
            skill_start = None
            if skill and not continue_guide and not present:
                from .. import skills as skills_mod

                skill_start = skills_mod.get(skill)
                if not skill_start or not skill_start.get("steps"):
                    tr.set_path("skill")
                    tinfo["outcome"] = "error"
                    emit({"type": "error", "message": "That skill isn't there any more. Teach it again from the orb menu."})
                    return
                user_text = f"Run my skill: {skill_start['title']}"
            audio = None
            if voice:
                emit({"type": "status", "state": "transcribing"})
                audio = await asyncio.to_thread(shared_recorder().stop)
                mark_time("mic_stopped")

            if voice:
                user_text = await asyncio.to_thread(transcribe, audio)
                mark_time("transcribed")
                if not user_text:
                    tinfo["outcome"] = "no_input"
                    emit({"type": "error", "message": "I didn't catch that — hold the key while you talk.", "soft": True})
                    return
            if user_text:
                emit({"type": "heard", "text": user_text})
            elif not continue_guide:
                tinfo["outcome"] = "no_input"
                return
            if user_text and intent.is_retry(user_text) and STATE.last_question:
                user_text = STATE.last_question  # "try again" → the same question, asked again
            elif user_text and not continue_guide and skill_start is None:
                STATE.last_question = user_text

            # "Route to the best model", "switch to Claude", "go back to Oculiz".
            cmd_switch = intent.model_command(user_text) if not continue_guide and skill_start is None else None
            if cmd_switch:
                choice, rest = cmd_switch
                msg = ""
                if choice not in ("auto", "best") and not await brain.is_connected(choice):
                    # They asked for a specific AI that isn't connected: say so, keep the current one.
                    msg = (f"{brain.label(choice)} isn't connected. You can add it in Oculiz, "
                           f"under Settings, Connect AI.")
                    rest = ""
                else:
                    STATE.choice[mode] = choice
                    try:
                        stool, smodel = await brain.resolve(choice)
                    except brain.NoModel:
                        stool, smodel = "", ""
                    emit({"type": "model", "choice": choice, "tool": stool, "model": smodel,
                          "label": brain.label(stool) if stool else "Oculiz AI"})
                    if not rest:
                        if choice == "best":
                            msg = f"Okay, {brain.label(stool)} will handle this from here." if stool else "Okay."
                        else:
                            msg = f"Okay, switched to {brain.label(stool) if stool else 'Oculiz AI'}."
                if msg:
                    tr.set_path("model_switch")
                    tr.step("say", {"text": msg}, "spoken")
                    sp = speech.LineSpeaker(on_voice)
                    STATE.speaker = sp
                    lid = f"{turn_id}-1"
                    emit({"type": "line", "id": lid, "text": msg})
                    sp.say(lid, msg)
                    sp.finish()
                    await asyncio.to_thread(sp.wait, 30)
                    return
                user_text = rest

            # "Okay thanks" / "stop" while talking back and forth: end the conversation.
            if voice and user_text and not continue_guide and not present and intent.is_done(user_text):
                emit({"type": "convo_end"})
                tr.set_path("bye")
                sp = speech.LineSpeaker(on_voice)
                STATE.speaker = sp
                lid = f"{turn_id}-1"
                bye = "Anytime." if re.search(r"thank|cheers|\bta\b", user_text, re.I) else "Okay."
                emit({"type": "line", "id": lid, "text": bye})
                tr.step("say", {"text": bye}, "spoken")
                sp.say(lid, bye)
                sp.finish()
                await asyncio.to_thread(sp.wait, 10)
                return

            # Skills by voice: "watch me" starts teaching; "run my invoice skill" replays one.
            if user_text and not continue_guide and skill_start is None and not present:
                if intent.wants_teach(user_text):
                    emit({"type": "teach", "on": True})
                    tr.set_path("teach")
                    sp = speech.LineSpeaker(on_voice)
                    STATE.speaker = sp
                    lid = f"{turn_id}-1"
                    msg = "Okay, I'm watching. Do the task once, then press Done."
                    emit({"type": "line", "id": lid, "text": msg})
                    tr.step("say", {"text": msg}, "spoken")
                    sp.say(lid, msg)
                    sp.finish()
                    await asyncio.to_thread(sp.wait, 30)
                    return
                req = intent.skill_request(user_text)
                if req:
                    from .. import skills as skills_mod

                    found = await asyncio.to_thread(skills_mod.find, req[0])
                    if found and found.get("steps"):
                        skill_start = found
                        run_auto = run_auto or req[1]
                        user_text = f"Run my skill: {found['title']}"

            # Replaying a taught skill: which step comes next, now that the user
            # (or "Do it for me") has done the last one?
            skill_script, skill_ctx, sg, fast_hit = None, "", None, None
            if skill_start is not None:
                sg = Guide(task=skill_start["title"], plan=[x["say"] for x in skill_start["steps"]][:40], current=1,
                           skill=skill_start, skill_auto=run_auto, skill_started=time.time())
                emit({"type": "skill", "id": skill_start["id"], "title": skill_start["title"], "auto": run_auto,
                      "steps": len(skill_start["steps"])})
            elif continue_guide and STATE.guide is not None and STATE.guide.skill and not present:
                sg = STATE.guide
                cur = sg.skill["steps"][sg.skill_i] if sg.skill_i < len(sg.skill["steps"]) else None
                did = (clicked is None or bool(clicked.get("on_target"))) and not (clicked and clicked.get("scrolled"))
                if did and cur is not None and not sg.skill_on_step and sg.target:
                    # The AI pointed somewhere: was it the step's own control after all?
                    from .. import skills as skills_mod

                    sg.skill_on_step = skills_mod.names_match(sg.target.get("label", ""), cur["target"].get("name", ""))
                if did and cur is not None and sg.skill_on_step:
                    if sg.skill_auto and cur["action"] == "type" and sg.target and sg.target.get("screen"):
                        x, y, w, h = sg.target["screen"]
                        await asyncio.to_thread(uia.set_value_at, x + w / 2, y + h / 2, cur.get("value", ""))
                    sg.skill_i += 1
                    sg.skill_misses = 0
            skill_step = sg.skill["steps"][sg.skill_i] if sg is not None and sg.skill_i < len(sg.skill["steps"]) else None

            # Look at the screen only when this question is about it.
            allowed = look or present
            pending, STATE.pending_look = STATE.pending_look, ""
            if pending and not allowed and intent.is_yes_look(user_text):
                user_text, allowed = pending, True  # "yes, take a look" answers the earlier question
            # A follow-up soon after a turn that looked ("do it for me", "what
            # next") is still about the screen.
            follow_up = bool(STATE.history) and time.time() - STATE.last_look_at < LOOK_FOLLOW_UP_S
            see = bool(allowed or continue_guide or skill_start is not None or STATE.guide is not None
                       or intent.needs_screen(user_text) or follow_up)
            if sg is not None and skill_step is None:
                see = False  # the skill is finished: nothing left to find

            shot, controls = None, []
            if see:
                if continue_guide:
                    await asyncio.sleep(SETTLE_AFTER_CLICK_S)
                emit({"type": "status", "state": "looking"})
                if skill_step is not None:
                    # Fast path: just the taught app's windows, no screenshot.
                    fast = await asyncio.to_thread(_skill_fast, prep, skill_step)
                    if fast is not None:
                        shot, controls, fast_hit = fast
                        mark_time("controls")
                        emit({"type": "shot", **shot.meta(), "window": _focus_window(prep)})
            if see and shot is None:
                if continue_guide or prep.under is None:
                    try:
                        prep.under = await asyncio.to_thread(displays.window_at, *(prep.cursor or displays.cursor_pos()))
                    except Exception:
                        prep.under = None
                query = user_text
                if skill_start is not None:
                    query = " ".join(x["target"].get("name", "") for x in skill_start["steps"][:2])
                elif continue_guide and STATE.guide is not None and STATE.guide.skill:
                    sk_steps = STATE.guide.skill["steps"]
                    query = " ".join(x["target"].get("name", "") for x in sk_steps[STATE.guide.skill_i:STATE.guide.skill_i + 2])
                elif continue_guide and STATE.guide is not None:
                    g = STATE.guide
                    near = g.plan[max(0, g.current - 1):g.current + 1] if g.plan else []
                    query = " ".join([g.task, *near, *(g.steps[-1:] if g.steps else [])])
                raw_task = (asyncio.create_task(asyncio.to_thread(_raw_controls, prep, query, snap_rec))
                            if not present else None)
                shot = await asyncio.to_thread(capture.capture, prep.monitor)
                mark_time("captured")
                if shot is not None:
                    STATE.last_look_at = time.time()
                raw = await raw_task if raw_task is not None else []
                if shot is None:
                    tinfo["outcome"] = "error"
                    tinfo["error"] = "capture failed"
                    emit({"type": "error", "message": "I couldn't see your screen just now. Try again in a moment."})
                    return
                controls = _controls_for(prep, shot, raw)
                mark_time("controls")
                emit({"type": "shot", **shot.meta(), "window": _focus_window(prep)})
                if present:
                    lib_id = await asyncio.to_thread(_keep_present_shot, shot, user_text)
                    if lib_id:
                        emit({"type": "screen", "lib_id": lib_id})
            prep.shot = None  # never keep a screenshot longer than the turn that needed it
            tinfo["saw"] = shot is not None

            # Point at the replayed skill's step (from the screen's real
            # controls, so no model and no wait); the AI only steps in when
            # the control isn't there (a menu to open first, another window
            # in front), and as a last resort the user does that one step.
            if sg is not None:
                from .. import skills as skills_mod

                sk = sg.skill
                steps_ = sk["steps"]
                if sg.skill_i >= len(steps_):
                    skill_script = skills_mod.done_script(sk)
                    await asyncio.to_thread(skills_mod.record_run, sk["id"], sg.skill_auto, True,
                                            time.time() - sg.skill_started)
                else:
                    c = fast_hit or (skills_mod.match_control(steps_[sg.skill_i], controls) if controls else None)
                    if c is not None:
                        skill_script = skills_mod.step_script(sk, sg.skill_i, c, first=skill_start is not None)
                        sg.skill_on_step = True
                    elif sg.skill_misses >= 3:
                        # Still can't find it: the user does this one by hand, then presses Done.
                        st = steps_[sg.skill_i]
                        name = st["target"].get("name") or "this step"
                        skill_script = (f"step({sg.skill_i + 1}, {len(steps_)})\n"
                                        f"say({json.dumps(st['say'] + '. I can’t spot ' + name + ' right now, so do this one yourself and press Done.', ensure_ascii=False)})\n"
                                        f"wait_for_user({json.dumps(st['say'][:40], ensure_ascii=False)})\n")
                        sg.skill_on_step = True
                    else:
                        sg.skill_misses += 1
                        sg.skill_on_step = False
                        skill_ctx = skills_mod.fallback_context(sk, sg.skill_i)
                sg.current = min(sg.skill_i + 1, len(steps_))

            if skill_script is not None:
                tool, model = "skill", ""
            else:
                try:
                    tool, model = await brain.resolve(STATE.choice.get(mode, "auto"))
                except brain.NoModel:
                    tinfo["outcome"] = "error"
                    tinfo["error"] = "no model"
                    emit({"type": "error", "no_model": True, "message":
                          "Connect an AI in Oculiz first — open Oculiz, then Settings → Connect AI."})
                    return
            if tool == "oculiz_ai":
                from .. import ai_models

                guiding = continue_guide or STATE.guide is not None or intent.wants_guide(user_text)
                if not ai_models.is_model(model):
                    # Auto: a strong screen reader for guidance, a quick one for questions, text models otherwise.
                    await asyncio.to_thread(ai_models.refresh_status)
                    # With a screenshot, Gemini when the server has it; otherwise let
                    # the server choose ("oculiz-ai"): its free OpenRouter vision
                    # models come first. Pinning Cloudflare's Llama 4 Scout made
                    # every screen question wait 10 s and then time out.
                    gem = ai_models.first_available(*(("gemini-flash", "gemini-flash-lite") if guiding
                                                      else ("gemini-flash-lite", "gemini-flash")))
                    model = ((gem if ai_models.available(gem) else "oculiz-ai")
                             if shot is not None else ai_models.auto_pick(user_text)[0])
                elif shot is not None and not ai_models.MODELS[model]["vision"]:
                    picked = model
                    model = ai_models.for_image(model)
                    emit({"type": "notice", "message": f"{ai_models.label(picked)} can't see screens, so {ai_models.label(model)} looked for you."})
            if tool != "skill":
                emit({"type": "status", "state": "thinking", "model": model})
                emit({"type": "model", "choice": STATE.choice.get(mode, "auto"), "tool": tool, "model": model,
                      "label": brain.label(tool, model)})

            # A question in the middle of a walkthrough ("suggest a developer
            # name", "what does this field mean") is an aside: answer it and
            # keep the walkthrough on the same step, instead of dropping it.
            aside = (not continue_guide and sg is None and not present and STATE.guide is not None
                     and not STATE.guide.skill and bool(user_text))
            guide = STATE.guide if (continue_guide or aside) else None
            if not continue_guide and not aside:
                STATE.guide = None
            if sg is not None:
                STATE.guide = guide = sg
            if present:
                guide = None
            # Which of today's branches this is (the trace's path/profile).
            tr.set_path("present" if present else "skill" if sg is not None else "guide_continue" if continue_guide
                        else "guide_aside" if aside else "query" if shot is None
                        else "guide" if intent.wants_guide(user_text) else "look")
            tr.set_model(tool, model)
            if shot is not None:
                cur_shot = shot.to_shot(*prep.cursor) if prep.cursor and shot.monitor.contains(*prep.cursor) else None
                context = prompt.context_block(
                    shot_w=shot.w, shot_h=shot.h, cursor=cur_shot, window=prep.under or prep.window, controls=controls,
                    monitor_count=len(displays.monitors()),
                    guide={"task": guide.task, "steps": guide.steps, "plan": guide.plan, "current": guide.current} if guide else None,
                    clicked=clicked if guide else None,
                    asked=user_text if aside else "",
                )
            else:
                context = prompt.context_text(window=prep.under or prep.window)
            if (shot is not None and not present and not continue_guide and STATE.guide is None
                    and skill_script is None and intent.wants_guide(user_text)):
                context += "\n" + prompt.GUIDE_HINT
            if tool == "oculiz_ai" and STATE.choice.get(mode, "auto") == "auto":
                context += "\n" + prompt.ROUTE_HINT
            if skill_ctx:
                context += "\n\n" + skill_ctx
            try:
                from .. import memory

                if user_text and not continue_guide and skill_start is None:
                    memory.learn_from(user_text)
                mem = memory.prompt_block(limit=12)
                if mem:
                    context += "\n" + mem
            except Exception:
                pass
            ask = user_text if user_text else "(continue)"
            messages = [*STATE.history[-HISTORY_TURNS * 2:],
                        {"role": "user", "content": f"{context}\n\nUser: {ask}"}]

            speaker = speech.LineSpeaker(on_voice)
            STATE.speaker = speaker
            parser = script.ScriptParser(shot.w, shot.h, controls) if shot is not None else script.ScriptParser(1, 1)
            system = prompt.SYSTEM_PRESENT if present else (prompt.SYSTEM if shot is not None else prompt.SYSTEM_BLIND)
            marks_drawn = 0
            line_id = ""
            line_no = 0
            pending_marks: list[dict] = []
            got_target = False
            look_now = False  # the model said it needs the screen: look and re-ask

            marked_lines: set[str] = set()
            line_texts: dict[str, str] = {}

            def auto_mark(lid: str) -> None:
                """A line that names something on screen but drew nothing: ring
                that control, so what's said is always shown."""
                nonlocal marks_drawn
                if not lid or lid in marked_lines or shot is None or not controls or got_target:
                    return
                c = _control_named_in(line_texts.get(lid, ""), controls)
                if c is None or marks_drawn >= MAX_MARKS + 2:
                    return
                x, y, w, h = c["rect"]
                marks_drawn += 1
                marked_lines.add(lid)
                tr.line_control(lid, c)
                emit({"type": "mark", "kind": "ring", "x": float(x), "y": float(y), "w": float(w), "h": float(h),
                      "label": "", "control": c.get("id"), "snapped": True, "auto": True, "line": lid})

            def new_line(say_text: str) -> None:
                nonlocal line_id, line_no
                auto_mark(line_id)
                line_no += 1
                line_id = f"{turn_id}-{line_no}"
                line_texts[line_id] = say_text
                emit({"type": "line", "id": line_id, "text": say_text})
                if pending_marks:
                    marked_lines.add(line_id)
                for m in pending_marks:
                    emit({**m, "line": line_id})
                pending_marks.clear()
                if say_text.strip():
                    speaker.say(line_id, say_text)
                    spoken.append(say_text)
                else:
                    # Marks with nothing to say: show them right away.
                    emit({"type": "line_start", "id": line_id})

            async def handle(cmd: script.Command) -> None:
                nonlocal title, got_target, guiding_after, marks_drawn, look_now
                if cmd.cmd == "say":
                    if got_target:
                        tr.step("say", cmd.args, "ignored:after_target")
                        return  # a guided step stops at its target
                    new_line(cmd.args["text"])
                    tr.step("say", cmd.args, "spoken", line=line_id)
                    if line_no == 1:
                        mark_time("first_line")
                elif cmd.cmd == "need_screen":
                    if shot is None and not got_target and not present:
                        # The word patterns (intent.needs_screen) missed it; the
                        # model knows better. Holding the talk key is already the
                        # user's go-ahead, so look straight away and ask again with
                        # the screenshot instead of asking "can I look?".
                        look_now = True
                    tr.step("need_screen", cmd.args, "look_now" if look_now else "ignored")
                elif present and cmd.cmd in ("plan", "step", "wait_for_user", "done", "need_screen", "handoff"):
                    tr.step(cmd.cmd, cmd.args, "ignored:present")
                    return  # Present mode answers; guiding is the companion's job
                elif cmd.cmd in script.MARKS:
                    if (shot is None or present) and cmd.cmd != "card":
                        tr.step(cmd.cmd, cmd.args, "ignored:no_screen")
                        return  # nothing to draw on (or Present mode, which never draws)
                    if cmd.cmd == "target" and got_target:
                        tr.step(cmd.cmd, cmd.args, "ignored:after_target")
                        return
                    if cmd.cmd != "target" and cmd.cmd != "card":
                        if marks_drawn >= MAX_MARKS:
                            tr.step(cmd.cmd, cmd.args, "ignored:max_marks")
                            return  # keep the screen clean
                        marks_drawn += 1
                    args = await asyncio.to_thread(_snap, cmd, shot, controls)
                    cid = args.get("control")
                    ctl = next((x for x in controls if x.get("id") == cid), None) if cid else None
                    tr.step(cmd.cmd, args, "snapped" if args.get("snapped") else "drawn", control=ctl)
                    if ctl is not None and line_id:
                        tr.line_control(line_id, ctl)  # the spoken line this mark belongs to
                    if cmd.cmd in ("target",) and tr.rec["path"] == "look":
                        tr.set_path("guide")  # the model started guiding on its own
                    ev = {"type": "mark", "kind": cmd.cmd, **args}
                    if cmd.cmd == "target":
                        got_target = True
                        guiding_after = True
                        ev["screen"] = _screen_rect(args, shot)
                        g = STATE.guide or Guide(task=guide.task if guide else (user_text or "the task"))
                        g.steps.append(args.get("label") or "click")
                        g.target = ev
                        STATE.guide = g
                        if not g.skill:
                            cid = args.get("control")
                            c = next((x for x in controls if x.get("id") == cid), None) if cid else None
                            if c is not None and c.get("name"):
                                win = prep.under or prep.window or {}
                                g.trail.append({"action": "click", "target": {"name": c["name"], "kind": c.get("kind", "")},
                                                "window": {"title": win.get("title", ""), "process": win.get("process", "")}})
                        emit({"type": "target", **{k: v for k, v in ev.items() if k != "type"},
                              "line": line_id})
                    if line_id:
                        marked_lines.add(line_id)
                        emit({**ev, "line": line_id})
                    else:
                        pending_marks.append(ev)
                elif cmd.cmd == "plan":
                    g = STATE.guide or Guide(task=guide.task if guide else (user_text or "the task"))
                    g.plan = cmd.args["steps"]
                    STATE.guide = g
                    guiding_after = True
                    emit({"type": "plan", "steps": g.plan})
                    tr.step("plan", cmd.args, "planned")
                    if tr.rec["path"] == "look":
                        tr.set_path("guide")
                elif cmd.cmd == "step":
                    g = STATE.guide or Guide(task=guide.task if guide else (user_text or "the task"))
                    g.current = cmd.args["n"]
                    STATE.guide = g
                    total = cmd.args.get("total") or (len(g.plan) or None)
                    emit({"type": "step", "n": cmd.args["n"], "total": total})
                    tr.step("step", cmd.args, "shown")
                elif cmd.cmd == "wait_for_user":
                    guiding_after = True
                    g = STATE.guide or Guide(task=guide.task if guide else (user_text or "the task"))
                    g.steps.append(cmd.args.get("label") or "manual step")
                    g.target = None
                    STATE.guide = g
                    emit({"type": "wait_user", **cmd.args})
                    tr.step("wait_for_user", cmd.args, "waiting")
                elif cmd.cmd == "next":
                    if not got_target:
                        emit({"type": "next", **cmd.args})
                    tr.step("next", cmd.args, "ignored:after_target" if got_target else "shown")
                elif cmd.cmd == "done":
                    finished = STATE.guide
                    STATE.guide = None
                    guiding_after = False
                    emit({"type": "guide_done"})
                    tr.step("done", cmd.args, "guide_done")
                    if finished is not None and not finished.skill and len(finished.trail) >= 2:
                        # A walkthrough that worked: offer to keep it (replays instantly, no AI).
                        STATE.last_trail = {"task": finished.task, "steps": list(finished.trail), "at": time.time()}
                        emit({"type": "offer_skill", "task": finished.task, "steps": len(finished.trail)})
                elif cmd.cmd == "title":
                    title = cmd.args["text"]
                    tr.step("title", cmd.args, "set")
                elif cmd.cmd == "copy":
                    ok = await asyncio.to_thread(_set_clipboard, cmd.args["text"])
                    emit({"type": "notice", "message": "Copied to your clipboard" if ok else "Couldn't copy that"})
                    tr.step("copy", cmd.args, "copied" if ok else "failed")
                elif cmd.cmd == "open_url":
                    await asyncio.to_thread(webbrowser.open, cmd.args["url"])
                    emit({"type": "notice", "message": "Opened in your browser"})
                    tr.step("open_url", cmd.args, "opened")
                elif cmd.cmd == "handoff":
                    try:
                        from ..agents import jobs as agent_jobs

                        job = await agent_jobs.start(cmd.args["task"], cmd.args.get("title") or "", source="companion")
                        emit({"type": "handoff", "job": job["id"], "title": job["title"]})
                        tr.step("handoff", cmd.args, f"job:{job['id']}")
                    except Exception as e:  # agents unavailable (no key, etc.)
                        emit({"type": "notice", "message": f"Couldn't start that job: {e}"})
                        tr.step("handoff", cmd.args, "failed")

            first_token = True
            # If the chosen model is rate-limited before it says anything,
            # quietly try the next one instead of failing the turn.
            attempts = [(tool, model)]
            tried = 0
            if skill_script is None:
                tinfo["called"] = True
                tinfo["prompt_chars"] = len(system) + sum(len(str(m.get("content", ""))) for m in messages)
            while True:
                try:
                    meter.clear()
                    source = (_script_stream(skill_script) if skill_script is not None
                              else brain.stream(tool, model, system, messages, shot.b64 if shot is not None else None,
                                                meter=meter))
                    async for chunk in source:
                        if cancel.is_set():
                            break
                        tinfo["output_chars"] += len(chunk)
                        if snap_rec is not None:
                            reply_parts.append(chunk)
                        if first_token:
                            first_token = False
                            mark_time("first_token")
                            if tool == "oculiz_ai":
                                from .. import ai_models

                                actual = brain.LAST_ANSWERED_BY
                                if actual != model:
                                    model = actual if ai_models.is_model(actual) else "oculiz-ai"
                                    tr.set_model(tool, model)
                                    emit({"type": "model", "choice": STATE.choice.get(mode, "auto"), "tool": tool,
                                          "model": model, "label": brain.label(tool, model)})
                        for cmd in parser.feed(chunk):
                            await handle(cmd)
                            if look_now:
                                break
                        if look_now:
                            break
                    break
                except Exception as e:
                    if not first_token or cancel.is_set() or not brain.is_busy_error(e):
                        raise
                    brain.note_busy(tool, model, e)
                    tr.attempt_failed(tool, model, str(getattr(e, "detail", "") or e))
                    if tried == 0:
                        attempts += await brain.alternatives(tool, model)
                    tried += 1
                    if tried >= len(attempts) or tried > 3:
                        raise
                    log(f"turn {turn_id}: {tool}:{model} busy ({str(e)[:80]}), trying {attempts[tried][0]}:{attempts[tried][1]}")
                    tool, model = attempts[tried]
                    tr.set_model(tool, model)
                    tinfo["output_chars"] = 0
                    emit({"type": "model", "choice": STATE.choice.get(mode, "auto"), "tool": tool, "model": model,
                          "label": brain.label(tool, model)})
            if look_now and not cancel.is_set():
                speaker.stop()  # anything it began saying was said blind
                log(f"turn {turn_id}: {tool}:{model} asked to see the screen; looking and asking again")
                emit({"type": "look_now", "question": user_text})
                tr.set_path("look_now")
                tinfo["outcome"] = "look_now"
                return
            if not cancel.is_set():
                for cmd in parser.close():
                    await handle(cmd)
                auto_mark(line_id)
            tinfo["dropped"] = len(parser.dropped)
            if parser.dropped:
                log(f"turn {turn_id}: dropped {len(parser.dropped)} unparsable line(s)")
            if not spoken and not cancel.is_set():
                new_line("Sorry, I lost my train of thought there. Could you ask again?")
            if pending_marks and not cancel.is_set():
                new_line(" ")
            speaker.finish()
            emit({"type": "status", "state": "speaking"})
            await asyncio.to_thread(speaker.wait, 180)
            mark_time("spoken")

            assistant_text = " ".join(spoken)
            STATE.history.extend([
                {"role": "user", "content": ask if not continue_guide else "(I did that step — continue)"},
                {"role": "assistant", "content": assistant_text or "(no answer)"},
            ])
            STATE.history = STATE.history[-HISTORY_TURNS * 2:]
            STATE.last_turn_at = time.time()
            if tool != "skill":
                brain.note_ok(tool, model)
            log(f"turn {turn_id} via {tool}:{model} timings(ms)={json.dumps(timings)} lines={len(spoken)}")
            _activity(user_text, tool, model, "answered", timings, shot is not None, voice, continue_guide, mode=mode)
            tinfo["outcome"] = tinfo["outcome"] or "answered"
            if snap_rec is not None and shot is not None and not present:
                snapshot.save_in_background(snapshot.build(prep, snap_rec, shot, path=tr.rec["path"]),
                                            "".join(reply_parts), log=log)
        except asyncio.CancelledError:
            tinfo["outcome"] = "cancelled"
            raise
        except Exception as e:  # any model/provider error, in plain words
            msg = str(e)
            if hasattr(e, "detail"):
                msg = getattr(e, "detail") or msg
            log(f"turn {turn_id} failed: {e!r}")
            loc = locals()
            _activity(loc.get("user_text") or (text or ""), loc.get("tool", ""), loc.get("model", ""), "error",
                      timings, loc.get("shot") is not None, voice, continue_guide, error=_friendly_error(msg))
            emit({"type": "error", "message": _friendly_error(msg)})
            tinfo["outcome"] = "error"
            tinfo["error"] = _friendly_error(msg)
        finally:
            if speaker is not None and cancel.is_set():
                speaker.stop()
            try:
                outcome = "cancelled" if cancel.is_set() else (tinfo["outcome"] or "answered")
                tr.finish(outcome, timings=timings, meter=meter, prompt_chars=tinfo["prompt_chars"],
                          output_chars=tinfo["output_chars"], called_model=tinfo["called"],
                          error=tinfo["error"], saw_screen=tinfo["saw"], dropped=tinfo["dropped"])
                tr.submit()  # queued for the writer thread: never waits on the disk
            except Exception:
                pass
            emit({"type": "end", "guiding": bool(STATE.guide) and guiding_after, "title": title,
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


def _friendly_error(msg: str) -> str:
    low = msg.lower()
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
