"""Automations: work Oculiz does on a schedule, on its own.

"Every weekday at 9:00, summarise yesterday's sales emails", "every Monday,
draft the weekly team update". Each run is a background job (the same agent
that does one-off jobs: web, files, documents, connected apps), so results,
files and questions land in Activity → Background jobs like any other job.

Stored locally in automations.json. If the PC was off or asleep at run time,
a missed run happens once when Oculiz is next open (within 12 hours), never
several times over.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import threading
import time
import uuid
from pathlib import Path

from . import paths

KINDS = ("daily", "weekdays", "weekly", "monthly")
CATCH_UP_S = 12 * 3600
TICK_S = 30
MINUTES_SAVED_PER_RUN = 8  # a conservative guess at doing it by hand
_lock = threading.RLock()
_task: asyncio.Task | None = None


def _path() -> Path:
    return paths.data_dir() / "automations.json"


def _load() -> list[dict]:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _clean_schedule(s: dict) -> dict:
    kind = s.get("kind") if s.get("kind") in KINDS else "daily"
    try:
        h, m = [int(x) for x in str(s.get("time", "09:00")).split(":")[:2]]
    except ValueError:
        h, m = 9, 0
    h, m = max(0, min(23, h)), max(0, min(59, m))
    out = {"kind": kind, "time": f"{h:02d}:{m:02d}"}
    if kind == "weekly":
        out["day"] = max(0, min(6, int(s.get("day", 0) or 0)))  # 0 = Monday
    if kind == "monthly":
        out["date"] = max(1, min(28, int(s.get("date", 1) or 1)))
    return out


def next_run(schedule: dict, after: float | None = None) -> float:
    """The next time (epoch seconds, local clock) this schedule fires, strictly after `after`."""
    now = dt.datetime.fromtimestamp(after if after is not None else time.time())
    h, m = [int(x) for x in schedule["time"].split(":")]
    cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if cand <= now:
        cand += dt.timedelta(days=1)
    kind = schedule["kind"]
    for _ in range(400):
        ok = (kind == "daily" or (kind == "weekdays" and cand.weekday() < 5)
              or (kind == "weekly" and cand.weekday() == schedule.get("day", 0))
              or (kind == "monthly" and cand.day == schedule.get("date", 1)))
        if ok:
            return cand.timestamp()
        cand += dt.timedelta(days=1)
    return cand.timestamp()


def describe(schedule: dict) -> str:
    t = dt.datetime.strptime(schedule["time"], "%H:%M").strftime("%H:%M")
    k = schedule["kind"]
    if k == "daily":
        return f"Every day at {t}"
    if k == "weekdays":
        return f"Weekdays at {t}"
    if k == "weekly":
        return f"Every {['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'][schedule.get('day', 0)]} at {t}"
    n = schedule.get("date", 1)
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"Monthly on the {n}{suffix} at {t}"


def public(a: dict) -> dict:
    if a.get("type") == "files":  # phase 9: a Files automation says its own trigger
        from .companion.terminal import files_auto

        return {**a, "when": files_auto.when(a)}
    return {**a, "when": describe(a["schedule"])}


def list_all() -> list[dict]:
    with _lock:
        return [public(a) for a in _load()]


def create(title: str, prompt: str, schedule: dict, expert: str = "") -> dict:
    prompt = (prompt or "").strip()
    if len(prompt) < 8:
        raise ValueError("Say what Oculiz should do (a sentence or two).")
    sched = _clean_schedule(schedule or {})
    a = {"id": uuid.uuid4().hex[:10], "title": (title or "").strip()[:60] or prompt.split("\n")[0][:60],
         "prompt": prompt[:4000], "expert": expert or "", "schedule": sched, "enabled": True,
         "created": time.time(), "next_run": next_run(sched), "last_run": 0, "last_job": "", "last_status": "",
         "runs": 0}
    with _lock:
        items = _load()
        items.insert(0, a)
        _save(items)
    return public(a)


def update(aid: str, **fields) -> dict | None:
    with _lock:
        items = _load()
        for a in items:
            if a["id"] != aid:
                continue
            if a.get("type") == "files":  # its words are code's: only on, off and its title change here
                fields = {k: fields.get(k) for k in ("title", "enabled")}
            if fields.get("title") is not None:
                a["title"] = fields["title"].strip()[:60] or a["title"]
            if fields.get("prompt") is not None and len(fields["prompt"].strip()) >= 8:
                a["prompt"] = fields["prompt"].strip()[:4000]
            if fields.get("expert") is not None:
                a["expert"] = fields["expert"]
            if fields.get("schedule") is not None:
                a["schedule"] = _clean_schedule(fields["schedule"])
                a["next_run"] = next_run(a["schedule"])
            if fields.get("enabled") is not None:
                a["enabled"] = bool(fields["enabled"])
                if a["enabled"]:  # a watcher is due at once; it has no time of day
                    a["next_run"] = time.time() if a.get("trigger") == "arrives" else next_run(a["schedule"])
            _save(items)
            return public(a)
    return None


def delete(aid: str) -> bool:
    with _lock:
        items = _load()
        keep = [a for a in items if a["id"] != aid]
        _save(keep)
        return len(keep) < len(items)


async def run_now(aid: str) -> dict:
    """Start one run as a background job (also used by the scheduler)."""
    from . import hub
    from .agents import jobs as agent_jobs

    with _lock:
        a = next((x for x in _load() if x["id"] == aid), None)
    if a is None:
        raise ValueError("Automation not found.")
    if a.get("type") == "files":  # the same unattended rules as a scheduled run
        from .companion.terminal import files_auto

        report = await asyncio.to_thread(files_auto.run, a)
        return {"ok": True, "job": "", "status": f"moved {report['moved']}, waiting {report['waiting']}"}
    task = a["prompt"]
    expert = hub.expert_prompt(a.get("expert") or "")
    if expert:
        task = f"{expert}\n\n{task}"
    task += ("\n\n(This is a scheduled automation the user set up: \"" + a["title"] + "\", "
             + describe(a["schedule"]).lower() + ". Do it fully on your own and leave the result ready to read.)")
    status, job_id = "started", ""
    try:
        job = await agent_jobs.start(task, a["title"], source="automation")
        job_id = job["id"]
    except Exception as e:  # no AI that can run jobs, etc.
        status = "failed: " + str(e)[:160]
    with _lock:
        items = _load()
        for x in items:
            if x["id"] == aid:
                x["last_run"] = time.time()
                x["last_job"] = job_id
                x["last_status"] = status
                x["runs"] = x.get("runs", 0) + (1 if job_id else 0)
                x["next_run"] = next_run(x["schedule"])
        _save(items)
    if job_id:
        try:
            from . import skills

            skills.add_saved(MINUTES_SAVED_PER_RUN * 60, "automation", a["title"])
        except Exception:
            pass
    return {"ok": bool(job_id), "job": job_id, "status": status}


def due_jobs(now: float) -> list[dict]:
    """The scheduled jobs due now. Files automations aren't jobs: files_auto.tick() runs them, with no model."""
    with _lock:
        return [a for a in _load() if a.get("type") != "files" and a.get("enabled") and a.get("next_run", 0) <= now]


async def _loop() -> None:
    while True:
        try:
            from .companion.terminal import files_auto

            await asyncio.to_thread(files_auto.tick)
        except Exception:
            pass
        try:
            now = time.time()
            for a in due_jobs(now):
                if now - a["next_run"] > CATCH_UP_S:
                    # Missed by a long way (the PC was off): skip to the next time instead of running stale.
                    update(a["id"], schedule=a["schedule"])
                    continue
                await run_now(a["id"])
        except Exception:
            pass
        await asyncio.sleep(TICK_S)


def start_scheduler() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_loop())
