"""E8, live talk: a realtime two-way voice conversation with the engine. Talk while it works, interrupt it, quick
replies.

The live model only talks and listens. It never sees the screen and never acts. To get something done it calls one
tool, do_task(goal). The goal goes to the overlay as a normal request (the wake stream's channel, like "Hey Oculiz"),
so it runs as an ordinary engine turn: instant commands, the planner, safety, the mode, act() and the gate, with its
cards. The lines that turn says and its outcome go back to the live model as do_task's result, and the model speaks
them. During live talk the engine's own lines show as captions and aren't spoken twice.

    app (this module)  --WebSocket-->  worker GET /ai/live  --WebSocket-->  Gemini Live
    mic 16 kHz PCM  ->  realtimeInput.audio             serverContent audio 24 kHz  ->  speaker
    toolCall do_task  ->  the overlay runs the request  ->  toolResponse {outcome, said}

- Off by default, behind its own Settings row (`engine_live_talk`, a click only). Turning it on means "What leaves your
  computer" must be read again: its version 2 names the audio stream.
- The session ends on Esc twice, a spoken "stop", the Stop button, 60 s with no speech either way, or the worker's end
  (zero credits, a cap, the session limit).
- Barge-in: when the user's voice comes in while Oculiz is speaking, playback stops at once. That's a loud chunk from
  the mic, or the model saying it was interrupted.
- Mute: the audio isn't played; captions still show.
- Trace: one local file per session in the engine's trace folder (minutes, credits, tool calls, barge-ins and the
  outcome). It holds no audio and no transcript. The debug trace may keep transcripts under its own rules, never audio.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, Protocol

from ... import settings

SETTING_KEY = "engine_live_talk"
IN_RATE = 16000  # the mic, as Gemini Live takes it
OUT_RATE = 24000  # Gemini Live's audio out
CHUNK_MS = 100
SILENCE_END_S = 60.0
TASK_TIMEOUT_S = 300.0
BARGE_RMS = 0.04  # a mic chunk this loud while Oculiz speaks is the user talking over it
ESC_WINDOW_S = 1.0
_STOP_WORDS = re.compile(r"^\s*(?:stop|stop it|stop talking|that's all|band karo|bas|ruk jao)[.!]?\s*$", re.I)

OFF_LINE = "Live talk is off. Turn it on in Settings, under Engine."
DISCLOSURE_LINE = "Before live talk, please read 'What leaves your computer' in Settings, under Engine."
SIGNED_OUT_LINE = "Sign in to Oculiz to use live talk."
BUSY_LINE = "Live talk isn't available right now."
ENDS = {"credits": "You're out of credits, so live talk ended.", "daily_limit": "That's today's live talk minutes.",
        "session_max": "That's the longest a live talk can run. Start another if you like.",
        "silence": "Live talk ended after a minute of quiet.", "stop": "Live talk ended.", "escape": "Live talk ended.",
        "busy": BUSY_LINE}


def enabled() -> bool:
    return settings.load().get(SETTING_KEY) is True


def set_enabled(on: bool) -> bool:
    """Settings row only (its route checks the Settings window's key)."""
    settings.save_raw({SETTING_KEY: bool(on)})
    return enabled() is bool(on)


# -- the pieces a session talks through (real ones below; tests give fakes) --------------------------------------------

class Transport(Protocol):
    async def send(self, msg: dict) -> None: ...

    async def recv(self) -> Optional[dict]:
        """The next message, or None when the connection ended."""

    async def close(self) -> None: ...


class Speaker(Protocol):
    playing: bool

    def play(self, pcm: bytes) -> None: ...

    def stop(self) -> None:
        """Stop at once and drop anything queued (barge-in)."""


def rms(pcm: bytes) -> float:
    n = len(pcm) // 2
    if not n:
        return 0.0
    import array

    a = array.array("h")
    a.frombytes(pcm[:n * 2])
    return math.sqrt(sum(x * x for x in a) / n) / 32768.0


@dataclass
class Stats:
    minutes: int = 0
    credits: float = 0.0
    tool_calls: int = 0
    barge_ins: int = 0
    outcome: str = ""


class LiveSession:
    def __init__(self, *, transport: Transport, mic, speaker: Speaker,
                 hand_task: Callable[[str], Awaitable[dict]], publish: Callable[[dict], None],
                 muted: Callable[[], bool] = lambda: False, clock: Callable[[], float] = time.monotonic,
                 silence_s: float = SILENCE_END_S, session_id: str = "", trace=None,
                 on_end: Optional[Callable[[], None]] = None) -> None:
        self.transport, self.mic, self.speaker = transport, mic, speaker
        self.hand_task, self.publish, self.muted = hand_task, publish, muted
        self.clock, self.silence_s = clock, silence_s
        self.id = session_id or f"live-{uuid.uuid4().hex[:10]}"
        self.stats = Stats()
        self._end = asyncio.Event()
        self._reason = ""
        self._last_voice = clock()
        self._last_esc: Optional[float] = None
        self._tasks: set = set()
        self.on_end = on_end  # ends the engine task too (Esc twice, "stop", the Stop button)
        if trace is None:
            from .trace import EngineTrace

            trace = EngineTrace(self.id)
        self.trace = trace

    # -- control --------------------------------------------------------------------------------------------------
    def stop(self, reason: str = "stop") -> None:
        if not self._end.is_set():
            self._reason = reason
            self._end.set()
        try:
            self.speaker.stop()
        except Exception:
            pass

    def escape(self, at: Optional[float] = None) -> bool:
        t = self.clock() if at is None else at
        if self._last_esc is not None and 0 <= t - self._last_esc <= ESC_WINDOW_S:
            self.stop("escape")
            return True
        self._last_esc = t
        return False

    @property
    def ended(self) -> bool:
        return self._end.is_set()

    # -- run ------------------------------------------------------------------------------------------------------
    async def run(self) -> Stats:
        self.trace.event("live_start")
        self.publish({"type": "live_state", "on": True, "id": self.id})
        pumps = [asyncio.ensure_future(self._pump_mic()), asyncio.ensure_future(self._pump_upstream()),
                 asyncio.ensure_future(self._watch_silence())]
        try:
            await self._end.wait()
        finally:
            for p in pumps:
                p.cancel()
            for t in list(self._tasks):
                t.cancel()
            try:
                self.speaker.stop()
            except Exception:
                pass
            try:
                await self.transport.close()
            except Exception:
                pass
            try:
                close = getattr(self.mic, "close", None)
                if close is not None:
                    close()
            except Exception:
                pass
            if self.on_end is not None:
                try:
                    self.on_end()
                except Exception:
                    pass
            for p in list(PENDING.values()):
                if not p.fut.done():
                    p.fut.cancel()
            self.stats.outcome = self._reason or "ended"
            self.trace.event("live_end", outcome=self.stats.outcome, minutes=self.stats.minutes,
                             credits=self.stats.credits, tool_calls=self.stats.tool_calls,
                             barge_ins=self.stats.barge_ins)
            self.publish({"type": "live_state", "on": False, "id": self.id, "reason": self.stats.outcome,
                          "line": ENDS.get(self.stats.outcome, "Live talk ended.")})
        return self.stats

    async def _pump_mic(self) -> None:
        try:
            async for pcm in self.mic:
                if self.ended:
                    return
                loud = rms(pcm) >= BARGE_RMS
                if loud:
                    self._last_voice = self.clock()
                    if self.speaker.playing:
                        self._barge("voice")
                await self.transport.send({"realtimeInput": {"audio": {
                    "data": base64.b64encode(pcm).decode("ascii"), "mimeType": f"audio/pcm;rate={IN_RATE}"}}})
        except asyncio.CancelledError:
            raise
        except Exception:
            self.stop("mic")

    def _barge(self, why: str) -> None:
        self.speaker.stop()
        self.stats.barge_ins += 1
        self.trace.event("live_barge_in", why=why)

    async def _pump_upstream(self) -> None:
        try:
            while not self.ended:
                msg = await self.transport.recv()
                if msg is None:
                    self.stop(self._reason or "upstream_closed")
                    return
                await self._on(msg)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.stop("upstream")

    async def _on(self, msg: dict) -> None:
        o = msg.get("oculizLive")
        if isinstance(o, dict):
            if "minute" in o:
                self.stats.minutes = int(o.get("minute") or 0)
                self.stats.credits = float(o.get("credits") or 0)
                self.trace.event("live_minute", minute=self.stats.minutes, credits=self.stats.credits)
            if o.get("end"):
                self.stop(str(o["end"]))
            return
        sc = msg.get("serverContent")
        if isinstance(sc, dict):
            if sc.get("interrupted"):
                if self.speaker.playing:
                    self._barge("model")
            for part in ((sc.get("modelTurn") or {}).get("parts") or []):
                data = (part.get("inlineData") or {}) if isinstance(part, dict) else {}
                if str(data.get("mimeType", "")).startswith("audio/pcm") and data.get("data"):
                    self._last_voice = self.clock()
                    if not self.muted():
                        self.speaker.play(base64.b64decode(data["data"]))
            you = (sc.get("inputTranscription") or {}).get("text")
            if you:
                self._last_voice = self.clock()
                self.publish({"type": "live_caption", "who": "you", "text": str(you)[:300]})
                _debug(self.id, f"[you] {you}")
                if _STOP_WORDS.match(str(you)):
                    self.stop("stop")
                    return
            said = (sc.get("outputTranscription") or {}).get("text")
            if said:
                self.publish({"type": "live_caption", "who": "oculiz", "text": str(said)[:300]})
                _debug(self.id, f"[oculiz] {said}")
        tc = msg.get("toolCall")
        if isinstance(tc, dict):
            for call in tc.get("functionCalls") or []:
                if isinstance(call, dict):
                    t = asyncio.ensure_future(self._tool(call))
                    self._tasks.add(t)
                    t.add_done_callback(self._tasks.discard)

    async def _tool(self, call: dict) -> None:
        cid, name = str(call.get("id") or ""), str(call.get("name") or "")
        goal = " ".join(str((call.get("args") or {}).get("goal") or "").split())[:600]
        self.stats.tool_calls += 1
        if name != "do_task" or not goal:
            result = {"outcome": "refused", "said": ["Only do_task with a goal is available."]}
        else:
            t0 = self.clock()
            try:
                result = await asyncio.wait_for(self.hand_task(goal), TASK_TIMEOUT_S)
            except asyncio.TimeoutError:
                result = {"outcome": "timeout", "said": ["That took too long, so I stopped waiting."]}
            except asyncio.CancelledError:
                raise
            except Exception:
                result = {"outcome": "error", "said": ["Something went wrong with that."]}
            self.trace.event("live_tool", goal_len=len(goal), outcome=result.get("outcome", ""),
                             ms=int((self.clock() - t0) * 1000))
        self._last_voice = self.clock()
        if not self.ended:
            await self.transport.send({"toolResponse": {"functionResponses": [
                {"id": cid, "name": "do_task", "response": {"outcome": result.get("outcome", ""),
                                                             "said": [str(x)[:300] for x in result.get("said", [])][:12]}}]}})

    async def _watch_silence(self) -> None:
        while not self.ended:
            await asyncio.sleep(min(1.0, self.silence_s / 4))
            if self._tasks:
                self._last_voice = self.clock()  # a task is running: that isn't quiet
            if self.clock() - self._last_voice >= self.silence_s:
                self.stop("silence")
                return


def _debug(request_id: str, text: str) -> None:
    """The debug trace's own rules: words may be kept there (on, local), never audio."""
    try:
        from .. import debug_trace

        if debug_trace.enabled():
            debug_trace.said(text[:500], request_id=request_id)
    except Exception:
        pass


# -- do_task: through the overlay as a normal request ------------------------------------------------------------------

@dataclass
class _Pending:
    id: str
    goal: str
    fut: "asyncio.Future"
    said: list = field(default_factory=list)


PENDING: dict[str, _Pending] = {}
SESSION: Optional[LiveSession] = None


def active() -> bool:
    return SESSION is not None and not SESSION.ended


def claim(words: str) -> Optional[str]:
    """entry.run: is this request a live session's do_task? Its id, or None."""
    w = " ".join(str(words or "").split())
    for p in PENDING.values():
        if p.goal == w and not p.fut.done():
            return p.id
    return None


def progress(task_id: Optional[str], text: str) -> None:
    p = PENDING.get(task_id or "")
    if p is not None and text:
        p.said.append(str(text)[:300])


def report(task_id: Optional[str], outcome: str, line: str = "") -> None:
    p = PENDING.pop(task_id or "", None)
    if p is None or p.fut.done():
        return
    said = list(p.said)
    if line and line not in said:
        said.append(line)
    p.fut.set_result({"outcome": outcome, "said": said})


def overlay_task(publish: Callable[[dict], None]) -> Callable[[str], Awaitable[dict]]:
    async def hand(goal: str) -> dict:
        tid = uuid.uuid4().hex[:10]
        fut = asyncio.get_running_loop().create_future()
        PENDING[tid] = _Pending(tid, " ".join(goal.split()), fut)
        x, y = _pointer()
        # the overlay runs it as an ordinary request, like "Hey Oculiz" (its own wake handler, on the pointer's display)
        publish({"type": "wake", "command": " ".join(goal.split()), "x": x, "y": y, "live_task": tid})
        try:
            return await fut
        finally:
            PENDING.pop(tid, None)
    return hand


# -- the real pieces --------------------------------------------------------------------------------------------------

class WorkerTransport:
    """The worker's live route over a WebSocket, signed in with the account's token (never a provider key)."""

    def __init__(self, ws) -> None:
        self.ws = ws

    @classmethod
    async def open(cls, server: str, token: str) -> "WorkerTransport":
        import websockets

        url = server.replace("https://", "wss://").replace("http://", "ws://").rstrip("/") + "/ai/live"
        ws = await websockets.connect(url, additional_headers={"Authorization": f"Bearer {token}"}, max_size=2 ** 22)
        return cls(ws)

    async def send(self, msg: dict) -> None:
        await self.ws.send(json.dumps(msg))

    async def recv(self) -> Optional[dict]:
        try:
            raw = await self.ws.recv()
        except Exception:
            return None
        try:
            return json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
        except ValueError:
            return {}

    async def close(self) -> None:
        await self.ws.close()


class MicStream:
    """The microphone, through the companion's own capture path (voice/pa.py, the talk mic), as 100 ms PCM chunks."""

    def __init__(self) -> None:
        self._q: "asyncio.Queue[Optional[bytes]]" = asyncio.Queue()
        self._loop = asyncio.get_event_loop()
        self._stream = None

    def _start(self) -> None:
        import sounddevice as sd

        from ...voice import pa
        from ...voice.devices import pick_input

        def cb(indata, frames, t, status) -> None:
            self._loop.call_soon_threadsafe(self._q.put_nowait, bytes(indata))

        self._stream = pa.open_stream(lambda: sd.RawInputStream(
            samplerate=IN_RATE, channels=1, dtype="int16", blocksize=int(IN_RATE * CHUNK_MS / 1000),
            device=pick_input("talk")[0], callback=cb))

    def __aiter__(self):
        if self._stream is None:
            self._start()
        return self

    async def __anext__(self) -> bytes:
        b = await self._q.get()
        if b is None:
            raise StopAsyncIteration
        return b

    def close(self) -> None:
        from ...voice import pa

        pa.close_stream(self._stream, abort=True)
        self._stream = None
        self._q.put_nowait(None)


class PcmSpeaker:
    """Oculiz's replies through the companion's own output path (voice/pa.py), at the live model's rate."""

    def __init__(self) -> None:
        self._q: "list[bytes]" = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.playing = False

    def play(self, pcm: bytes) -> None:
        from ...voice import mute

        if mute.muted():  # the test-only switch: silent
            return
        with self._lock:
            self._q.append(pcm)
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="oculiz-live-voice")
            self._thread.start()

    def _run(self) -> None:
        import sounddevice as sd

        from ...voice import pa

        self.playing = True
        try:
            with pa.stream(lambda: sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16")) as out:
                while not self._stop.is_set():
                    with self._lock:
                        pcm = self._q.pop(0) if self._q else None
                    if pcm is None:
                        break
                    for i in range(0, len(pcm), 4800):
                        if self._stop.is_set():
                            break
                        out.write(pcm[i:i + 4800])
        finally:
            self.playing = False

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            self._q.clear()
        self.playing = False


# -- starting and stopping (routes) ------------------------------------------------------------------------------------

def _pointer() -> tuple:
    try:
        from .. import platform

        x, y = platform.get().cursor()
        return x, y
    except Exception:
        return 0, 0


def _publish(ev: dict) -> None:
    """To the overlay, on the wake stream (only the display the pointer is on shows it)."""
    from .. import wake

    if "x" not in ev:
        ev = {**ev, **dict(zip(("x", "y"), _pointer()))}
    try:
        wake.LISTENER.publish(ev)
    except Exception:
        pass


async def start() -> dict:
    """The overlay's or Settings' Live button: start a session if everything allows it. {"ok", "line"}."""
    global SESSION
    from . import config

    if not enabled():
        return {"ok": False, "line": OFF_LINE}
    if not config.disclosure_seen():
        return {"ok": False, "line": DISCLOSURE_LINE}
    if active():
        return {"ok": True, "line": "Live talk is on."}
    from ... import oculiz_account

    token = oculiz_account.get_token()
    if not token:
        return {"ok": False, "line": SIGNED_OUT_LINE}
    try:
        transport = await WorkerTransport.open(oculiz_account.server_url(), token)
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        return {"ok": False, "line": LIVE_LIMIT_LINE if status == 429 else BUSY_LINE}
    from ...voice import mute

    SESSION = LiveSession(transport=transport, mic=MicStream(), speaker=PcmSpeaker(),
                          hand_task=overlay_task(_publish), publish=_publish, muted=lambda: MUTED or mute.muted(),
                          on_end=_end_engine_task)
    sess = SESSION

    async def run() -> None:
        global SESSION
        try:
            await sess.run()
        finally:
            if SESSION is sess:
                SESSION = None

    asyncio.ensure_future(run())
    return {"ok": True, "line": "Live talk is on. Talk any time; say stop or press Esc twice to end it."}


def _end_engine_task() -> None:
    from . import entry

    entry.stop("live_end")


LIVE_LIMIT_LINE = "You can't start live talk now: you may be out of credits or today's minutes."
MUTED = False


def stop(reason: str = "stop") -> bool:
    s = SESSION
    if s is None or s.ended:
        return False
    s.stop(reason)
    return True


def escape(at: Optional[float] = None) -> bool:
    s = SESSION
    return bool(s is not None and not s.ended and s.escape(at))


def set_muted(on: bool) -> bool:
    global MUTED
    MUTED = bool(on)
    return MUTED
