"""Background jobs: storage, the agent loop, and live events.

Every job lives in data_dir/jobs/<slug>-<id>/:
    job.json       what it is and where it's at (status, plan, result, files)
    events.jsonl   its activity log (what it did, step by step)
    output/        what it made for the user
    tmp/           its working files
    report.md      the ask and the final result, for later jobs to look up

Every tool call goes through the trust gate (F40, companion/gate.decide_job):
the job's scope comes from its task text (companion/scope.build, source
user); what it reads (pages, search results, files, app data) becomes its
entries, so the gate can trace a recipient, host or command back to them.
When the gate asks, the job pauses on "needs you" with a Confirm card whose
summary is written by code from the real arguments; only a Confirm/Cancel
with the card's id answers it (answer_confirm), never a typed reply or the
model. No answer in 24 hours counts as Cancel. The launch token and tickets
never reach job.json or events.jsonl (_redact).
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import re
import secrets
import sys
import time
import uuid
from pathlib import Path

from .. import capability_registry as registry
from .. import model_config
from .. import config
from .. import paths
from .. import settings as app_settings
from . import tools

JOB_CONFIRM_TIMEOUT_S = 24 * 3600  # a paused job waits this long for Confirm/Cancel, then cancels
ENTRY_MAX = 30          # what the job read, kept for the gate's tracing
ENTRY_TEXT_MAX = 20000  # as much as one tool result holds

MAX_STEPS = 80
MAX_WALL_S = 45 * 60
MAX_RUNNING = 2

# Cheap, capable tool-using models, best first (OpenRouter ids). PR E2: backend/model_config.py.
OPENROUTER_PREFERENCE = tuple(model_config.get("jobs_openrouter"))
OPENAI_DIRECT = model_config.get("jobs_openai")

SYSTEM = """\
You are a background helper that Oculiz started on the user's Windows PC to do one piece of work on \
your own. The user asked for it (usually by voice); the task below is what they want.

# Your folder
You work in {workspace}. Put deliverables in output/ and working files in tmp/. When you finish, \
output/ holds only what they asked for. Earlier jobs live next to your folder; their report.md says \
what each one did, if the user refers to earlier work.

# How to work
- Work out what they actually want and do it completely. Take the most direct route: the web for \
outside facts (web_search, fetch_url), make_file for every document, PDF, spreadsheet, deck, CSV or web \
page (write the full content yourself; it needs no Python), PowerShell for files and programs \
(run_command). Python may not be installed: use it only if `python --version` works.
- Make it the way a professional would: right format (a PDF means a PDF), complete, specific, polished \
and checked; recompute numbers. Save it where they asked (make_file save_to; else it stays in output/) \
and open it for them (open) when they'd want to see it.
- Never invent facts, sources, prices or the user's own details. Look them up, or ask.
- If the result depends on something only they know, do everything that doesn't, then ask_user \
once with all your questions together.
- Ask first (ask_user) before deleting, moving or overwriting their files outside your folder, \
sending anything to other people, buying anything, or changing system settings.
- For the user's own accounts (their email, calendar, Slack, Notion, GitHub, CRM...) use their \
connected apps: app_find_action to see what's possible, then app_run_action. {apps_line}
- Keep your plan current with update_plan as you go — it's the progress the user sees.
- When done, call finish with a short, warm summary that leads with the result and lists the files.

Today is {today}. The user's home folder is {home}.
"""


# ---------------------------------------------------------------------------- events
_subscribers: list[asyncio.Queue] = []


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    _subscribers.append(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    if q in _subscribers:
        _subscribers.remove(q)


def broadcast(ev: dict) -> None:
    for q in list(_subscribers):
        try:
            q.put_nowait(ev)
        except asyncio.QueueFull:
            pass


# ---------------------------------------------------------------------------- storage
def jobs_dir(create: bool = True) -> Path:
    d = paths.data_dir() / "jobs"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def _job_folders() -> list[Path]:
    """The job folders there are, without making the jobs folder (a read; F39)."""
    d = jobs_dir(create=False)
    return [p for p in d.iterdir() if p.is_dir()] if d.is_dir() else []


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:40].rstrip("-") or "job")


def _folder(job_id: str) -> Path | None:
    for p in _job_folders():
        if p.name.endswith("-" + job_id):
            return p
    return None


def load(job_id: str) -> dict | None:
    f = _folder(job_id)
    if not f or not (f / "job.json").exists():
        return None
    try:
        return json.loads((f / "job.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _redact(text: str) -> str:
    """The launch token and any live ticket never reach a job's files."""
    from .. import security

    if not text:
        return text
    out = security.scrub(text)
    tok = security.token()
    if tok and tok in out:
        out = out.replace(tok, "<redacted>")
    for t in list(security._tickets):
        if t in out:
            out = out.replace(t, "<redacted>")
    return out


def save(job: dict) -> None:
    f = Path(job["folder"])
    job["updated"] = time.time()
    tmp = f / "job.json.tmp"
    tmp.write_text(_redact(json.dumps(job, indent=2, ensure_ascii=False)), encoding="utf-8")
    tmp.replace(f / "job.json")


