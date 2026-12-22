"""The debug trace (PR I, Chetan 15 Dec 2026: "no privacy, keep everything", for the dashboard).

A SECOND local file next to the turn trace: `<data dir>/logs/companion-debug.jsonl`, user-only (0600), never uploaded
or synced, kept 7 days (pruned when the first line of a run is written). The turn trace (trace.py) is unchanged and
keeps its redaction; this file keeps everything as it was, for debugging:

    {"type": "turn", ... "words", "input": typed|voice|pill|card, "front_app", "front_title"}
    {"type": "model_call", ... "stage", "model", "answered_by", "system", "messages", "reply", "ms", "first_token_ms",
     "tokens" (input, output, and cached / cache_write when the provider reports them), "provider", "cost",
     "outcome"}       images sent to a model: logs/debug-images/<request_id>-<n>.jpg (768 px edge)
    {"type": "step", ... "n", "command", "target", "tier", "gate", "result", "reason", "phases"}
    {"type": "said", ... "text"} or {"type": "said", ... "card", "answer"}
    {"type": "end", ... "outcome", "latency_ms"}

Every line has `ts` (ISO time, ms), `ms` (since its turn started), `request_id` and `task_id`.

Secrets are still scrubbed: this launch's token, tickets, API keys and other secret-shaped values, and anything typed
into a secure field (written as "[secure field]", never the value).

The setting `debug_trace` (settings.json, a Settings row, click only) is OFF by default (Chetan, 16 Dec 2026: testers'
builds record nothing extra; he turns it on for his own Mac in Settings → Debug log). RELEASE GATE
(docs/files-terminal-manual-checks.md): DEFAULT_ON must be False in every v* tag (tests/test_debug_trace.py fails
otherwise), and no release path may name it.

Writes go through the turn trace's background writer: the turn never waits on the disk.
"""

from __future__ import annotations

import base64
import contextvars
import io
import itertools
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from .. import paths

DEBUG_FILE = "companion-debug.jsonl"
IMAGES_DIR = "debug-images"
KEEP_DAYS = 7
IMAGE_EDGE = 768
SECURE = "[secure field]"
SETTING = "debug_trace"
# Off (Chetan, 16 Dec 2026). RELEASE GATE: False in every v* tag (tests/test_debug_trace.py checks it).
DEFAULT_ON = False

# Under pytest nothing is written unless a test says so (it then gets its own data folder).
TESTING_ALLOWED = False

# stage of a model call from the client's x-oculiz-kind (any other kind, or none: the caller's stage, else "answer")
KIND_STAGE = {"intent": "intent", "autopilot_decide": "decide", "files": "files", "guide": "guide", "look": "look",
              "query": "answer", "ask": "answer", "job": "job", "search": "job", "play": "play"}

_REQ: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("oculiz_debug_req", default=None)
_STAGE: contextvars.ContextVar[str] = contextvars.ContextVar("oculiz_debug_stage", default="")
_turns: dict[str, dict] = {}       # request_id -> its context (turn, t0, pending turn line, image counter)
_cards: dict[str, dict] = {}       # card id -> {request_id, text}
_pruned = False
_lock = threading.Lock()


# -- the switch -------------------------------------------------------------------------------------------------------
def enabled() -> bool:
    if "pytest" in sys.modules and not TESTING_ALLOWED:
        return False
    try:
        from .. import settings

        v = settings.load().get(SETTING)
    except Exception:
        v = None
    return DEFAULT_ON if v is None else v is True


def set_enabled(on: bool) -> bool:
    """A click on the Settings row: the only way it changes (the generic save drops it)."""
    from .. import settings

    settings.save_raw({SETTING: bool(on)})
    return enabled()


def log_path() -> Path:
    return paths.data_dir() / "logs" / DEBUG_FILE


def images_dir() -> Path:
    return paths.data_dir() / "logs" / IMAGES_DIR


