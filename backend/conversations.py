"""Conversation history — persisted locally as one JSON file per
conversation under data/conversations/. This is separate from the routing
log (logs.py), which records routing *decisions* for debugging/evaluation;
this stores the actual chat transcripts so the sidebar can show and reload
past conversations, same as any chat app's history panel.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .paths import data_dir

def conversations_dir() -> Path:
    """Resolved when called (F6), so a data dir set after import is honoured."""
    return data_dir() / "conversations"


def _path(conversation_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", conversation_id)
    folder = conversations_dir()
    folder.mkdir(parents=True, exist_ok=True)  # was made at import before F6
    return folder / f"{safe_id}.json"


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_title(first_message: str) -> str:
    title = " ".join(first_message.split())
    return title[:48] + ("…" if len(title) > 48 else "")


def create(first_message: str = "") -> dict:
    conversation_id = new_id()
    doc = {
        "id": conversation_id,
        "title": make_title(first_message) if first_message else "New chat",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "messages": [],
    }
    _path(conversation_id).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def save(conversation_id: str, messages: list[dict], title: str | None = None) -> dict:
    path = _path(conversation_id)
    doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "id": conversation_id, "created_at": now_iso(), "title": "New chat",
    }
    doc["messages"] = messages
    doc["updated_at"] = now_iso()
    if title:
        doc["title"] = title
    elif doc.get("title") in (None, "New chat") and messages:
        first_user = next((m["text"] for m in messages if m.get("role") == "user"), None)
        if first_user:
            doc["title"] = make_title(first_user)
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def get(conversation_id: str) -> dict | None:
    path = _path(conversation_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def delete(conversation_id: str) -> None:
    path = _path(conversation_id)
    if path.exists():
        path.unlink()


def list_all(limit: int = 100) -> list[dict]:
    items = []
    for path in conversations_dir().glob("*.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not doc.get("messages"):
            continue  # started but nothing was ever said: not a chat yet
        items.append({
            "id": doc.get("id", path.stem),
            "title": doc.get("title", "Untitled"),
            "updated_at": doc.get("updated_at", ""),
            "message_count": len(doc.get("messages", [])),
        })
    items.sort(key=lambda d: d["updated_at"], reverse=True)
    return items[:limit]


def search(query: str, limit: int = 40) -> list[dict]:
    """Chats whose title or messages contain every word of the query, newest
    first, each with a short snippet around the first match."""
    words = [w for w in query.lower().split() if w]
    if not words:
        return list_all(limit)
    hits = []
    for path in conversations_dir().glob("*.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        msgs = doc.get("messages") or []
        if not msgs:
            continue
        title = doc.get("title", "Untitled")
        body = " ".join(str(m.get("text") or "") for m in msgs)
        hay = (title + " " + body).lower()
        if not all(w in hay for w in words):
            continue
        snippet = ""
        low = body.lower()
        at = low.find(words[0])
        if at >= 0:
            start = max(0, at - 40)
            snippet = ("…" if start else "") + " ".join(body[start:at + 80].split()) + "…"
        hits.append({"id": doc.get("id", path.stem), "title": title, "updated_at": doc.get("updated_at", ""),
                     "snippet": snippet})
    hits.sort(key=lambda d: d["updated_at"], reverse=True)
    return hits[:limit]
