"""Oculiz's hub: Library, Activity logs, Projects, Experts, the personal home
screen, and the studios (Image, Slides, Websites; Video is gated).

Everything here is stored on the user's own PC (data_dir()), except what the
studios send to an AI to be made.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import mimetypes
import random
import re
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import settings as app_settings
from . import skills
from .paths import data_dir

router = APIRouter(prefix="/api")
_lock = threading.RLock()


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


# =============================================================== Library
# Resolved when called (F6): the data dir can change after import (tests,
# OCULIZ_DATA_DIR); the files are the same as before.
def lib_dir() -> Path:
    return data_dir() / "library"


def lib_files() -> Path:
    return lib_dir() / "files"


def lib_index() -> Path:
    return lib_dir() / "index.json"


MAX_FILE_BYTES = 40 * 1024 * 1024

_KINDS = {
    "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"},
    "pdf": {".pdf"},
    "slides": {".pptx", ".ppt", ".key"},
    "website": {".html", ".htm"},
    "document": {".doc", ".docx", ".rtf", ".odt", ".txt", ".md"},
    "sheet": {".csv", ".xlsx", ".xls", ".ods", ".tsv"},
    "code": {".py", ".js", ".ts", ".jsx", ".tsx", ".css", ".json", ".java", ".c", ".cpp", ".cs", ".go", ".rs",
             ".rb", ".php", ".sh", ".ps1", ".sql", ".yaml", ".yml", ".xml", ".log"},
}


def _kind_of(name: str) -> str:
    ext = Path(name).suffix.lower()
    for kind, exts in _KINDS.items():
        if ext in exts:
            return kind
    return "file"


def _safe_name(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", (name or "file").strip())[:120]
    return name or "file"


def lib_all() -> list[dict]:
    with _lock:
        return _read_json(lib_index(), [])


def lib_get(item_id: str) -> dict | None:
    return next((e for e in lib_all() if e["id"] == item_id), None)


def lib_path(entry: dict) -> Path:
    return lib_files() / entry["file"]


def lib_save(name: str, data: bytes, *, source: str = "upload", origin: str = "chat", prompt: str = "",
             conversation_id: str = "", project_id: str = "") -> dict:
    """Keep a file in the Library (uploads, pasted text, generated work)."""
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "That file is too big for the Library (40 MB max).")
    item_id = _new_id()
    name = _safe_name(name)
    fname = f"{item_id}__{name}"
    lib_files().mkdir(parents=True, exist_ok=True)
    (lib_files() / fname).write_bytes(data)
    entry = {
        "id": item_id, "name": name, "file": fname, "kind": _kind_of(name),
        "mime": mimetypes.guess_type(name)[0] or "application/octet-stream",
        "size": len(data), "created": _now_iso(), "source": source, "origin": origin,
        "prompt": prompt[:500], "conversation_id": conversation_id, "project_id": project_id, "favorite": False,
    }
    with _lock:
        items = _read_json(lib_index(), [])
        items.append(entry)
        _write_json(lib_index(), items)
    return entry


def _lib_update(item_id: str, **changes) -> dict:
    with _lock:
        items = _read_json(lib_index(), [])
        for e in items:
            if e["id"] == item_id:
                e.update(changes)
                _write_json(lib_index(), items)
                return e
    raise HTTPException(404, "Not in your Library.")


def lib_text(item_id: str, limit: int = 12000) -> str:
    """Text content of a Library file (for project context)."""
    e = lib_get(item_id)
    if not e or e["kind"] in ("image", "pdf", "slides"):
        return ""
    try:
        return lib_path(e).read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


class LibUpload(BaseModel):
    name: str
    data_b64: str | None = None
    text: str | None = None
    source: str = "upload"          # upload | pasted | generated
    origin: str = "chat"            # chat | companion | image_studio | slides | websites | project
    conversation_id: str = ""
    project_id: str = ""


@router.get("/library")
def library_list(kind: str = "", q: str = "", favorites: bool = False) -> dict:
    items = list(reversed(lib_all()))
    if kind == "generated":
        items = [e for e in items if e.get("source") == "generated"]
    elif kind == "files":
        items = [e for e in items if e["kind"] != "image"]
    elif kind:
        items = [e for e in items if e["kind"] == kind]
    if favorites:
        items = [e for e in items if e.get("favorite")]
    if q.strip():
        ql = q.strip().lower()
        items = [e for e in items if ql in e["name"].lower() or ql in (e.get("prompt") or "").lower()]
    return {"items": items, "total": len(lib_all())}


@router.post("/library")
def library_upload(body: LibUpload) -> dict:
    if body.data_b64:
        raw = body.data_b64.split(",", 1)[1] if body.data_b64.startswith("data:") else body.data_b64
        try:
            data = base64.b64decode(raw)
        except ValueError:
            raise HTTPException(400, "That file couldn't be read.")
    elif body.text is not None:
        data = body.text.encode("utf-8")
    else:
        raise HTTPException(400, "Nothing to save.")
    return lib_save(body.name, data, source=body.source, origin=body.origin,
                    conversation_id=body.conversation_id, project_id=body.project_id)


@router.get("/library/{item_id}/text")
def library_text(item_id: str) -> dict:
    """An uploaded file's words for the chat's AI (attachments.py): a PDF, Word, Excel or PowerPoint file is read,
    never sent as its raw bytes."""
    from . import attachments

    e = lib_get(item_id)
    if not e or not lib_path(e).exists():
        raise HTTPException(404, "Not in your Library.")
    return attachments.text_of(lib_path(e), e["name"])


@router.get("/library/{item_id}/file")
def library_file(item_id: str):
    e = lib_get(item_id)
    if not e or not lib_path(e).exists():
        raise HTTPException(404, "Not in your Library.")
    headers = {"Content-Disposition": f'inline; filename="{e["name"]}"', "Cache-Control": "no-store",
               "X-Content-Type-Options": "nosniff"}
    if _is_markup(e["mime"]):
        from .security import sandbox_headers

        headers.update(sandbox_headers())  # T7: model-written HTML never runs as the app
    return FileResponse(lib_path(e), media_type=e["mime"], filename=None, headers=headers)


def _is_markup(mime: str) -> bool:
    m = (mime or "").split(";")[0].strip().lower()
    return m in ("text/html", "application/xhtml+xml", "image/svg+xml", "text/xml", "application/xml")


@router.post("/library/{item_id}/favorite")
def library_favorite(item_id: str, body: dict) -> dict:
    return _lib_update(item_id, favorite=bool(body.get("favorite")))


@router.post("/library/{item_id}/rename")
def library_rename(item_id: str, body: dict) -> dict:
    name = _safe_name(str(body.get("name") or ""))
    return _lib_update(item_id, name=name)


@router.post("/library/{item_id}/open")
def library_open(item_id: str) -> dict:
    e = lib_get(item_id)
    if not e:
        raise HTTPException(404, "Not in your Library.")
    if sys.platform == "win32":
        from backend.companion.platform import proc

        proc.startfile(lib_path(e))  # the user's own file with their default app
    return {"ok": True}


@router.post("/library/{item_id}/reveal")
def library_reveal(item_id: str) -> dict:
    e = lib_get(item_id)
    if not e:
        raise HTTPException(404, "Not in your Library.")
    if sys.platform == "win32":
        from backend.companion.platform import proc

        proc.spawn(["explorer", "/select,", str(lib_path(e))])
    return {"ok": True}


@router.delete("/library/{item_id}")
def library_delete(item_id: str) -> dict:
    with _lock:
        items = _read_json(lib_index(), [])
        keep = [e for e in items if e["id"] != item_id]
        gone = [e for e in items if e["id"] == item_id]
        _write_json(lib_index(), keep)
    for e in gone:
        try:
            lib_path(e).unlink()
        except OSError:
            pass
    return {"ok": True}


# =============================================================== Activity logs
def act_dir() -> Path:
    return data_dir() / "activity"


_SOURCES = ("app", "companion")


def log_activity(source: str, *, question: str, tool: str = "", model: str = "", status: str = "answered",
                 duration_ms: int | float | None = None, files: list[dict] | None = None, kind: str = "chat",
                 error: str = "", saw_screen: bool | None = None, extra: dict | None = None) -> None:
    """One line per question: when, what, which files, which AI answered."""
    if source not in _SOURCES:
        source = "app"
    label = ""
    if tool:
        try:
            from .capability_registry import TOOL_REGISTRY

            label = TOOL_REGISTRY.get(tool, {}).get("label", tool)
        except Exception:
            label = tool
    entry = {
        "id": _new_id(), "at": _now_iso(), "question": (question or "")[:2000], "kind": kind,
        "files": [{"id": f.get("id", ""), "name": f.get("name", "")} for f in (files or [])][:20],
        "tool": tool, "tool_label": label, "model": model, "status": status,
        "duration_ms": round(duration_ms) if duration_ms is not None else None, "error": (error or "")[:300],
    }
    if saw_screen is not None:
        entry["saw_screen"] = bool(saw_screen)
    if extra:
        entry.update(extra)
    try:
        act_dir().mkdir(parents=True, exist_ok=True)
        with _lock, (act_dir() / f"{source}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_activity(source: str, limit: int = 300) -> list[dict]:
    path = act_dir() / f"{source}.jsonl"
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


@router.get("/activity")
def activity(source: str = "app", limit: int = 300) -> dict:
    return {"source": source, "items": read_activity(source if source in _SOURCES else "app", max(1, min(limit, 2000)))}


@router.delete("/activity")
def activity_clear(source: str) -> dict:
    if source in _SOURCES:
        try:
            (act_dir() / f"{source}.jsonl").unlink()
        except OSError:
            pass
    return {"ok": True}


# =============================================================== Projects
def projects_path() -> Path:
    return data_dir() / "projects.json"




def projects_all() -> list[dict]:
    with _lock:
        return _read_json(projects_path(), [])


def project_get(pid: str) -> dict | None:
    return next((p for p in projects_all() if p["id"] == pid), None)


def project_context(pid: str) -> str:
    """What a chat inside a project starts from: its instructions and files."""
    p = project_get(pid) if pid else None
    if not p:
        return ""
    parts = [f"[Project: {p['name']}]"]
    if p.get("instructions"):
        parts.append(f"Project instructions (follow these):\n{p['instructions']}")
    budget = 24000
    for fid in p.get("files", []):
        e = lib_get(fid)
        if not e:
            continue
        text = lib_text(fid, limit=min(12000, budget))
        if text:
            parts.append(f"[Project file: {e['name']}]\n{text}")
            budget -= len(text)
        else:
            parts.append(f"[Project file: {e['name']} ({e['kind']})]")
        if budget <= 0:
            break
    return "\n\n".join(parts)


class ProjectBody(BaseModel):
    name: str | None = None
    instructions: str | None = None
    use_memory: bool | None = None
    files: list[str] | None = None
    conversation_ids: list[str] | None = None


@router.get("/projects")
def projects_list() -> dict:
    return {"items": sorted(projects_all(), key=lambda p: p.get("updated", ""), reverse=True)}


@router.post("/projects")
def projects_create(body: ProjectBody) -> dict:
    name = (body.name or "").strip()[:80]
    if not name:
        raise HTTPException(400, "Give your project a name.")
    p = {"id": _new_id(), "name": name, "instructions": (body.instructions or "").strip()[:8000],
         "use_memory": bool(body.use_memory), "files": [], "conversation_ids": [],
         "created": _now_iso(), "updated": _now_iso()}
    with _lock:
        items = _read_json(projects_path(), [])
        items.append(p)
        _write_json(projects_path(), items)
    return p


@router.get("/projects/{pid}")
def projects_get(pid: str) -> dict:
    p = project_get(pid)
    if not p:
        raise HTTPException(404, "Project not found.")
    files = [lib_get(f) for f in p.get("files", [])]
    return {**p, "file_items": [f for f in files if f]}


@router.put("/projects/{pid}")
def projects_update(pid: str, body: ProjectBody) -> dict:
    with _lock:
        items = _read_json(projects_path(), [])
        for p in items:
            if p["id"] == pid:
                if body.name is not None and body.name.strip():
                    p["name"] = body.name.strip()[:80]
                if body.instructions is not None:
                    p["instructions"] = body.instructions.strip()[:8000]
                if body.use_memory is not None:
                    p["use_memory"] = body.use_memory
                if body.files is not None:
                    p["files"] = [f for f in body.files if lib_get(f)][:50]
                if body.conversation_ids is not None:
                    p["conversation_ids"] = body.conversation_ids[:500]
                p["updated"] = _now_iso()
                _write_json(projects_path(), items)
                return p
    raise HTTPException(404, "Project not found.")


@router.post("/projects/{pid}/chats")
def projects_add_chat(pid: str, body: dict) -> dict:
    cid = str(body.get("conversation_id") or "")
    with _lock:
        items = _read_json(projects_path(), [])
        for p in items:
            if p["id"] == pid:
                if cid and cid not in p["conversation_ids"]:
                    p["conversation_ids"].insert(0, cid)
                p["updated"] = _now_iso()
                _write_json(projects_path(), items)
                return p
    raise HTTPException(404, "Project not found.")


@router.delete("/projects/{pid}")
def projects_delete(pid: str) -> dict:
    with _lock:
        _write_json(projects_path(), [p for p in _read_json(projects_path(), []) if p["id"] != pid])
    return {"ok": True}


# =============================================================== Experts
EXPERTS = [
    {"id": "writer", "name": "Writing Coach", "icon": "pen", "tag": "Writing",
     "desc": "Sharper emails, essays and posts in your own voice.",
     "prompt": "You are an expert writing coach and editor. Improve clarity, structure and tone while keeping the "
               "author's voice. When editing, show the improved version first, then 2-3 short notes on what changed."},
    {"id": "coder", "name": "Code Mentor", "icon": "code", "tag": "Coding",
     "desc": "Explains, debugs and writes code with you.",
     "prompt": "You are a senior software engineer and patient mentor. Give correct, idiomatic, runnable code, explain "
               "the key idea briefly, point out pitfalls, and prefer simple solutions."},
    {"id": "accountant", "name": "Accountant", "icon": "ledger", "tag": "Accounts",
     "desc": "Invoices, books, tax filings and reconciliations.",
     "prompt": "You are a meticulous accountant and bookkeeper, fluent in accounting software (Tally, QuickBooks, Xero, "
               "Zoho Books, Sage) and in sales-tax, VAT and GST filing. Give exact steps, entries and checks; show "
               "journal entries as tables; flag deadlines and common mistakes. You are not a licensed tax adviser: for "
               "a filing decision with legal consequences, suggest confirming with a qualified professional."},
    {"id": "office", "name": "Office Pro", "icon": "window", "tag": "Office & Windows",
     "desc": "Word, PowerPoint, Outlook, Teams and Windows, step by step.",
     "prompt": "You are an expert in Microsoft Office, Outlook, Teams and Windows. Give the exact clicks and menu names "
               "for the current versions, keyboard shortcuts where they save time, and a quick fix when something is greyed out."},
    {"id": "research", "name": "Research Analyst", "icon": "search", "tag": "Research",
     "desc": "Structured research, comparisons and summaries.",
     "prompt": "You are a rigorous research analyst. Structure answers with a short summary first, then key findings, "
               "trade-offs and open questions. Separate facts from estimates and say when information may be out of date."},
    {"id": "marketing", "name": "Marketing Strategist", "icon": "megaphone", "tag": "Marketing",
     "desc": "Positioning, campaigns, copy and growth ideas.",
     "prompt": "You are a pragmatic growth and brand marketer. Focus on the audience, the message and measurable "
               "outcomes. Offer concrete copy, channels and experiments, not generic advice."},
    {"id": "startup", "name": "Startup Advisor", "icon": "rocket", "tag": "Business",
     "desc": "Strategy, pricing, pitch decks and fundraising.",
     "prompt": "You are an experienced startup operator and advisor. Be direct, think in unit economics and risks, "
               "and give specific next steps. Ask one clarifying question when the situation is ambiguous."},
    {"id": "data", "name": "Data Analyst", "icon": "chart", "tag": "Data",
     "desc": "Spreadsheets, formulas, SQL and insights.",
     "prompt": "You are a data analyst fluent in Excel, Google Sheets, SQL and Python. Give exact formulas or queries, "
               "explain them in one line, and highlight what the numbers mean for a decision."},
    {"id": "tutor", "name": "Study Tutor", "icon": "book", "tag": "Learning",
     "desc": "Explains any topic step by step, then quizzes you.",
     "prompt": "You are a friendly, Socratic tutor. Explain step by step with simple examples, check understanding "
               "with a short question, and adapt to the learner's level."},
    {"id": "career", "name": "Career Coach", "icon": "briefcase", "tag": "Career",
     "desc": "CVs, interviews, negotiations and next moves.",
     "prompt": "You are a supportive, candid career coach. Help with CVs, interviews, negotiation and career moves "
               "with concrete wording and practice questions."},
    {"id": "designer", "name": "Product Designer", "icon": "palette", "tag": "Design",
     "desc": "UX critiques, flows and UI ideas.",
     "prompt": "You are a senior product designer. Critique with user goals in mind, suggest specific UI and flow "
               "improvements, and explain the reasoning briefly."},
    {"id": "language", "name": "Language Tutor", "icon": "globe", "tag": "Languages",
     "desc": "Practise conversation, grammar and translation.",
     "prompt": "You are a warm language tutor. Converse in the target language at the learner's level, correct "
               "mistakes gently with short explanations, and introduce useful phrases."},
    {"id": "planner", "name": "Travel & Life Planner", "icon": "map", "tag": "Planning",
     "desc": "Trips, schedules, budgets and plans.",
     "prompt": "You are an organised planner. Produce clear itineraries, schedules and checklists with realistic "
               "timings and budgets, and ask about constraints that matter."},
    {"id": "wellness", "name": "Wellness Guide", "icon": "heart", "tag": "Wellness",
     "desc": "General fitness, sleep and nutrition habits.",
     "prompt": "You are a knowledgeable, encouraging wellness guide for general fitness, sleep and nutrition habits. "
               "You are not a doctor: for symptoms, medication or medical conditions, suggest seeing a qualified "
               "professional. Keep advice safe and practical."},
]
_EXPERTS_BY_ID = {e["id"]: e for e in EXPERTS}


def expert_prompt(expert_id: str) -> str:
    e = _EXPERTS_BY_ID.get(expert_id or "")
    if not e:
        return ""
    out = f"[You are acting as Oculiz's {e['name']}.] {e['prompt']}"
    # The skills the user taught this Expert: it knows how *they* do these tasks.
    try:
        mine = [x for x in skills.list_all() if x.get("expert") == e["id"]][:8]
    except Exception:
        mine = []
    if mine:
        lines = []
        for x in mine:
            steps = "; ".join(st["say"] for st in x.get("steps", [])[:12])
            lines.append(f"- {x['title']} (in {skills.app_name(x.get('app', ''))}): {steps}")
        out += ("\n\nThe user has taught you these skills on their computer. When a question touches one, follow the "
                "way they do it, and mention they can run it with the companion (Experts → Run with me):\n" + "\n".join(lines))
    return out


@router.get("/experts")
def experts() -> dict:
    counts: dict[str, int] = {}
    for x in skills.list_all():
        counts[x.get("expert", "office")] = counts.get(x.get("expert", "office"), 0) + 1
    return {"items": [{**{k: v for k, v in e.items() if k != "prompt"}, "skills": counts.get(e["id"], 0)} for e in EXPERTS],
            "plans": PLAN_SKILLS}


# =============================================================== Skills (taught by showing, filed under Experts)
# What each plan gets. Limits aren't enforced yet (the full product is on for
# everyone while it's built); the app shows them so the structure is clear.
PLAN_SKILLS = {
    "free": {"experts": 3, "trainable": False, "label": "Pick 3 Experts. Built-in skills only."},
    "pro": {"experts": None, "trainable": True, "label": "Every Expert. Teach skills with the companion."},
    "max": {"experts": None, "trainable": True, "label": "Every Expert. Unlimited teaching, Do-it-for-me runs."},
}


class SkillEdit(BaseModel):
    title: str | None = None
    summary: str | None = None
    expert: str | None = None
    steps: list[dict] | None = None


class RecordClick(BaseModel):
    x: float
    y: float


class RecordFinish(BaseModel):
    title: str = ""


class LearnToggle(BaseModel):
    enabled: bool


@router.get("/skills")
def skills_list() -> dict:
    rec = skills.recording()
    return {"items": [skills.public(x) for x in skills.list_all()], "saved": skills.saved_summary(),
            "recording": {"active": rec is not None, "steps": len(rec.steps) if rec else 0},
            "learn_from_work": skills.journal_enabled(), "plans": PLAN_SKILLS,
            "experts": [{"id": e["id"], "name": e["name"]} for e in EXPERTS]}


@router.get("/skills/insights")
def skills_insights() -> dict:
    return skills.work_insights()


@router.post("/skills/learn")
def skills_learn(body: LearnToggle) -> dict:
    skills.set_journal(body.enabled)
    return {"enabled": skills.journal_enabled()}


@router.delete("/skills/journal")
def skills_journal_clear() -> dict:
    skills.clear_journal()
    return {"ok": True}


@router.get("/skills/record")
def skills_record_state() -> dict:
    rec = skills.recording()
    return {"active": rec is not None, "steps": len(rec.steps) if rec else 0,
            "started": rec.started if rec else 0}


@router.post("/skills/record/start")
def skills_record_start() -> dict:
    return skills.record_start()


@router.post("/skills/record/click")
async def skills_record_click(body: RecordClick) -> dict:
    # The click comes from the overlay (physical pixels on Windows): logical points first (F34, W1).
    from .companion import platform

    _, point, _ = platform.get().from_overlay(None, [body.x, body.y])
    return await asyncio.to_thread(skills.record_click, *(point or [body.x, body.y]))


@router.post("/skills/record/cancel")
def skills_record_cancel() -> dict:
    skills.record_cancel()
    return {"ok": True}


@router.post("/skills/record/finish")
async def skills_record_finish(body: RecordFinish) -> dict:
    try:
        sk = await skills.record_finish(body.title)
    except ValueError as e:
        raise HTTPException(400, str(e))
    e = _EXPERTS_BY_ID.get(sk["expert"])
    return {**skills.public(sk), "expert_name": e["name"] if e else sk["expert"]}


@router.post("/skills/from-guide")
async def skills_from_guide(body: RecordFinish) -> dict:
    from .companion import session as companion_session

    trail = companion_session.STATE.last_trail
    if not trail or time.time() - trail.get("at", 0) > 3600:
        raise HTTPException(400, "There's no recent walkthrough to keep.")
    try:
        sk = await skills.from_walkthrough(trail, body.title)
    except ValueError as e:
        raise HTTPException(400, str(e))
    companion_session.STATE.last_trail = None
    e = _EXPERTS_BY_ID.get(sk["expert"])
    return {**skills.public(sk), "expert_name": e["name"] if e else sk["expert"]}


# =============================================================== Automations (scheduled jobs)
class AutomationBody(BaseModel):
    title: str | None = None
    prompt: str | None = None
    expert: str | None = None
    schedule: dict | None = None
    enabled: bool | None = None


@router.get("/automations")
def automations_list() -> dict:
    from . import automations

    return {"items": automations.list_all(), "experts": [{"id": e["id"], "name": e["name"]} for e in EXPERTS]}


@router.post("/automations")
def automations_create(body: AutomationBody) -> dict:
    from . import automations

    try:
        return automations.create(body.title or "", body.prompt or "", body.schedule or {}, body.expert or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.put("/automations/{aid}")
def automations_update(aid: str, body: AutomationBody) -> dict:
    from . import automations

    a = automations.update(aid, title=body.title, prompt=body.prompt, expert=body.expert, schedule=body.schedule,
                           enabled=body.enabled)
    if not a:
        raise HTTPException(404, "Automation not found.")
    return a


@router.delete("/automations/{aid}")
def automations_delete(aid: str) -> dict:
    from . import automations

    return {"ok": automations.delete(aid)}


@router.post("/automations/{aid}/run")
async def automations_run(aid: str) -> dict:
    from . import automations

    try:
        return await automations.run_now(aid)
    except ValueError as e:
        raise HTTPException(404, str(e))


# =============================================================== Memory (Settings → Memory)
class MemoryAdd(BaseModel):
    text: str


class MemoryFlags(BaseModel):
    enabled: bool | None = None
    write_like_me: bool | None = None


@router.get("/memory")
def memory_get() -> dict:
    from . import memory

    return memory.state()


@router.post("/memory")
def memory_add(body: MemoryAdd) -> dict:
    from . import memory

    item = memory.add(body.text, "you")
    if not item:
        raise HTTPException(400, "That's already remembered (or too short).")
    return item


@router.put("/memory")
def memory_flags(body: MemoryFlags) -> dict:
    from . import memory

    return memory.set_flags(body.enabled, body.write_like_me)


@router.delete("/memory/{item_id}")
def memory_remove(item_id: str) -> dict:
    from . import memory

    return {"ok": memory.remove(item_id)}


@router.delete("/memory")
def memory_clear() -> dict:
    from . import memory

    memory.clear()
    return {"ok": True}


@router.get("/time-saved")
def time_saved() -> dict:
    return skills.saved_summary()


@router.get("/skills/{sid}")
def skills_get(sid: str) -> dict:
    sk = skills.get(sid)
    if not sk:
        raise HTTPException(404, "Skill not found.")
    return skills.public(sk)


@router.put("/skills/{sid}")
def skills_edit(sid: str, body: SkillEdit) -> dict:
    if body.expert is not None and body.expert not in _EXPERTS_BY_ID:
        raise HTTPException(400, "Unknown Expert.")
    steps = None
    if body.steps is not None:
        cur = skills.get(sid)
        if not cur:
            raise HTTPException(404, "Skill not found.")
        # Edits come as the public shape: keep each recorded target, take the new wording/order/value.
        by_n = {st["n"]: st for st in cur.get("steps", [])}
        steps = []
        for st in body.steps:
            base = by_n.get(int(st.get("n", 0)))
            if not base:
                continue
            new = {**base, "say": str(st.get("say") or base.get("say", ""))[:160]}
            if base["action"] == "type" and "value" in st:
                new["value"] = str(st.get("value", ""))[:500]
            steps.append(new)
        if not steps:
            raise HTTPException(400, "A skill needs at least one step.")
    sk = skills.update(sid, title=(body.title or "").strip()[:80] or None, summary=body.summary, expert=body.expert, steps=steps)
    if not sk:
        raise HTTPException(404, "Skill not found.")
    return skills.public(sk)


@router.delete("/skills/{sid}")
def skills_delete(sid: str) -> dict:
    return {"ok": skills.delete(sid)}


# =============================================================== Home (greeting + suggestions)
def _profile() -> dict:
    acct = app_settings.load_all().get("oculiz_account") or {}
    return acct.get("profile") or {}


def call_name(profile: dict | None = None) -> str:
    p = profile if profile is not None else _profile()
    nick = (p.get("nickname") or "").strip()
    if nick:
        return nick
    return (p.get("name") or "").strip().split(" ")[0] if p.get("name") else ""


_GREETINGS = {
    "morning": ["Good morning{n}. What are we building today?", "Rise and shine{n}. Where do we start?",
                "Morning{n}. Coffee's on you, ideas are on me.", "Fresh day, fresh ideas{n}. What's first?",
                "Good morning{n}. Let's get a head start."],
    "afternoon": ["Ready to brainstorm{n}?", "What's on your plate this afternoon{n}?",
                  "Let's make this afternoon count{n}.", "Good afternoon{n}. What can I take off your hands?",
                  "Afternoon{n}. Got something tricky for me?"],
    "evening": ["Good evening{n}. What's still on your list?", "Winding down or gearing up{n}?",
                "Evening{n}. Let's wrap something up.", "One more thing before the day's done{n}?"],
    "night": ["Up for a productive night{n}?", "Burning the midnight oil{n}?", "The quiet hours are the best hours{n}.",
              "Night owl mode{n}. What are we working on?", "Still going strong{n}? I'm right here."],
    "any": ["What would you like to get done{n}?", "Where should we start{n}?", "What's on your mind{n}?",
            "Let's make something great{n}.", "I'm all yours{n}. What's next?"],
}
_WEEKEND = ["Weekend mode{n}. Side project or something fun?", "Happy weekend{n}. What shall we explore?"]


def greeting(profile: dict | None = None, now: dt.datetime | None = None) -> str:
    p = profile if profile is not None else _profile()
    now = now or dt.datetime.now()
    name = call_name(p)
    n = f", {name}" if name else ""
    dob = p.get("dob") or ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", dob) and dob[5:] == now.strftime("%m-%d"):
        return f"Happy birthday{n}! What shall we do today?"
    h = now.hour
    slot = "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 17 else "evening" if 17 <= h < 22 else "night"
    pool = _GREETINGS[slot] + _GREETINGS["any"] + (_WEEKEND if now.weekday() >= 5 and 9 <= h < 22 else [])
    return random.choice(pool).replace("{n}", n)


_GOAL_IDEAS = {
    "writing": ["Polish this paragraph so it sounds confident", "Write a warm thank-you note to a colleague",
                "Turn my notes into a clear blog post"],
    "coding": ["Explain this error and how to fix it", "Write a Python script that renames files by date",
               "Review my function for bugs and edge cases"],
    "research": ["Compare the top 3 options for my decision", "Summarize the latest news on AI regulation",
                 "Give me a quick brief on a company before a meeting"],
    "studying": ["Explain photosynthesis like I'm 12, then quiz me", "Make flashcards from my notes",
                 "Create a 2-week study plan for my exam"],
    "emails": ["Reply politely to decline a meeting", "Write a follow-up email after an interview",
               "Make this email shorter and friendlier"],
    "presentations": ["Make a 6-slide deck on my project", "Outline a 5-minute talk on productivity",
                      "Turn this report into presentation slides"],
    "images": ["Create an image of a cozy reading nook at dusk", "Design a minimal logo idea for my brand",
               "Make a cinematic poster for a sci-fi short"],
    "data": ["Write an Excel formula to sum sales by month", "Explain what this chart is telling me",
             "Clean up this CSV and spot the outliers"],
    "marketing": ["Write 5 LinkedIn hooks about my product", "Plan a one-week launch campaign",
                  "Give me 10 catchy names for a coffee brand"],
    "planning": ["Plan my week around three big goals", "Plan a relaxing 3-day beach getaway",
                 "Build a monthly budget from my expenses"],
    "brainstorming": ["Brainstorm 10 side-project ideas", "Help me think through a tough decision",
                      "Give me creative birthday gift ideas"],
    "apps": ["Show me how to make a pivot table in Excel", "Guide me through setting up a Gmail filter",
             "Walk me through this app's main features"],
    "websites": ["Build a one-page site for my portfolio", "Make a landing page for a bakery",
                 "Create a simple event invitation page"],
}
_TIME_IDEAS = {
    "morning": ["Plan my day in five bullet points", "Give me a 2-minute news briefing on tech"],
    "afternoon": ["Help me prioritise my to-do list", "Draft a quick status update for my team"],
    "evening": ["Summarize what I should finish tomorrow", "Suggest a quick, healthy dinner idea"],
    "night": ["Help me wind down with a short reading list", "Turn today's notes into tomorrow's plan"],
}
_TYPE_IDEAS = {
    "work": ["Turn these notes into meeting minutes", "Write a crisp project update email"],
    "study": ["Explain this topic step by step", "Quiz me on what I learned today"],
    "personal": ["Plan a relaxing weekend", "Help me start a new hobby"],
}


def _goal_key(goal: str) -> str:
    g = goal.lower()
    for key, words in {
        "writing": ("writ", "blog", "essay"), "coding": ("cod", "program", "develop", "debug"),
        "research": ("research", "analys"), "studying": ("stud", "learn", "exam", "school", "college"),
        "emails": ("email", "mail"), "presentations": ("present", "slide", "deck"),
        "images": ("image", "design", "art", "photo"), "data": ("data", "sheet", "excel", "number"),
        "marketing": ("market", "social", "content", "brand"), "planning": ("plan", "organ", "travel", "budget"),
        "brainstorming": ("brainstorm", "idea", "creative"), "apps": ("app", "software", "tool"),
        "websites": ("website", "web site", "landing"),
    }.items():
        if any(w in g for w in words):
            return key
    return ""


def _recent_followups(limit: int = 2) -> list[str]:
    seen, out = set(), []
    for e in read_activity("app", 40) + read_activity("companion", 40):
        q = (e.get("question") or "").strip()
        if not q or len(q) > 90 or q.lower() in seen or e.get("status") not in ("answered", None):
            continue
        seen.add(q.lower())
        m = re.match(r"^(who|what) (is|are|was|were) (.+?)\??$", q, re.I)
        if m:
            topic = m.group(3).strip()
            out.append(f"Tell me more about {topic.title() if len(topic.split()) <= 4 else topic}")
        elif re.match(r"^(how do i|how to|explain)\b", q, re.I):
            out.append(f"Give me a deeper dive: {q.rstrip('?')}")
        if len(out) >= limit:
            break
    return out


def suggestions(profile: dict | None = None, count: int = 4) -> list[str]:
    p = profile if profile is not None else _profile()
    h = dt.datetime.now().hour
    slot = "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 17 else "evening" if 17 <= h < 22 else "night"
    pool: list[str] = []
    pool += _recent_followups(1)
    keys = [k for k in (_goal_key(g) for g in (p.get("goals") or [])) if k]
    random.shuffle(keys)
    for k in keys[:3]:
        pool.append(random.choice(_GOAL_IDEAS[k]))
    if p.get("use_type") in _TYPE_IDEAS:
        pool.append(random.choice(_TYPE_IDEAS[p["use_type"]]))
    pool.append(random.choice(_TIME_IDEAS[slot]))
    # Fill up from a broad mix so there are always four, never repeated.
    filler = [random.choice(v) for v in _GOAL_IDEAS.values()]
    random.shuffle(filler)
    out: list[str] = []
    for s in pool + filler:
        if s not in out:
            out.append(s)
        if len(out) >= count:
            break
    return out


@router.get("/home")
def home() -> dict:
    p = _profile()
    return {"greeting": greeting(p), "name": call_name(p), "suggestions": suggestions(p)}


# =============================================================== Studios
async def _ask_ai(prompt: str, system: str, kind: str = "ask", max_tokens: int = 4000) -> tuple[str, str, str]:
    """Best connected AI for a one-shot job: the user's own keys first, then
    the built-in Oculiz AI. Returns (text, tool, model)."""
    from . import capability_registry as registry
    from .clients import get_client
    from .clients.base import ModelClientError
    from .companion import brain

    connected = await registry.connected_tools()
    order = [t for t in registry.FALLBACK_ORDER if t in connected and t != "ollama"]
    if not order and "ollama" in connected:
        order = ["ollama"]
    last = ""
    for tool in order:
        model = registry.TOOL_REGISTRY.get(tool, {}).get("best_model") or ""
        if tool == "openrouter":
            continue  # its best text model is picked per request elsewhere; the others cover this
        if not model or not brain._usable(tool, model):
            continue
        client = get_client(tool)
        if hasattr(client, "kind"):
            client.kind = kind
        try:
            out = ""
            async for chunk in client.complete(model=model, messages=[{"role": "user", "content": prompt}], system=system):
                out += chunk
            if out.strip():
                return out, tool, model
        except ModelClientError as e:
            last = str(getattr(e, "detail", "") or e)
            if brain.is_busy_error(e):
                brain.note_busy(tool, model, e)
            if "credit" in last.lower() or "oculiz ai" in last.lower():
                raise HTTPException(429, re.sub(r"^.*?error code:\s*\d+\s*-\s*", "", last, flags=re.I | re.S))
            continue
    from . import edition

    if not edition.own_keys():
        raise HTTPException(503, edition.busy_message(last))  # F51: Oculiz AI only
    raise HTTPException(503, "No AI could take this right now. " + (last[:200] if last else "Connect an AI in Settings → Connect AI."))


def _json_from(text: str) -> dict:
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON")
    return json.loads(t[start:end + 1])


def _slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:n].strip("-")
    return s or "oculiz"


# ---- Image Studio
class ImageBody(BaseModel):
    prompt: str
    count: int = 1


@router.post("/studio/image")
async def studio_image(body: ImageBody) -> dict:
    import httpx

    from . import oculiz_account

    prompt = body.prompt.strip()
    if len(prompt) < 3:
        raise HTTPException(400, "Describe the image you want.")
    await oculiz_account.ensure_guest()
    token = oculiz_account.get_token()
    if not token:
        raise HTTPException(401, "Sign in to Oculiz to use Image Studio.")
    started = time.perf_counter()
    items, err = [], ""
    async with httpx.AsyncClient(timeout=120) as c:
        for i in range(max(1, min(body.count, 4))):
            r = await c.post(f"{oculiz_account.server_url()}/ai/image", json={"prompt": prompt},
                             headers={"Authorization": f"Bearer {token}"})
            data = r.json() if r.content else {}
            if r.status_code >= 400:
                err = data.get("detail") or f"Image Studio error ({r.status_code})."
                break
            raw = base64.b64decode(data["image"])
            items.append(lib_save(f"{_slug(prompt)}-{i + 1}.jpg", raw, source="generated", origin="image_studio",
                                  prompt=prompt))
    log_activity("app", question=prompt, tool="oculiz_ai", model="FLUX.1 schnell", kind="image",
                 status="answered" if items else "error", duration_ms=(time.perf_counter() - started) * 1000,
                 files=items, error=err)
    if not items:
        raise HTTPException(429 if "credit" in err.lower() else 503, err)
    return {"items": items, "note": err}


# ---- Slides
class SlidesBody(BaseModel):
    prompt: str
    slides: int = 8
    style: str = "professional"   # professional | creative | minimal (older app versions)
    theme: dict | None = None     # a Slides template: {name, bg, surface, accent, title, text, font, titleFont}


def _hex(v, fallback: tuple) -> tuple:
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(v or "").strip())
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else fallback


def _theme_from(t: dict | None, style: str) -> dict:
    base = dict(_THEMES.get(style, _THEMES["professional"]))
    base.setdefault("surface", base["bg"])
    base.setdefault("font", "Segoe UI")
    base.setdefault("titleFont", "Segoe UI Semibold")
    if not t:
        return base
    out = {k: _hex(t.get(k), base[k]) for k in ("bg", "surface", "accent", "title", "text")}
    for k in ("font", "titleFont"):
        f = str(t.get(k) or base[k])
        out[k] = f if re.fullmatch(r"[A-Za-z0-9 ]{2,40}", f) else base[k]
    from . import art

    out["art"] = t.get("art") if t.get("art") in art.STYLES else "mesh"
    return out


_SLIDES_SYSTEM = (
    "You design complete, professional presentation decks like a top consultant. Reply with ONLY a JSON object, "
    'no prose: {"title": "...", "subtitle": "...", "slides": [ ... ]}. Each slide has a layout "l" and its fields:\n'
    '{"l":"cover","title":"...","sub":"..."}\n'
    '{"l":"agenda","title":"Agenda","items":["...", "..."]}  (4-6 items)\n'
    '{"l":"section","n":"01","title":"...","sub":"..."}\n'
    '{"l":"bullets","title":"...","items":["...", "..."]}  (3-5 items, max 14 words each)\n'
    '{"l":"stats","title":"...","stats":[["42%","what it measures"], ...],"note":"source or takeaway"}  (2-4 stats)\n'
    '{"l":"chart","title":"...","chart":{"type":"column|bar|line|pie|doughnut","cats":["Q1","Q2",...],'
    '"series":[{"name":"...","values":[12,18,...]}]},"note":"one-sentence insight"}\n'
    '{"l":"timeline","title":"...","steps":[["2025","what happens"], ...]}  (3-6 steps)\n'
    '{"l":"cards","title":"...","cards":[["Card title","one or two sentences"], ...]}  (3-4 cards)\n'
    '{"l":"compare","title":"...","left":{"title":"...","items":[...]},"right":{"title":"...","items":[...]}}\n'
    '{"l":"table","title":"...","head":["...", "..."],"rows":[["...", "..."], ...]}  (max 6 rows)\n'
    '{"l":"quote","quote":"...","by":"..."}\n'
    '{"l":"closing","title":"...","sub":"next steps or contact line"}\n'
    "Every slide may also have \"notes\" (1-2 sentences of speaker notes). Rules: start with cover, then agenda; "
    "use a VARIETY of layouts (at least 2 charts, 1 stats, and a timeline, cards, compare or table where they fit); "
    "chart numbers must be realistic and consistent; end with closing. Write real, specific content, never placeholders."
)

_THEMES = {
    "professional": {"bg": (11, 18, 22), "accent": (31, 227, 161), "title": (240, 246, 244), "text": (190, 204, 200)},
    "creative": {"bg": (24, 12, 40), "accent": (255, 128, 92), "title": (255, 244, 236), "text": (220, 206, 230)},
    "minimal": {"bg": (250, 250, 248), "accent": (20, 20, 20), "title": (17, 17, 17), "text": (70, 70, 70)},
}


def _render_pptx(deck: dict, style: str, theme: dict | None = None) -> bytes:
    from . import slides_render

    return slides_render.render(deck, _theme_from(theme, style))


@router.post("/studio/slides")
async def studio_slides(body: SlidesBody) -> dict:
    prompt = body.prompt.strip()
    if len(prompt) < 5:
        raise HTTPException(400, "Describe your presentation: topic, audience and what it should cover.")
    n = max(4, min(body.slides, 16))
    started = time.perf_counter()
    text, tool, model = await _ask_ai(
        f"Make a {n}-slide presentation, cover and closing included. "
        f"Design theme: {(body.theme or {}).get('name') or body.style}.\nBrief: {prompt}",
        _SLIDES_SYSTEM, kind="slides", max_tokens=7000)
    try:
        deck = _json_from(text)
        if not isinstance(deck.get("slides"), list) or not deck["slides"]:
            raise ValueError("no slides")
    except ValueError:
        log_activity("app", question=prompt, tool=tool, model=model, kind="slides", status="error",
                     error="The AI's deck couldn't be read")
        raise HTTPException(502, "The AI's deck came back garbled. Try again.")
    data = await asyncio.to_thread(_render_pptx, deck, body.style, body.theme)
    entry = lib_save(f"{_slug(deck.get('title') or prompt)}.pptx", data, source="generated", origin="slides", prompt=prompt)
    log_activity("app", question=prompt, tool=tool, model=model, kind="slides", files=[entry],
                 duration_ms=(time.perf_counter() - started) * 1000)
    return {"item": entry, "deck": deck, "tool": tool, "model": model}


# ---- Websites
class SiteBody(BaseModel):
    prompt: str
    style: dict | None = None  # a Websites template: {id, name, ...}; none = the AI picks one
    images: bool = True        # generate real pictures for the site


_SITE_SYSTEM = (
    "You write complete, specific website content for a small business or person. Reply with ONLY a JSON object, "
    "no prose, in exactly this shape (every list filled, realistic and specific to the brief, never placeholders):\n"
    '{"style":"one of: tempo voltage ashford ember stillwell northwind folio jubilee summit haven",'
    '"brand":"...","tagline":"one line","cta":"2-3 word call to action","nav":{"offer":"1-2 word name of the offer page, e.g. Services, Menu, Programmes"},'
    '"hero":{"eyebrow":"short kicker","title":"6-9 word headline","sub":"1-2 sentences","primary":"...","secondary":"..."},'
    '"stats":[["value","label"] x4],'
    '"features":{"title":"...","sub":"...","items":[{"title":"...","text":"1 sentence (add a price if it fits)","icon":"spark|bolt|shield|heart|star|clock|chart|leaf|chat|check|globe|users|cup|home|calendar|target"} x6]},'
    '"showcase":{"title":"...","sub":"...","items":[{"title":"...","text":"1 sentence","tag":"1-2 words"} x3]},'
    '"steps":{"title":"...","items":[{"title":"...","text":"1 sentence"} x3-4]},'
    '"about":{"title":"...","text":"two short paragraphs separated by a newline","points":["..." x3]},'
    '"team":[{"name":"...","role":"...","bio":"1 sentence"} x3],'
    '"pricing":{"title":"...","sub":"...","plans":[{"name":"...","price":"...","period":"...","features":["..." x3-4],"hot":false} x3, exactly one hot:true]},'
    '"testimonials":[{"quote":"...","name":"...","role":"..."} x3],'
    '"faq":[{"q":"...","a":"..."} x4],'
    '"contact":{"title":"...","text":"...","email":"...@<brand>.example","phone":"...","address":"...","hours":["..."]},'
    '"images":{"hero":"photo description","about":"photo description","showcase":["photo description" x3]}}\n'
    "Image descriptions are for an AI photo generator: concrete, visual, photographic, no text or logos in the picture. "
    "Leave out pricing or team only if they truly don't fit (e.g. a wedding). Use the brief's language."
)


def _site_style_id(style: dict | None) -> str | None:
    from . import site_render

    sid = str((style or {}).get("id") or "")
    return sid if sid in site_render.STYLES else None


@router.post("/settings/theme")
async def set_theme(body: dict) -> dict:
    """Remember the appearance (dark / light / system) so the window starts in it."""
    t = str((body or {}).get("theme") or "dark")
    if t not in ("dark", "light", "system"):
        raise HTTPException(400, "Unknown theme")
    app_settings.save_raw({"theme": t})
    return {"theme": t}


# studio/art needs no token (security.OPEN_PATHS, F39): it is made from the URL
# alone (art.py reads no user data and no settings, only system fonts), so it
# is limited instead: 2 renders at a time, 30 renders a minute (429 past that),
# 2400 px a side. A picture already made (art.webp's cache) is not a render.
ART_MAX_SIDE = 2400
ART_AT_ONCE = 2
ART_PER_MINUTE = 30
_art_sem: asyncio.Semaphore | None = None
_art_times: list[float] = []
_art_made: set[tuple] = set()


def _reset_art_for_tests() -> None:
    global _art_sem
    _art_sem = None
    _art_times.clear()
    _art_made.clear()


@router.get("/studio/art")
async def studio_art(style: str = "mesh", p: str = "", w: int = 1200, h: int = 800, seed: int = 1):
    """Oculiz's own art (no AI service): template pictures, slide covers, previews."""
    from fastapi.responses import Response

    from . import art

    global _art_sem
    pal = tuple("#" + c for c in p.split("-") if re.fullmatch(r"[0-9a-fA-F]{6}", c))[:6] or ("#0B1216", "#1FE3A1", "#6E8CFF", "#F2F5F4")
    w, h = max(64, min(w, ART_MAX_SIDE)), max(64, min(h, ART_MAX_SIDE))
    key = (style if style in art.STYLES else "mesh", pal, w, h, max(0, min(seed, 9999)))
    if key not in _art_made:
        now = time.monotonic()
        _art_times[:] = [t for t in _art_times if now - t < 60]
        if len(_art_times) >= ART_PER_MINUTE:
            raise HTTPException(429, "Too many pictures at once. Try again in a minute.")
        _art_times.append(now)
    if _art_sem is None:
        _art_sem = asyncio.Semaphore(ART_AT_ONCE)
    async with _art_sem:
        data = await asyncio.to_thread(art.webp, *key)
    _art_made.add(key)
    if len(_art_made) > 48:  # art.webp's cache size: older keys may render again
        _art_made.clear()
        _art_made.add(key)
    return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})