# -- scrubbing ----------------------------------------------------------------------------------------------------------
_PATTERNS = [
    re.compile(r"(?i)\b(token|ticket|api[_-]?key|key|secret|password|access_token|refresh_token)=([^&\s\"']+)"),
    re.compile(r"\bsk-(?:ant-|or-|proj-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\b(?:gsk|xai|pplx|ghp|gho|github_pat)_[A-Za-z0-9_]{16,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-~+/=]{12,}"),
    re.compile(r"(?i)(x-oculiz-token|authorization)[\"']?\s*[:=]\s*[\"']?[^\s\"',}]{8,}"),
]
_SECRET_ENV = re.compile(r"(?i)(TOKEN|SECRET|API_KEY|_KEY|PASSWORD)$")


_secrets_cache: tuple = (0.0, [])
SECRETS_TTL_S = 60.0


def _known_secrets() -> list[str]:
    """This launch's secrets, read on the writer thread (the account token is a keychain read), kept a minute."""
    global _secrets_cache
    now = time.monotonic()
    if _secrets_cache[1] and now - _secrets_cache[0] < SECRETS_TTL_S:
        return _secrets_cache[1]
    out = []
    try:
        from .. import security

        out.append(security.token())
        out.extend(list(getattr(security, "_tickets", {}) or {}))
    except Exception:
        pass
    try:
        from .. import oculiz_account

        out.append(oculiz_account.get_token() or "")  # the account's sign-in token
    except Exception:
        pass
    for k, v in os.environ.items():
        if _SECRET_ENV.search(k) and v and len(v) >= 12:
            out.append(v)
    got = [s for s in out if s and len(s) >= 8]
    _secrets_cache = (now, got)
    return got


def _scrub_text(s: str, known: list[str]) -> str:
    for k in known:
        if k in s:
            s = s.replace(k, "[secret]")
    for p in _PATTERNS:
        if p.groups >= 2:
            s = p.sub(lambda m: f"{m.group(1)}=[secret]", s)
        elif p.groups == 1:
            s = p.sub(lambda m: f"{m.group(1)}: [secret]", s)
        else:
            s = p.sub("[secret]", s)
    return s


def scrub(obj: Any, known: Optional[list[str]] = None) -> Any:
    known = _known_secrets() if known is None else known
    if isinstance(obj, str):
        return _scrub_text(obj, known)
    if isinstance(obj, dict):
        return {k: scrub(v, known) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v, known) for v in obj]
    return obj


# -- the context of a turn ----------------------------------------------------------------------------------------------
def begin_turn(request_id: str, turn: Any, words: str, input_kind: str, t0: Optional[float] = None) -> None:
    """At the start of a turn (session.handle). The turn line waits for the front app (front()) or the next line."""
    if not enabled():
        return
    ctx = {"request_id": request_id, "turn": turn, "t0": t0 if t0 is not None else time.perf_counter(),
           "images": itertools.count(1), "pending": {"type": "turn", "words": words or "", "input": input_kind,
                                                       "front_app": "", "front_title": "", "_ts": time.time()}}
    _turns[request_id] = ctx
    _REQ.set(ctx)
    if len(_turns) > 200:  # turns that never ended (a crash): keep the newest
        for k in list(_turns)[:-100]:
            _turns.pop(k, None)


def front(request_id: str, f: Optional[dict]) -> None:
    ctx = _turns.get(request_id)
    if ctx is None or ctx.get("pending") is None:
        return
    if f:
        ctx["pending"]["front_app"] = str(f.get("app") or f.get("app_name") or f.get("app_id") or "")
        ctx["pending"]["front_title"] = str(f.get("window_title") or "")
    _flush_turn(ctx)


def _flush_turn(ctx: dict) -> None:
    p = ctx.pop("pending", None)
    if p is not None:
        ts = p.pop("_ts")
        _put(ctx, p, ts=ts)


def _ctx(request_id: Optional[str] = None) -> Optional[dict]:
    if request_id:
        return _turns.get(request_id)
    return _REQ.get()


def _task_id(ctx: Optional[dict]) -> Optional[str]:
    turn = (ctx or {}).get("turn")
    task = getattr(turn, "task", None)
    return getattr(task, "id", None) if task is not None else None