def log_event(job: dict, kind: str, text: str, **extra) -> dict:
    ev = json.loads(_redact(json.dumps({"t": time.time(), "kind": kind, "text": text, **extra}, ensure_ascii=False)))
    try:
        with open(Path(job["folder"]) / "events.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except OSError:
        pass
    broadcast({"type": "job_event", "id": job["id"], "event": ev})
    return ev


def events(job_id: str, limit: int = 300) -> list[dict]:
    f = _folder(job_id)
    if not f or not (f / "events.jsonl").exists():
        return []
    lines = (f / "events.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def list_jobs() -> list[dict]:
    out = []
    for p in _job_folders():
        jf = p / "job.json"
        if p.is_dir() and jf.exists():
            try:
                job = json.loads(jf.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.append(public(job))
    out.sort(key=lambda j: j.get("created", 0), reverse=True)
    return out


def public(job: dict) -> dict:
    keys = ("id", "title", "task", "status", "created", "updated", "plan", "result", "files",
            "question", "model", "steps", "error", "folder", "source")
    out = {k: job.get(k) for k in keys}
    out["files"] = _existing_files(job)
    c = job.get("confirm")
    out["confirm"] = {k: c.get(k) for k in ("id", "summary", "lines", "ai_line", "source", "note", "asked_at",
                                            "timeout_s")} if c else None
    return out


def _existing_files(job: dict) -> list[dict]:
    out_dir = Path(job["folder"]) / "output"
    files = []
    if out_dir.is_dir():
        for p in sorted(out_dir.rglob("*")):
            if p.is_file():
                files.append({"path": str(p), "name": str(p.relative_to(out_dir)), "size": p.stat().st_size})
    return files[:50]


def recover_after_restart() -> None:
    """Jobs that were running when Oculiz closed can't resume mid-step."""
    for p in _job_folders():
        jf = p / "job.json"
        if not jf.exists():
            continue
        try:
            job = json.loads(jf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if job.get("confirm"):  # its Confirm card can't be answered any more: nothing was done
            job.pop("confirm", None)
            job["question"] = ""
            job["status"] = "stopped"
            job["error"] = "Oculiz was closed while this was waiting for your OK, so it wasn't done. Ask it to carry on to try again."
            save(job)
        elif job.get("status") in ("running", "queued"):
            job["status"] = "stopped"
            job["error"] = "Oculiz was closed while this was running. Ask it to carry on to resume."
            save(job)


# ---------------------------------------------------------------------------- model
async def pick_model() -> tuple[str, str]:
    """(provider, model) for jobs. Needs a key that supports tool calling
    through the OpenAI-compatible API: OpenRouter or OpenAI."""
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return "fake", "scripted-test-agent"
    from .. import edition

    async def oculiz_ai() -> tuple[str, str]:
        # F51: jobs on Oculiz AI (the worker sends kind=job to tool-calling models)
        from .. import oculiz_account

        if not await oculiz_account.ensure_guest():
            raise RuntimeError("Sign in to Oculiz to run background jobs.")
        return "oculiz_ai", "oculiz-ai"

    if not edition.own_keys():
        return await oculiz_ai()
    pinned = (app_settings.load().get("agents_model") or "").strip()
    if config.get_key("openrouter"):
        if pinned:
            return "openrouter", pinned
        ids = {m["id"] for m in await registry.openrouter_catalogue()}
        for m in OPENROUTER_PREFERENCE:
            if m in ids:
                return "openrouter", m
        if ids:
            return "openrouter", OPENROUTER_PREFERENCE[0]
    if config.get_key("openai"):
        return "openai", pinned or OPENAI_DIRECT
    if config.get_key("anthropic"):
        return "anthropic", pinned or model_config.get("jobs_anthropic")
    if config.get_key("google"):
        return "google", pinned or model_config.get("jobs_gemini")
    return await oculiz_ai()  # own keys on, none that runs tools: Oculiz AI does the job


def _client(provider: str):
    if provider == "fake":
        return _FakeClient()
    from openai import AsyncOpenAI

    if provider == "oculiz_ai":
        from .. import oculiz_account

        return AsyncOpenAI(api_key=oculiz_account.get_token() or "", base_url=oculiz_account.server_url() + "/ai/v1",
                           default_headers={"x-oculiz-kind": "job"})
    if provider == "openrouter":
        from ..clients import openrouter_client

        return AsyncOpenAI(**openrouter_client.request_config(config.get_key("openrouter") or ""))
    if provider == "anthropic":
        from .claude_chat import ClaudeChat

        return ClaudeChat(config.get_key("anthropic") or "")
    if provider == "google":
        return AsyncOpenAI(api_key=config.get_key("google") or "",
                           base_url="https://generativelanguage.googleapis.com/v1beta/openai/")
    return AsyncOpenAI(api_key=config.get_key("openai") or "")


SEARCH_PROMPT = ("Search the web and answer concisely with the key facts, numbers and dates. "
                 "List every source URL you used at the end.\n\nQuery: {query}")
SEARCH_RULES = ("Answer from the web results, concisely: the key facts, numbers, dates and times that were asked for. Say it "
                "plainly when the results don't have it. List every source URL you used at the end. ")


CARD_RULES = ("Answer from the web results for a small card on the user's screen, in the user's language. Start with the "
              "answer itself. Plain text only: no markdown, no bold, no tables, no links. One to three short sentences; for "
              "several things (trains, headlines, fixtures) a short line each, at most 7, each starting with \"• \". Give "
              "the numbers, dates and times that were asked for. Say it plainly when the results don't have it. End with a "
              "line \"Sources: \" and at most 3 site names. ")


def _today() -> str:
    from datetime import datetime

    t = datetime.now().astimezone()
    return f"For the user it is {t:%A %d %B %Y, %H:%M} (UTC{t:%z})."


SEARCH_UNAVAILABLE = "Web search isn't available right now. Use fetch_url on a page you know instead."


def _with_sources(text: str, notes) -> str:
    urls = []
    for a in notes or []:
        a = a if isinstance(a, dict) else getattr(a, "model_dump", lambda: {})()
        url = (a.get("url_citation") or {}).get("url") or a.get("url")
        if url and url not in urls:
            urls.append(url)
    if urls:
        text += "\n\nSources:\n" + "\n".join(urls)
    return tools._truncate(text, 9000)


def card_text(text: str) -> str:
    """A search's answer as the card shows it: no markdown, the sources as site names, once."""
    import re

    body, _, _ = text.partition("\n\nSources:\nhttp")
    lines = []
    for x in body.split("\n"):
        x = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", x)
        x = re.sub(r"\*\*|__|`|^\s*#{1,6}\s+", "", x).strip()
        if re.fullmatch(r"[|\s:-]+", x or "-"):
            continue
        if x.startswith("|"):
            x = "• " + " · ".join(c.strip() for c in x.strip("|").split("|") if c.strip())
        lines.append(re.sub(r"^[-*]\s+", "• ", x))
    out = "\n".join(lines)
    if "Sources:" not in out:
        hosts = list(dict.fromkeys(re.findall(r"https?://(?:www\.)?([\w.-]+)", text)))[:3]
        out += "\nSources: " + ", ".join(hosts) if hosts else ""
    return out.strip()


async def _oculiz_search(query: str, card: bool = False) -> str:
    """F57: v1 searches through Oculiz AI (the worker's kind=search route:
    OpenRouter's web plugin, paid, zero data retention). No key of the
    user's. Only an answer the worker marks as searched (x-oculiz-search:
    web) counts: a server without the route would answer from memory."""
    import httpx

    from .. import oculiz_account

    token = oculiz_account.get_token() or ""
    if not token:
        return SEARCH_UNAVAILABLE
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(oculiz_account.server_url() + "/ai/v1/chat/completions",
                             headers={"authorization": "Bearer " + token, "x-oculiz-kind": "search"},
                             json={"model": "oculiz-ai", "stream": False,
                                   "messages": [{"role": "system", "content": (CARD_RULES if card else SEARCH_RULES) + _today()},
                                                {"role": "user", "content": query}]})  # the search runs on these words
    except Exception:
        return SEARCH_UNAVAILABLE
    if r.status_code != 200 or r.headers.get("x-oculiz-search") != "web":
        return SEARCH_UNAVAILABLE
    try:
        msg = r.json()["choices"][0]["message"]
    except Exception:
        return SEARCH_UNAVAILABLE
    return _with_sources(msg.get("content") or "", msg.get("annotations"))


SEARCH_ORDER = ("perplexity", "openrouter", "openai", "anthropic", "google")  # the user's own keys, cheapest first


def search_provider() -> str:
    """Which search runs: the first of the user's own keys that can search the web, else Oculiz AI (its server
    route, its daily cap). The user's direction, 18 Dec: with their own key, web search just works."""
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return "fake"
    from .. import edition

    if edition.own_keys():
        for p in SEARCH_ORDER:
            if config.get_key(p):
                return p
    return "oculiz_ai"


async def search(query: str, card: bool = False) -> str:
    """card: for the companion's card (short, plain text). A web search on the best key the user has (search_provider): an answer with its sources, or a line starting
    "Web search isn't available" / "search failed". A failed own-key search falls back to Oculiz AI once."""
    if card:
        out = await _search(query, True)
        return out if out.startswith(("search failed", "Web search isn't available")) else card_text(out)
    return await _search(query)


async def _search(query: str, card: bool = False) -> str:
    provider = search_provider()
    out = await (_oculiz_search(query, True) if card and provider == "oculiz_ai" else _web_search(provider, query))
    if provider == "fake":
        return out
    if provider != "oculiz_ai" and out.startswith(("search failed", "Web search isn't available")):
        alt = await _oculiz_search(query, card)
        if not alt.startswith(("search failed", "Web search isn't available")):
            return alt
    return out


async def _web_search(provider: str, query: str) -> str:
    """An answer with citations: through Oculiz AI in v1 (F57), or
    OpenRouter's web plugin on a cheap model with the user's own key."""
    if provider == "oculiz_ai":
        return await _oculiz_search(query)
    if provider == "anthropic":
        from . import claude_search

        return await claude_search.search(config.get_key("anthropic") or "", query)
    if provider == "openai":
        return await _openai_search(query)
    if provider == "google":
        return await _gemini_search(query)
    if provider == "perplexity":
        return await _perplexity_search(query)
    if provider != "openrouter":
        return SEARCH_UNAVAILABLE
    client = _client(provider)
    try:
        r = await client.chat.completions.create(
            model=model_config.get("jobs_web_search_openrouter"),
            messages=[{"role": "user", "content": SEARCH_PROMPT.format(query=query)}],
            extra_body={"plugins": [{"id": "web", "max_results": 6}]},
        )
    except Exception as e:
        return f"search failed: {e}"
    msg = r.choices[0].message
    return _with_sources(msg.content or "", getattr(msg, "annotations", None))


async def _openai_search(query: str) -> str:
    """OpenAI's own web search tool (Responses API) on the user's OpenAI key."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=config.get_key("openai") or "", timeout=60.0, max_retries=1)
    try:
        r = await client.responses.create(model=model_config.get("jobs_web_search_openai"),
                                          tools=[{"type": "web_search"}], input=SEARCH_PROMPT.format(query=query))
    except Exception as e:  # noqa: BLE001: the SDK's typed errors all end the same way here
        return f"search failed: {type(e).__name__}"
    urls = []
    for item in getattr(r, "output", None) or []:
        for part in getattr(item, "content", None) or []:
            for a in getattr(part, "annotations", None) or []:
                if getattr(a, "url", None):
                    urls.append(a.url)
    return _with_urls(getattr(r, "output_text", "") or "", urls)


async def _gemini_search(query: str) -> str:
    """Gemini with Google Search grounding on the user's Google AI key (the key goes in a header, never the URL)."""
    import httpx

    model = model_config.get("jobs_web_search_gemini")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": SEARCH_PROMPT.format(query=query)}]}], "tools": [{"google_search": {}}]}
    try:
        async with httpx.AsyncClient(timeout=60.0) as http:
            res = await http.post(url, json=body, headers={"x-goog-api-key": config.get_key("google") or ""})
        if res.status_code != 200:
            return f"search failed: Google said {res.status_code}"
        cand = (res.json().get("candidates") or [{}])[0]
    except Exception as e:  # noqa: BLE001
        return f"search failed: {type(e).__name__}"
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [])
    chunks = (cand.get("groundingMetadata") or {}).get("groundingChunks") or []
    return _with_urls(text, [(c.get("web") or {}).get("uri", "") for c in chunks])


async def _perplexity_search(query: str) -> str:
    """Perplexity's Sonar (a search model) on the user's Perplexity key, through its OpenAI-compatible API."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=config.get_key("perplexity") or "", base_url="https://api.perplexity.ai",
                         timeout=60.0, max_retries=1)
    try:
        r = await client.chat.completions.create(model=model_config.get("jobs_web_search_perplexity"),
                                                 messages=[{"role": "user", "content": SEARCH_PROMPT.format(query=query)}])
    except Exception as e:  # noqa: BLE001
        return f"search failed: {type(e).__name__}"
    cites = getattr(r, "citations", None) or (getattr(r, "model_extra", None) or {}).get("citations") or []
    return _with_urls(r.choices[0].message.content or "", [c for c in cites if isinstance(c, str)])


def _with_urls(text: str, urls) -> str:
    urls = list(dict.fromkeys(u for u in urls if u))
    if not text.strip():
        return "search failed: no answer"
    if urls and not all(u in text for u in urls[:3]):
        text = text.rstrip() + "\n\nSources:\n" + "\n".join(f"- {u}" for u in urls[:6])
    return text


# ---------------------------------------------------------------------------- running
_tasks: dict[str, asyncio.Task] = {}
_replies: dict[str, asyncio.Queue] = {}
_semaphore: asyncio.Semaphore | None = None


def _sem() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(MAX_RUNNING)
    return _semaphore


async def start(task: str, title: str = "", source: str = "app") -> dict:
    provider, model = await pick_model()  # fail fast, before making a folder
    job_id = uuid.uuid4().hex[:10]
    title = (title or task.split("\n")[0])[:60].strip() or "Background job"
    folder = jobs_dir() / f"{_slug(title)}-{job_id}"
    (folder / "output").mkdir(parents=True, exist_ok=True)
    (folder / "tmp").mkdir(parents=True, exist_ok=True)
    job = {
        "id": job_id, "title": title, "task": task, "status": "queued", "created": time.time(),
        "folder": str(folder), "plan": [], "result": "", "files": [], "question": "", "model": model,
        "provider": provider, "steps": 0, "error": "", "source": source, "messages": [],
    }
    save(job)
    log_event(job, "start", f"Started: {title}")
    broadcast({"type": "job_started", "id": job_id, "title": title})
    _launch(job)
    return public(job)


def _launch(job: dict) -> None:
    _replies[job["id"]] = asyncio.Queue()
    _tasks[job["id"]] = asyncio.create_task(_run(job["id"]))


class ConfirmPending(Exception):
    """A typed reply while the job waits for Confirm/Cancel: it never answers the card."""


async def reply(job_id: str, text: str) -> dict:
    job = load(job_id)
    if not job:
        raise KeyError(job_id)
    if job_id in _confirms or job.get("confirm"):
        raise ConfirmPending(job_id)
    text = text.strip()
    await _widen_scope(job, text)  # F44: the user's own follow-up words, never a tool's output
    if job["status"] == "needs_you" and job_id in _replies:
        await _replies[job_id].put(text)
        return public(job)
    # A follow-up on a finished/stopped job: carry on in the same folder.
    job["messages"].append({"role": "user", "content": text})
    job["status"] = "queued"
    job["error"] = ""
    save(job)
    log_event(job, "user", text)
    _launch(job)
    return public(job)


def stop(job_id: str) -> dict | None:
    t = _tasks.get(job_id)
    if t and not t.done():
        t.cancel()
    job = load(job_id)
    if job and job["status"] in ("running", "queued", "needs_you"):
        job["status"] = "stopped"
        save(job)
        log_event(job, "stop", "Stopped by you")
    return public(job) if job else None


async def _run(job_id: str) -> None:
    job = load(job_id)
    if not job:
        return
    async with _sem():
        job = load(job_id) or job
        job["status"] = "running"
        save(job)
        broadcast({"type": "job_status", "id": job_id, "status": "running"})
        try:
            await _loop(job)
        except asyncio.CancelledError:
            job = load(job_id) or job
            job["status"] = "stopped"
            save(job)
            raise
        except Exception as e:
            print(f"[agents] job {job_id} failed: {e!r}", file=sys.stderr)
            job["status"] = "failed"
            job["error"] = _friendly(str(e), job.get("provider") or "")
            save(job)
            log_event(job, "error", job["error"])
            broadcast({"type": "job_failed", "id": job_id, "title": job["title"], "message": job["error"]})


def _friendly(msg: str, provider: str = "") -> str:
    low = msg.lower()
    from .. import edition

    if not edition.own_keys() or provider == "oculiz_ai":
        return _oculiz_only_error(msg)
    if "402" in low or "credit" in low:
        return "Your AI account ran out of credit. Add credit, then ask it to carry on."
    if "401" in low or "unauthorized" in low:
        return "The AI key was rejected. Re-paste it in Settings → Connect AI."
    return msg[:300]


def _oculiz_only_error(msg: str) -> str:
    from .. import edition

    return edition.busy_message(msg)


async def _loop(job: dict) -> None:
    workspace = Path(job["folder"])
    provider, model = job.get("provider") or "openrouter", job["model"]
    client = _client(provider)
    system = SYSTEM.format(workspace=workspace, today=time.strftime("%A %d %B %Y"), home=str(Path.home()),
                           apps_line=await _apps_line())
    if not job["messages"]:
        job["messages"] = [{"role": "user", "content": job["task"]}]
    await _ensure_scope(job)
    started = time.time()

    while True:
        if job["steps"] >= MAX_STEPS + 6:
            await _finish(job, "I ran out of steps before finishing. Here's what's in the folder so far — "
                               "ask me to carry on and I'll pick up from here.", [])
            return
        if job["steps"] >= MAX_STEPS or time.time() - started > MAX_WALL_S:
            job["messages"].append({"role": "user", "content": (
                "You're out of time for this run. Stop now and call finish with what you have, "
                "saying clearly what's done and what isn't.")})
        resp = await client.chat.completions.create(
            model=model, messages=[{"role": "system", "content": system}, *job["messages"]],
            tools=tools.SCHEMAS, tool_choice="auto",
        )
        choice = resp.choices[0]
        msg = choice.message
        calls = msg.tool_calls or []
        job["messages"].append({
            "role": "assistant", "content": msg.content or "",
            **({"tool_calls": [c.model_dump() for c in calls]} if calls else {}),
            # Claude's own blocks (thinking included), replayed unchanged (claude_chat.py)
            **({"_claude": msg.raw_blocks} if getattr(msg, "raw_blocks", None) else {}),
        })
        job["steps"] += 1
        if msg.content and msg.content.strip():
            log_event(job, "note", msg.content.strip()[:600])
        if not calls:
            # A plain answer without finish(): treat it as the final message.
            await _finish(job, msg.content or "Done.", [])
            return
        for call in calls:
            name = call.function.name
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            if name == "finish":
                job["messages"].append({"role": "tool", "tool_call_id": call.id, "content": "finished"})
                await _finish(job, args.get("summary") or "", args.get("files") or [])
                return
            result = await _call_tool(job, provider, name, args)
            job["messages"].append({"role": "tool", "tool_call_id": call.id, "content": result})
        _compact(job)
        save(job)


async def _call_tool(job: dict, provider: str, name: str, args: dict) -> str:
    workspace = Path(job["folder"])
    args = args if isinstance(args, dict) else {}
    log_event(job, "tool", tools.describe_call(name, args), tool=name)
    try:
        stopped = await _gate(job, name, args)  # F40: every tool call, before it runs
        if stopped is not None:
            return stopped
        result = await _dispatch(job, provider, name, args, workspace)
        _remember(job, name, args, result)
        return result
    except PermissionError as e:
        return f"not allowed: {e}"
    except KeyError as e:
        return f"missing argument {e}"
    except Exception as e:
        return f"error: {e}"


async def _dispatch(job: dict, provider: str, name: str, args: dict, workspace: Path) -> str:
    if name == "update_plan":
        job["plan"] = [{"text": str(s.get("text", ""))[:120], "status": s.get("status", "pending")}
                       for s in (args.get("steps") or [])][:12]
        save(job)
        broadcast({"type": "job_plan", "id": job["id"], "plan": job["plan"]})
        return "plan updated"
    if name == "run_command":  # the gate asked first if it needed to (needs_approval, traced)
        command = args.get("command") or ""
        return await asyncio.to_thread(tools.run_command, workspace, command, args.get("timeout_s") or 120)
    if name == "write_file":
        return await asyncio.to_thread(tools.write_file, workspace, args["path"], args.get("content", ""))
    if name == "make_file":
        try:
            out = await asyncio.to_thread(tools.make_file, workspace, args.get("name") or args.get("path") or "",
                                          args.get("lines") or args.get("content") or [],
                                          str(args.get("save_to") or ""), bool(args.get("open")))
        except ValueError as e:  # deliverables.MakeError too
            return f"not made: {e}"
        job.setdefault("made", []).extend(out["made"])
        save(job)
        return out["message"]
    if name == "open_file":
        p = tools.resolve(workspace, str(args.get("path") or ""))
        if not p.exists():
            return f"not found: {p}"
        await asyncio.to_thread(tools.open_path, p)
        return f"opened {p}"
    if name == "read_file":
        return await asyncio.to_thread(tools.read_file, workspace, args["path"], args.get("offset") or 0, args.get("limit") or 400)
    if name == "list_dir":
        return await asyncio.to_thread(tools.list_dir, workspace, args.get("path") or ".")
    if name == "fetch_url":
        return await asyncio.to_thread(tools.fetch_url, args.get("url") or "")
    if name == "web_search":
        return await search(args.get("query") or "")
    if name == "ask_user":
        answer = await _ask(job, args.get("question") or "")
        return f"The user replied: {answer}"
    if name == "app_find_action":
        return await _app_find(args.get("task") or "")
    if name == "app_run_action":
        return await _app_run(job, args.get("action") or "", args.get("arguments") or {})
    return f"unknown tool {name}"


# ---------------------------------------------------------------------------- the trust gate (F40)
_confirms: dict[str, tuple[str, asyncio.Future]] = {}


async def _ensure_scope(job: dict) -> None:
    """The job's scope, from its task text (once; source user)."""
    if job.get("scope") is not None:
        return
    from ..companion import scope as scope_mod

    sc, info = await scope_mod.build(job["task"])
    job["scope"] = sc.to_dict()
    job["scope_info"] = info
    job.setdefault("entries", [])
    job.setdefault("approvals", [])
    save(job)
    log_event(job, "scope", f"What your request allows: {len(sc.rules)} rule(s)",
              actions=sorted({r.action for r in sc.rules}), outcome=info.get("outcome"))


async def _widen_scope(job: dict, text: str) -> None:
    """F44: a typed follow-up widens the job's scope with what its words
    allow (scope.build; source user). Only reply() calls this, with the
    user's own text: nothing a tool read (pages, files, search results) ever
    reaches it. The task's own scope is built first if it isn't yet."""
    from ..companion import scope as scope_mod
    from ..companion.tasks import Scope

    if not text:
        return
    await _ensure_scope(job)
    sc, info = await scope_mod.build(text)
    cur = Scope.from_dict(job.get("scope"))
    new = tuple(r for r in sc.rules if r not in cur.rules)
    if not new:
        return
    job["scope"] = Scope(cur.rules + new, set_at=cur.set_at).to_dict()
    save(job)
    log_event(job, "scope", f"Your follow-up also allows: {len(new)} rule(s)",
              actions=sorted({r.action for r in new}), outcome=info.get("outcome"), source="user")


async def _gate(job: dict, name: str, args: dict) -> str | None:
    """None: go ahead. Otherwise what the model is told instead of the result."""
    from ..companion import gate as gate_mod
    from ..companion.tasks import Scope

    tier = tools.tier_of(name, args, Path(job["folder"]))
    if name == "open_file":  # what the job made, and its folder, for the gate's check (never from the model)
        args = {**args, "_made": list(job.get("made") or []), "_folder": job["folder"]}
    d = gate_mod.decide_job(name, args, tier=tier, tools=tools.JOB_TOOLS, scope=Scope.from_dict(job.get("scope")),
                            entries=job.get("entries") or [], task=job.get("task") or "",
                            ai_summary=str(args.get("summary") or "") if name == "app_run_action" else "",
                            read_script=lambda p: _read_script(job, p))
    if d.row == "read_only":
        return None
    gate = {"row": d.row, "verdict": d.verdict, "tier": tier, "source": d.source}
    if d.verdict == gate_mod.PASS:
        log_event(job, "gate", f"Allowed: {d.summary or name}", tool=name, **gate)
        return None
    if d.verdict == gate_mod.REFUSE:
        log_event(job, "gate", f"Refused: {name} isn't a job tool", tool=name, **gate)
        return f"not allowed: {name} isn't one of your tools"
    answer = await _confirm(job, name, d)
    log_event(job, "gate", {"confirm": "You confirmed: ", "cancel": "You cancelled: ",
                            "timeout": "No answer in 24 hours, so I didn't do it: "}[answer] + (d.summary or name),
              tool=name, answer=answer, **gate)
    if answer == "confirm":
        job.setdefault("approvals", []).append({"action": name, "target": d.summary[:200], "source": d.source or "model",
                                                "at": time.time()})  # this call only: the scope never widens
        save(job)
        return None
    if answer == "timeout":
        return "The user didn't answer within 24 hours, so this was not done. Don't try it another way."
    return "The user said no (Cancel). This was not done. Don't try to do it another way; carry on without it or finish."


def _read_script(job: dict, path: str) -> str:
    """A script a run_command would run, for the network check (F43); "" if unreadable."""
    try:
        p = tools.resolve(Path(job["folder"]), path)
        return p.read_text(encoding="utf-8", errors="replace")[:200_000] if p.is_file() else ""
    except (OSError, ValueError):
        return ""


async def _confirm(job: dict, name: str, d) -> str:
    """Pause on "needs you" with a Confirm card until the user answers it
    (answer_confirm, with the card's id): confirm, cancel, or timeout."""
    cid = secrets.token_urlsafe(12)
    job["confirm"] = {"id": cid, "tool": name, "row": d.row, "summary": d.summary, "lines": list(d.lines),
                      "ai_line": d.ai_line, "source": d.source, "note": d.note, "asked_at": time.time(),
                      "timeout_s": JOB_CONFIRM_TIMEOUT_S}
    job["status"] = "needs_you"
    job["question"] = d.summary
    save(job)
    log_event(job, "question", "Asked you first: " + d.summary, tool=name)
    broadcast({"type": "job_needs_you", "id": job["id"], "title": job["title"], "message": d.summary[:140],
               "confirm": True})
    fut = asyncio.get_running_loop().create_future()
    _confirms[job["id"]] = (cid, fut)
    try:
        answer = await asyncio.wait_for(fut, JOB_CONFIRM_TIMEOUT_S)
    except asyncio.TimeoutError:
        answer = "timeout"
    finally:
        _confirms.pop(job["id"], None)
        job.pop("confirm", None)
        job["status"] = "running"
        job["question"] = ""
        save(job)
        broadcast({"type": "job_status", "id": job["id"], "status": "running"})
    return answer


def answer_confirm(job_id: str, card_id: str, answer: str) -> bool:
    """The user's Confirm or Cancel for the card with this id. A stale or
    wrong id, or any other answer, is refused (False)."""
    got = _confirms.get(job_id)
    if not got or answer not in ("confirm", "cancel"):
        return False
    want, fut = got
    if fut.done() or not hmac.compare_digest(str(card_id).encode(), want.encode()):
        return False
    loop = fut.get_loop()
    try:
        here = asyncio.get_running_loop()
    except RuntimeError:
        here = None
    if here is loop:
        fut.set_result(answer)
    else:  # called from another thread: hand it to the job's own loop
        loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(answer))
    return True


def _remember(job: dict, name: str, args: dict, result: str) -> None:
    """What the job read becomes an entry (source web or file) the gate can trace."""
    from urllib.parse import urlsplit

    if name == "fetch_url":
        e = ("web", "page", urlsplit(str(args.get("url") or "")).hostname or "")
    elif name == "web_search":
        e = ("web", "search", "")
    elif name == "read_file":
        e = ("file", "file", str(args.get("path") or ""))
    elif name == "app_run_action" and tools.tier_of(name, args, Path(job["folder"])) == "read_only":
        e = ("web", "app", str(args.get("action") or ""))
    else:
        return
    ents = job.setdefault("entries", [])
    ents.append({"source": e[0], "via": e[1], "ref": e[2][:200], "text": _redact(str(result or ""))[:ENTRY_TEXT_MAX],
                 "t": time.time()})
    del ents[:-ENTRY_MAX]


async def _apps_line() -> str:
    """Which apps the user has connected, for the job's instructions."""
    from ..connected_apps import service as apps

    if apps.mode() == "none":
        return "(Connected apps aren't set up on this PC, so those tools won't work.)"
    try:
        rows = await apps.statuses()
    except Exception:
        names = apps.connected_names()
    else:
        names = apps.connected_names() or [r.get("name") for r in rows if r.get("connected")]
    if not names:
        return "Right now no apps are connected; if the task needs one, ask the user to connect it in Settings → Connect Apps."
    return "Connected right now: " + ", ".join(names) + "."


async def _app_find(task: str) -> str:
    from ..connected_apps import service as apps
    from ..connected_apps.composio_api import ComposioError

    if apps.mode() == "none":
        return "Connected apps aren't set up in this copy of Oculiz, so you can't use the user's apps. Tell the user."
    try:
        found = await apps.find_actions(task)
    except ComposioError as e:
        return f"error: {e}"
    lines = []
    for c in found.get("connections") or []:
        state = "connected" if c.get("connected") else "NOT connected — ask the user to connect it in Oculiz Settings → Connect Apps"
        lines.append(f"App {c.get('toolkit')}: {state}")
    for t in found.get("tools") or []:
        params = json.dumps(t.get("parameters") or {}, ensure_ascii=False)
        lines.append(f"\nACTION {t['slug']} ({t.get('toolkit')}): {t.get('description')}\nparameters: {params[:1500]}")
    if found.get("guidance"):
        lines.append("\nGuidance: " + str(found["guidance"])[:600])
    return "\n".join(lines) or "No matching actions found."


async def _app_run(job: dict, action: str, arguments: dict) -> str:
    """The gate has already asked for an action that sends, creates, changes or deletes."""
    from ..connected_apps import service as apps
    from ..connected_apps.composio_api import ComposioError

    if not action:
        return "missing action"
    try:
        result = await apps.run_action(action, arguments)
    except ComposioError as e:
        return f"error: {e}"
    if not result.get("ok"):
        return f"The action failed: {result.get('error') or result.get('result_type')}"
    data = json.dumps(result.get("data"), ensure_ascii=False, default=str)
    return tools._truncate(data) if hasattr(tools, "_truncate") else data[:12000]


async def _ask(job: dict, question: str) -> str:
    job["status"] = "needs_you"
    job["question"] = question
    save(job)
    log_event(job, "question", question)
    broadcast({"type": "job_needs_you", "id": job["id"], "title": job["title"], "message": question[:140]})
    q = _replies.setdefault(job["id"], asyncio.Queue())
    answer = await q.get()
    job["status"] = "running"
    job["question"] = ""
    save(job)
    log_event(job, "user", answer)
    broadcast({"type": "job_status", "id": job["id"], "status": "running"})
    return answer


async def _finish(job: dict, summary: str, files: list[str]) -> None:
    job["status"] = "done"
    job["result"] = summary.strip()
    job["files"] = files
    for step in job.get("plan") or []:
        step["status"] = "done"
    save(job)
    try:
        report = Path(job["folder"]) / "report.md"
        with open(report, "a", encoding="utf-8") as fh:
            fh.write(f"## {time.strftime('%Y-%m-%d %H:%M')} — {job['title']}\n\n**Asked:** {job['task']}\n\n{summary.strip()}\n\n")
    except OSError:
        pass
    log_event(job, "done", summary.strip()[:600])
    broadcast({"type": "job_done", "id": job["id"], "title": job["title"]})


def _compact(job: dict) -> None:
    """Keep the conversation from growing without bound: old tool outputs
    are shortened once the history gets long."""
    msgs = job["messages"]
    total = sum(len(str(m.get("content") or "")) for m in msgs)
    if total < 160_000:
        return
    for m in msgs[:-12]:
        if m.get("role") == "tool" and len(str(m.get("content") or "")) > 600:
            m["content"] = str(m["content"])[:500] + "\n…[older output shortened]"


# ---------------------------------------------------------------------------- dev testing
class _FakeClient:
    """Dev testing only (OCULIZ_FAKE_BRAIN=1): a scripted agent that plans,
    writes a file, checks it with a command and finishes — exercises the
    loop, tools, events and UI without an API key."""

    def __init__(self) -> None:
        self.chat = self
        self.completions = self

    async def create(self, model, messages, tools=None, tool_choice=None, **_):
        from types import SimpleNamespace as NS

        step = sum(1 for m in messages if m.get("role") == "assistant")
        script = [
            ("update_plan", {"steps": [{"text": "Write the note", "status": "in_progress"},
                                       {"text": "Check it", "status": "pending"}]}),
            ("write_file", {"path": "output/hello.md",
                            "content": "# Hello from Oculiz\n\nThis file was made by a background job.\n"}),
            ("run_command", {"command": "Get-ChildItem output | Select-Object Name, Length"}),
            ("update_plan", {"steps": [{"text": "Write the note", "status": "done"},
                                       {"text": "Check it", "status": "done"}]}),
            ("finish", {"summary": "Made hello.md in the output folder and checked it's there.", "files": ["output/hello.md"]}),
        ]
        await asyncio.sleep(0.6)
        name, args = script[min(step, len(script) - 1)]
        call = NS(id=f"call_{step}", type="function",
                  function=NS(name=name, arguments=json.dumps(args)),
                  model_dump=lambda n=name, a=args, i=f"call_{step}": {
                      "id": i, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}})
        msg = NS(content="", tool_calls=[call])
        return NS(choices=[NS(message=msg, finish_reason="tool_calls")])