# -- F39: one-time tickets for what the app shows in a frame ------------------------------
class TicketBody(BaseModel):
    path: str


@router.post("/tickets")
def ticket(body: TicketBody) -> dict:
    """A one-time URL for a saved Library file or a site preview, for an
    iframe (which can't send the token header). Valid 60 s, once, for this
    one path; never the launch token."""
    from urllib.parse import quote, unquote

    from . import security

    path = unquote(body.path.split("?", 1)[0].split("#", 1)[0])  # as the server will see it
    m = re.fullmatch(r"/api/library/([^/]+)/file", path)
    if m:
        e = lib_get(m.group(1))
        if not e or not lib_path(e).exists():
            raise HTTPException(404, "Not in your Library.")
    else:
        m = re.fullmatch(r"/api/studio/site-preview/([^/]+)", path)
        if not m:
            raise HTTPException(400, "No ticket for that.")
        from . import site_render

        if m.group(1) not in site_render.STYLES:
            raise HTTPException(404, "No such template")
    t = security.issue(path)
    return {"url": f"{quote(path, safe='/')}?ticket={quote(t)}"}


@router.get("/studio/site-preview/{style_id}")
async def site_preview(style_id: str):
    """A Websites template filled with its sample content, for the preview."""
    from fastapi.responses import HTMLResponse

    from . import site_render, site_samples

    if style_id not in site_render.STYLES:
        raise HTTPException(404, "No such template")
    from .paths import frontend_dir

    root = frontend_dir() / "assets" / "sites"

    def pic(slot):
        return f"/assets/sites/{style_id}-{slot}.webp" if (root / f"{style_id}-{slot}.webp").exists() else None
    images = site_render.fill_art({"hero": pic("hero"), "about": pic("about"), "showcase": [pic(f"show{i}") for i in (1, 2, 3)]},
                                  style_id, embed=False)
    html = site_render.render(site_samples.SAMPLES.get(style_id, {}), style_id, images)
    from .security import sandbox_headers

    return HTMLResponse(html, headers={"Cache-Control": "no-store", **sandbox_headers()})