def _put(ctx: Optional[dict], rec: dict, ts: Optional[float] = None) -> None:
    now = time.time() if ts is None else ts
    t0 = (ctx or {}).get("t0")
    line = {"type": rec.pop("type"), "ts": _iso(now),
            "ms": round((time.perf_counter() - t0) * 1000) if t0 is not None and ts is None else (
                0 if t0 is not None else None),
            "request_id": (ctx or {}).get("request_id") or "", "task_id": _task_id(ctx), **rec}
    _enqueue(line, [])


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}" + \
        time.strftime("%z", time.localtime(t))


# -- events -------------------------------------------------------------------------------------------------------------
def said(text: str, request_id: Optional[str] = None) -> None:
    if not enabled() or not text:
        return
    ctx = _ctx(request_id)
    if ctx is not None:
        _flush_turn(ctx)
    _put(ctx, {"type": "said", "text": str(text)})


def _heard_via() -> str:
    try:  # 22 Dec: which one heard it, Deepgram or Whisper
        from . import session

        return str(session.LAST_HEARD_VIA or "")
    except Exception:
        return ""


def heard(text: str, *, clear: bool, audio_s: float, peak: float, hints: int, ms: int, request_id: Optional[str] = None) -> None:
    """What the speech-to-text made of a voice turn, with the clip's length and loudness: the way to see a real
    mishearing (and a mic that is too quiet) afterwards. Local debug log only, like every line here."""
    if not enabled():
        return
    ctx = _ctx(request_id)
    if ctx is not None:
        _flush_turn(ctx)
    _put(ctx, {"type": "heard", "text": str(text or ""), "clear": bool(clear), "audio_s": round(float(audio_s), 2),
               "peak": round(float(peak), 4), "hint_terms": int(hints), "ms": int(ms), "via": _heard_via()})


def hands_free(cid: str, text: str, answer: str, request_id: Optional[str] = None) -> None:
    """What a confirm card's keyless listen heard and what it made of it (yes, no or unclear). Local debug log only."""
    if not enabled():
        return
    _put(_ctx(request_id), {"type": "hands_free", "card": str(cid), "text": str(text or "")[:120], "answer": str(answer)})


def card(cid: str, ev: dict, request_id: Optional[str] = None) -> None:
    """A card was shown: its full text (summary, lines, choices) waits for the answer (card_answer)."""
    if not enabled() or not cid:
        return
    ctx = _ctx(request_id)
    parts = [str(ev.get(k)) for k in ("title", "summary", "question", "text") if ev.get(k)]
    for k in ("lines", "items", "choices", "files"):
        v = ev.get(k)
        if isinstance(v, (list, tuple)) and v:
            parts.append("\n".join(str(x if not isinstance(x, dict) else x.get("label") or x.get("name") or
                                       json.dumps(x, ensure_ascii=False)) for x in v))
    _cards[cid] = {"ctx": ctx, "text": "\n".join(parts), "kind": str(ev.get("kind") or "confirm")}
    if len(_cards) > 500:
        for k in list(_cards)[:-200]:
            _cards.pop(k, None)


def card_answer(cid: str, answer: str) -> None:
    c = _cards.pop(cid, None)
    if c is None or not enabled():
        return
    ctx = c["ctx"]
    if ctx is not None:
        _flush_turn(ctx)
    _put(ctx, {"type": "said", "card": c["text"], "kind": c["kind"], "answer": str(answer)})


def step(*, n: Optional[int], command: str, target: Optional[dict] = None, tier: str = "", gate: Any = None,
         result: str = "", reason: str = "", phases: Optional[dict] = None, request_id: Optional[str] = None,
         ts: Optional[float] = None) -> None:
    if not enabled():
        return
    ctx = _ctx(request_id)
    if ctx is not None:
        _flush_turn(ctx)
    tgt = None
    if target:
        tgt = {"role": str(target.get("role") or target.get("kind") or ""), "name": str(target.get("name") or "")}
        secure = bool(target.get("password") or target.get("secure"))
        if "value" in target or secure:
            tgt["value"] = SECURE if secure else target.get("value")
        if secure:
            command = _secure_command(command)
    _put(ctx, {"type": "step", "n": n, "command": command, "target": tgt, "tier": tier, "gate": gate,
               "result": result, "reason": reason, "phases": phases}, ts=ts)


