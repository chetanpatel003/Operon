"""HTTP API for background jobs."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import jobs

router = APIRouter(prefix="/api/agents")


class StartBody(BaseModel):
    task: str
    title: str = ""


class ReplyBody(BaseModel):
    text: str


class ConfirmBody(BaseModel):
    id: str      # the Confirm card's id (job.confirm.id)
    answer: str  # confirm or cancel


class OpenBody(BaseModel):
    path: str = ""  # a file inside the job's folder; "" opens the output folder


@router.get("/jobs")
def list_jobs() -> list[dict]:
    return jobs.list_jobs()


@router.post("/jobs")
async def start_job(body: StartBody) -> dict:
    if not body.task.strip():
        raise HTTPException(400, "Say what the job should do.")
    try:
        return await jobs.start(body.task.strip(), body.title.strip(), source="app")
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = jobs.load(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    return {**jobs.public(job), "events": jobs.events(job_id)}


@router.post("/jobs/{job_id}/reply")
async def reply(job_id: str, body: ReplyBody) -> dict:
    if not body.text.strip():
        raise HTTPException(400, "Empty reply")
    try:
        return await jobs.reply(job_id, body.text)
    except KeyError as e:
        raise HTTPException(404, "No such job") from e
    except jobs.ConfirmPending as e:  # F40: typed text never answers a Confirm card
        raise HTTPException(409, "This job is waiting for Confirm or Cancel.") from e


@router.post("/jobs/{job_id}/confirm")
async def confirm(job_id: str, body: ConfirmBody) -> dict:
    """The user's Confirm or Cancel on a job's Confirm card (F40). Needs the
    card's id; a stale or wrong id is refused ({"ok": false})."""
    return {"ok": jobs.answer_confirm(job_id, body.id, body.answer)}


@router.post("/jobs/{job_id}/stop")
def stop(job_id: str) -> dict:
    job = jobs.stop(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    return job


@router.post("/jobs/{job_id}/open")
def open_path(job_id: str, body: OpenBody) -> dict:
    job = jobs.load(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    folder = Path(job["folder"]).resolve()
    target = (Path(body.path) if body.path else folder / "output").resolve()
    try:
        target.relative_to(folder)
    except ValueError as e:
        raise HTTPException(400, "Only files inside the job's folder can be opened from here.") from e
    if not target.exists():
        raise HTTPException(404, "That file isn't there any more.")
    if sys.platform == "win32":
        os.startfile(str(target))  # noqa: S606 — the user's own file, opened on their request
    else:
        import subprocess

        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(target)])
    return {"ok": True}


@router.post("/focus/{job_id}")
def focus(job_id: str) -> dict:
    """The overlay's toast was clicked: tell the main window to show this job."""
    jobs.broadcast({"type": "focus", "id": job_id})
    return {"ok": True}


@router.get("/stream")
async def stream():
    q = jobs.subscribe()

    async def gen():
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20)
                    yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            jobs.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