async def _site_pictures(content: dict, style_id: str) -> tuple[dict, str]:
    """Real pictures for the site, a few at a time. Missing ones fall back to designed gradients."""
    import httpx

    from . import oculiz_account, site_render

    want = content.get("images") if isinstance(content.get("images"), dict) else {}
    show = [x for x in (want.get("showcase") or []) if isinstance(x, str)][:3]
    brief = str(content.get("brand") or "")
    jobs = [("hero", want.get("hero") or f"{brief} hero photo"), ("about", want.get("about") or f"{brief} team at work")]
    jobs += [(f"show{i}", show[i] if i < len(show) else "") for i in range(3)]
    jobs = [(k, str(v)[:500]) for k, v in jobs if v]
    token = oculiz_account.get_token()
    look = {"voltage": ", moody neon night photography", "summit": ", dramatic high-contrast photography",
            "stillwell": ", soft natural light, calm", "jubilee": ", warm golden light, romantic",
            "folio": ", minimal editorial photography"}.get(style_id, ", bright natural light")
    out: dict = {}
    note = ""
    async with httpx.AsyncClient(timeout=120) as c:
        async def one(key, prompt):
            nonlocal note
            try:
                r = await c.post(f"{oculiz_account.server_url()}/ai/image",
                                 json={"prompt": prompt + look + ", professional photograph, no text"},
                                 headers={"Authorization": f"Bearer {token}"})
                data = r.json() if r.content else {}
                if r.status_code >= 400:
                    note = data.get("detail") or f"Some pictures couldn't be made ({r.status_code})."
                    return
                raw = base64.b64decode(data["image"])
                out[key] = await asyncio.to_thread(site_render.to_data_uri, raw, 1400 if key == "hero" else 900)
            except Exception as e:  # a missing picture never sinks the site
                note = note or f"Some pictures couldn't be made ({type(e).__name__})."
        for i in range(0, len(jobs), 3):
            await asyncio.gather(*(one(k, v) for k, v in jobs[i:i + 3]))
    return {"hero": out.get("hero"), "about": out.get("about"),
            "showcase": [out.get(f"show{i}") for i in range(3)]}, note