def _secure_command(command: str) -> str:
    """The value of a type/set_value into a secure field never reaches the file."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', f'"{SECURE}"', command) if '"' in command else f"{command} {SECURE}"


def end(request_id: str, outcome: str, latency_ms: Optional[int]) -> None:
    ctx = _turns.pop(request_id, None)
    if not enabled():
        return
    if ctx is not None:
        _flush_turn(ctx)
    _put(ctx, {"type": "end", "outcome": outcome, "latency_ms": latency_ms})


class stage:
    """with debug_trace.stage("resolver"): a model call made inside is labelled with that stage."""

    def __init__(self, name: str) -> None:
        self.name, self._tok = name, None

    def __enter__(self):
        self._tok = _STAGE.set(self.name)
        return self

    def __exit__(self, *exc):
        _STAGE.reset(self._tok)
        return False


# -- model calls (backend/clients/base.py wraps every client's complete()) -----------------------------------------------
def wrap_complete(fn):
    import functools
    import inspect

    sig = inspect.signature(fn)

    @functools.wraps(fn)  # keeps the client's own signature (callers look for max_tokens and the like)
    async def complete(self, *args, **kwargs):
        # a call that ends before the server answers must not carry the last call's credits, model or usage
        for attr, blank in (("credits_used", 0.0), ("answered_by", ""), ("usage", None), ("answered_provider", "")):
            if attr in self.__dict__ or hasattr(type(self), attr):
                try:
                    setattr(self, attr, blank)
                except Exception:
                    pass
        if not enabled():
            async for chunk in fn(self, *args, **kwargs):
                yield chunk
            return
        try:
            a = sig.bind(self, *args, **kwargs).arguments
        except TypeError:
            a = {}
        model, messages, system = a.get("model", ""), a.get("messages") or [], a.get("system")
        image_b64, images_b64 = a.get("image_b64"), a.get("images_b64")
        t0 = time.perf_counter()
        first_ms = None
        out: list[str] = []
        chunks: list[list[int]] = []  # [ms since the call started, characters] per piece of the reply
        outcome = "answered"
        try:
            async for chunk in fn(self, *args, **kwargs):
                if first_ms is None:
                    first_ms = round((time.perf_counter() - t0) * 1000)
                if len(chunks) < 400:
                    chunks.append([round((time.perf_counter() - t0) * 1000), len(chunk)])
                out.append(chunk)
                yield chunk
        except GeneratorExit:
            outcome = "closed"  # the caller stopped reading (enough, or a timeout): what came is kept
            raise
        except BaseException as e:  # noqa: BLE001  (an error, a timeout, a cancel: written, then raised)
            outcome = "error:" + type(e).__name__
            raise
        finally:
            try:
                model_call(self, model, messages, system, image_b64, images_b64, "".join(out),
                           round((time.perf_counter() - t0) * 1000), first_ms, outcome, chunks)
            except Exception:
                pass

    complete._debug_wrapped = True  # type: ignore[attr-defined]
    return complete


def lookup_call(stage_name: str, request: dict, result: dict, ms: int) -> None:
    """A server lookup that isn't a chat model (the worker's /ai/play): a model_call line with the request as its one
    message and the answer as its reply."""
    if not enabled():
        return
    ctx = _ctx()
    if ctx is not None:
        _flush_turn(ctx)
    _put(ctx, {"type": "model_call", "stage": stage_name, "model": "", "answered_by": str(result.get("via") or ""),
               "system": "", "messages": [{"role": "user", "content": json.dumps(request, ensure_ascii=False)}],
               "reply": json.dumps(result, ensure_ascii=False), "ms": ms, "first_token_ms": None, "tokens": None,
               "cost": result.get("credits"), "outcome": "answered" if result.get("url") else (
                   str(result.get("reason") or "none"))})


def model_call(client, model, messages, system, image_b64, images_b64, reply, ms, first_ms, outcome,
               chunks=None) -> None:
    ctx = _ctx()
    if ctx is not None:
        _flush_turn(ctx)
    imgs: list[tuple[str, str]] = []  # (file name, base64)

    def name_for(b64: str) -> dict:
        n = next(ctx["images"]) if ctx is not None else int(time.time() * 1000) % 100000
        fname = f"{(ctx or {}).get('request_id') or 'none'}-{n}.jpg"
        imgs.append((fname, b64))
        return {"image": fname}

    msgs = []
    for m in messages or []:
        m = dict(m)
        c = m.get("content")
        if isinstance(c, list):
            parts = []
            for p in c:
                if isinstance(p, dict) and p.get("type") == "image_url":
                    url = str((p.get("image_url") or {}).get("url") or "")
                    parts.append(name_for(url.split(",", 1)[1] if url.startswith("data:") else url))
                elif isinstance(p, dict) and p.get("type") == "image" and isinstance(p.get("source"), dict):
                    parts.append(name_for(str(p["source"].get("data") or "")))
                else:
                    parts.append(p)
            m["content"] = parts
        msgs.append(m)
    for b in ([*images_b64] if images_b64 else ([image_b64] if image_b64 else [])):
        if b:
            msgs.append(name_for(b))
    kind = str(getattr(client, "kind", "") or "")
    st = _STAGE.get() or KIND_STAGE.get(kind) or "answer"
    usage = getattr(client, "usage", None)
    rec = {"type": "model_call", "stage": st, "model": model or "",
           "answered_by": str(getattr(client, "answered_by", "") or getattr(client, "provider_name", "") or ""),
           "system": system or "", "messages": msgs, "reply": reply, "ms": ms, "first_token_ms": first_ms,
           "tokens": dict(usage) if isinstance(usage, dict) else None,
           # 22 Dec: where the call was answered and how much of its prompt came from the cache (tokens: cached)
           "provider": str(getattr(client, "answered_provider", "") or ""),
           "cost": getattr(client, "credits_used", None), "outcome": outcome, "chunks": chunks or []}
    t0 = (ctx or {}).get("t0")
    line = {"type": rec.pop("type"), "ts": _iso(time.time()),
            "ms": round((time.perf_counter() - t0) * 1000) if t0 is not None else None,
            "request_id": (ctx or {}).get("request_id") or "", "task_id": _task_id(ctx), **rec}
    _enqueue(line, imgs)


# -- writing (on the turn trace's writer thread) ----------------------------------------------------------------------
def _enqueue(line: dict, images: list) -> None:
    from . import trace

    trace._writer().put(lambda: _write(line, images))


def _write(line: dict, images: list) -> None:
    if "pytest" in sys.modules and not os.environ.get("OCULIZ_DATA_DIR"):
        return  # never the real data folder from a test
    global _pruned
    with _lock:
        if not _pruned:
            _pruned = True
            prune()
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        for fname, b64 in images:
            _save_image(fname, b64)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(scrub(line, _known_secrets()), ensure_ascii=False, separators=(",", ":"), default=str)
                          + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _save_image(fname: str, b64: str) -> None:
    d = images_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
        w, h = img.size
        k = IMAGE_EDGE / max(w, h)
        if k < 1:
            img = img.resize((max(1, round(w * k)), max(1, round(h * k))))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        data = buf.getvalue()
    except Exception:
        return  # not an image we can read: the line still names it
    p = d / fname
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(p, 0o600)


def prune(now: Optional[float] = None) -> None:
    """Lines older than KEEP_DAYS go; images older than that go. Called once a run, before its first line."""
    now = time.time() if now is None else now
    cut = now - KEEP_DAYS * 86400
    path = log_path()
    if path.exists():
        keep = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    ts = json.loads(ln).get("ts", "")
                    t = time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
                except Exception:
                    continue
                if t >= cut:
                    keep.append(ln)
        tmp = path.with_suffix(".jsonl.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, "".join(keep).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    d = images_dir()
    if d.exists():
        for p in d.iterdir():
            try:
                if p.stat().st_mtime < cut:
                    p.unlink()
            except OSError:
                pass


def _reset_for_tests() -> None:
    global _pruned, _secrets_cache
    _pruned = False
    _secrets_cache = (0.0, [])
    _turns.clear()
    _cards.clear()