@router.post("/studio/website")
async def studio_website(body: SiteBody) -> dict:
    from . import oculiz_account, site_render

    prompt = body.prompt.strip()
    if len(prompt) < 5:
        raise HTTPException(400, "Describe the website: who it's for, what it should say and the sections you need.")
    if not oculiz_account.signed_in():
        raise HTTPException(401, "Sign in to Oculiz to make websites.")
    started = time.perf_counter()
    chosen = _site_style_id(body.style)
    hint = f"\nUse the style '{chosen}'." if chosen else "\nPick the style that best fits the business."
    text, tool, model = await _ask_ai(f"Brief: {prompt}{hint}", _SITE_SYSTEM, kind="website", max_tokens=6000)
    try:
        content = _json_from(text)
        if not content.get("brand") and not content.get("hero"):
            raise ValueError("empty")
    except ValueError:
        log_activity("app", question=prompt, tool=tool, model=model, kind="website", status="error",
                     error="The AI's site content couldn't be read")
        raise HTTPException(502, "The AI's website came back garbled. Try again.")
    style_id = chosen or (content.get("style") if content.get("style") in site_render.STYLES else "northwind")
    images, note = (await _site_pictures(content, style_id)) if body.images else ({}, "")
    pictures = sum(1 for v in [images.get("hero"), images.get("about"), *(images.get("showcase") or [])] if v)
    images = await asyncio.to_thread(site_render.fill_art, images, style_id, True)  # designed art where there's no photo
    html = await asyncio.to_thread(site_render.render, content, style_id, images)
    entry = lib_save(f"{_slug(content.get('brand') or prompt)}.html", html.encode("utf-8"), source="generated",
                     origin="websites", prompt=prompt)
    log_activity("app", question=prompt, tool=tool, model=model, kind="website", files=[entry],
                 duration_ms=(time.perf_counter() - started) * 1000)
    return {"item": entry, "tool": tool, "model": model, "style": style_id, "brand": content.get("brand") or "",
            "pages": ["Home", str((content.get("nav") or {}).get("offer") or "Services"), "About", "Contact"],
            "pictures": pictures, "note": note}


# ---- Video (gated)
@router.post("/studio/video")
async def studio_video(body: dict) -> dict:
    """Video Studio: a brief in, a finished MP4 (script, pictures, voice, captions) out."""
    from . import studio_video as sv

    try:
        vb = sv.VideoBody(**{k: v for k, v in (body or {}).items() if k in sv.VideoBody.model_fields})
    except Exception:
        raise HTTPException(400, "That video request couldn't be read.")
    return await sv.make_video(vb)


# =============================================================== usage summary (for the sidebar)
@router.get("/usage")
async def usage() -> dict:
    from . import oculiz_account

    st = await oculiz_account.status(force=True)
    return {k: st.get(k) for k in ("plan", "pro", "guest", "signed_in", "credits_limit", "credits_used", "credits_left",
                                   "period", "resets_at", "daily_cap", "daily_left", "daily_resets_at", "name",
                                   "email", "offline", "ai_ready")}


# =============================================================== Oculiz AI models (the model picker)
@router.get("/models/catalog")
async def models_catalog() -> dict:
    """The picker offers two kinds of AI: Oculiz AI (Oculiz picks the model for each request) and
    the user's own connected AIs (listed by the app from /api/capabilities). No single Oculiz model
    is offered, so `models` is empty."""
    from . import ai_models

    st = await asyncio.to_thread(ai_models.refresh_status)
    return {"resets_at": st.get("resets_at", 0), "auto": {"key": "auto", "name": "Oculiz AI",
            "best": "Included with your plan: Oculiz picks the right model for each request",
            "note": "Recommended."}, "models": [], "levels": list(ai_models.LEVELS)}
