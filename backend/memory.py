"""What Oculiz knows about the user: a short, visible, editable list kept on
this computer, plus a profile of how they write.

Facts come from two places: the user ("remember that I bill clients in
GBP"), and plain statements in their own messages ("I'm an accountant at
Northwind", "call me Sam"), picked out by simple patterns (no AI call, no
cost, nothing leaves the PC). Every fact is shown in Settings → Memory, where
it can be removed, and memory can be switched off entirely.

The writing profile is worked out from the messages the user typed
themselves (sentence length, contractions, spelling, sign-offs). Writing
requests ("draft an email…") and the Writing Coach use it, so drafts sound
like them.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from . import paths

MAX_ITEMS = 80
_lock = threading.RLock()

# Memory is not part of the launch: off everywhere. With this False nothing is learned from messages,
# no remembered facts or writing profile go into any prompt, Settings has no Memory page and /api/memory
# answers 404. A memory.json left from an earlier build is kept on disk, unused.
ENABLED = False


def _path() -> Path:
    return paths.data_dir() / "memory.json"


def _load() -> dict:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("enabled", True)
            d.setdefault("write_like_me", True)
            d.setdefault("items", [])
            return d
    except (OSError, ValueError):
        pass
    return {"enabled": True, "write_like_me": True, "items": []}


def _save(d: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def state() -> dict:
    with _lock:
        d = _load()
    return {"enabled": d["enabled"], "write_like_me": d["write_like_me"], "items": d["items"], "style": writing_style()}


def set_flags(enabled: bool | None = None, write_like_me: bool | None = None) -> dict:
    with _lock:
        d = _load()
        if enabled is not None:
            d["enabled"] = bool(enabled)
        if write_like_me is not None:
            d["write_like_me"] = bool(write_like_me)
        _save(d)
    return state()


def add(text: str, source: str = "you", key: str = "") -> dict | None:
    text = " ".join((text or "").split()).strip(" .")
    if len(text) < 3:
        return None
    text = text[:1].upper() + text[1:200]
    with _lock:
        d = _load()
        norm = _norm(text)
        if key:
            d["items"] = [i for i in d["items"] if i.get("key") != key]  # a new name/role replaces the old one
        elif any(_norm(i["text"]) == norm for i in d["items"]):
            return None
        item = {"id": uuid.uuid4().hex[:10], "text": text, "source": source, "key": key, "created": time.time()}
        d["items"].insert(0, item)
        d["items"] = d["items"][:MAX_ITEMS]
        _save(d)
        return item


def remove(item_id: str) -> bool:
    with _lock:
        d = _load()
        n = len(d["items"])
        d["items"] = [i for i in d["items"] if i["id"] != item_id]
        _save(d)
        return len(d["items"]) < n


def clear() -> None:
    with _lock:
        d = _load()
        d["items"] = []
        _save(d)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


# =============================================================== learning from what the user says
_ROLES = (r"accountant|bookkeeper|auditor|developer|engineer|programmer|designer|teacher|student|founder|co-?founder|"
          r"manager|consultant|lawyer|attorney|doctor|nurse|analyst|marketer|writer|editor|ceo|cto|cfo|coo|freelancer|"
          r"owner|architect|scientist|researcher|recruiter|salesperson|product manager|director|entrepreneur|"
          r"photographer|journalist|professor|lecturer|pharmacist|accountancy student|data scientist|trader|banker")
_PATTERNS: list[tuple[str, re.Pattern, str]] = [
    ("remember", re.compile(r"^\s*(?:please\s+|hey oculiz,?\s+)?(?:remember|note|keep in mind)(?: that)?[:,]?\s+(.{4,200}?)\s*[.!]?\s*$", re.I), "{0}"),
    ("name", re.compile(r"\b(?:[Mm]y name is|[Cc]all me)\s+([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+)?)\b"), "Name: {0}"),
    ("role", re.compile(rf"\b[Ii](?:'m|\u2019m| am)\s+(?:an?\s+|the\s+)?((?:[a-z\-]+\s+){{0,2}}(?:{_ROLES}))\b(?:\s+at\s+([A-Z][\w&.\-]*(?:\s+[A-Z][\w&.\-]*){{0,3}}))?"), "Role: {0}{1}"),
    ("company", re.compile(r"\b[Ii] work (?:at|for)\s+([A-Z][\w&.\-]*(?:\s+[A-Z][\w&.\-]*){0,3})"), "Works at {0}"),
    ("company", re.compile(r"\b[Mm]y (?:company|business|startup|firm) is(?: called)?\s+([A-Z][\w&.\-]*(?:\s+[A-Z][\w&.\-]*){0,3})"), "Their company is {0}"),
    ("location", re.compile(r"\b[Ii](?:'m|\u2019m| am) based in\s+([A-Z][\w\-]*(?:[ ,]+[A-Z][\w\-]*){0,2})|\b[Ii] live in\s+([A-Z][\w\-]*(?:[ ,]+[A-Z][\w\-]*){0,2})"), "Based in {0}"),
    ("", re.compile(r"\bI (?:always |usually )?prefer\s+(.{3,90}?)(?:[.!?]|$)", re.I), "Prefers {0}"),
]
_NOT_NAMES = {"Back", "Later", "Tomorrow", "Today", "When", "If", "Me", "Him", "Her", "It", "Them", "Oculiz"}


def learn_from(text: str) -> list[dict]:
    """Pick facts out of one message the user wrote (or said). Returns what was added."""
    if not ENABLED or not text or len(text) > 2000:
        return []
    with _lock:
        if not _load()["enabled"]:
            return []
    added = []
    for key, pat, fmt in _PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        groups = [g for g in m.groups()]
        if key == "remember":
            fact = groups[0]
            if re.match(r"^(?:to|me)\b", fact, re.I):  # "remind me to…" is a reminder, not a fact
                continue
            item = add(fact, "you")
        elif key == "name":
            if groups[0].split()[0] in _NOT_NAMES:
                continue
            item = add(fmt.format(groups[0]), "learned", "name")
        elif key == "role":
            item = add(fmt.format(groups[0].strip(), f" at {groups[1]}" if len(groups) > 1 and groups[1] else ""), "learned", "role")
        elif key == "location":
            place = next((g for g in groups if g), "")
            item = add(fmt.format(place.strip(" ,")), "learned", "location")
        else:
            item = add(fmt.format(*[g for g in groups if g]), "learned", key)
        if item:
            added.append(item)
    return added


def prompt_block(limit: int = 30) -> str:
    """The facts, for a system prompt (empty when memory is off or empty)."""
    if not ENABLED:
        return ""
    with _lock:
        d = _load()
    if not d["enabled"] or not d["items"]:
        return ""
    lines = "\n".join(f"- {i['text']}" for i in d["items"][:limit])
    return ("[What you know about the user (they chose to let Oculiz remember this; lines in the first person are their "
            "own words). Use it naturally when it helps; never recite the list:\n" + lines + "]")


# =============================================================== how the user writes
_WRITING = re.compile(r"\b(write|draft|rewrite|reply|respond|email|e-mail|message|post|letter|caption|bio|cover letter|"
                      r"proposal|announcement|tweet|linkedin|newsletter|note to|text to)\b", re.I)
_BRIT = re.compile(r"\b\w+(?:our|ise|ised|ising|isation|yse|ysed|tre|ogue|lled|lling)\b", re.I)
_AMER = re.compile(r"\b\w+(?:or|ize|ized|izing|ization|yze|yzed|ter|og|led|ling)\b", re.I)
_BRIT_WORDS = {"colour", "favour", "behaviour", "organise", "realise", "centre", "theatre", "analyse", "travelled", "cancelled",
               "programme", "catalogue", "neighbour", "honour", "apologise", "recognise", "licence", "defence"}
_AMER_WORDS = {"color", "favor", "behavior", "organize", "realize", "center", "theater", "analyze", "traveled", "canceled",
               "program", "catalog", "neighbor", "honor", "apologize", "recognize", "license", "defense"}
# A sign-off ends a message: on its own line, or after the last sentence ("…soon. Cheers"),
# optionally followed by a short name line.
_SIGNOFF = re.compile(r"(?:^|\n|[.!?]\s+)\s*(best regards|kind regards|warm regards|regards|best|cheers|thanks|many thanks|"
                      r"thank you|talk soon|speak soon|warmly|sincerely)[,!.]?\s*(?:\n[^\n]{1,40})?\s*$", re.I)
_GREETING = re.compile(r"^\s*(hi|hey|hello|dear|good morning|morning|hiya)\b", re.I)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
_style_cache: tuple[float, dict] | None = None


def _user_messages(limit: int = 400) -> list[str]:
    folder = paths.data_dir() / "conversations"
    out: list[str] = []
    try:
        files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:120]
    except OSError:
        return out
    for p in files:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for m in doc.get("messages", []):
            if m.get("role") == "user" and isinstance(m.get("text"), str):
                t = m["text"].strip()
                if len(t.split()) >= 6:
                    out.append(t)
        if len(out) >= limit:
            break
    return out[:limit]


def writing_style() -> dict:
    """A profile of how the user writes, from their own messages (cached)."""
    global _style_cache
    if _style_cache and time.time() - _style_cache[0] < 600:
        return _style_cache[1]
    msgs = _user_messages()
    words = sum(len(m.split()) for m in msgs)
    prof: dict = {"messages": len(msgs), "words": words, "ready": len(msgs) >= 12 and words >= 250, "traits": [], "summary": ""}
    if not prof["ready"]:
        _style_cache = (time.time(), prof)
        return prof
    text = "\n".join(msgs)
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.split()) >= 2]
    avg = sum(len(s.split()) for s in sentences) / max(1, len(sentences))
    contractions = len(re.findall(r"\b\w+'(?:s|re|ll|ve|d|m|t)\b", text, re.I)) / max(1, words) * 100
    excl = text.count("!") / max(1, len(sentences))
    emoji = len(_EMOJI.findall(text)) / max(1, len(msgs))
    lower_start = sum(1 for m in msgs if m[:1].islower()) / max(1, len(msgs))
    toks = set(re.findall(r"[a-z]+", text.lower()))
    brit, amer = len(toks & _BRIT_WORDS), len(toks & _AMER_WORDS)
    traits = []
    traits.append("short, direct sentences" if avg < 12 else "medium-length sentences" if avg < 20 else "long, detailed sentences")
    traits.append("relaxed tone with contractions" if contractions > 2.2 else "fairly formal, few contractions")
    if brit > amer:
        traits.append("British spelling (colour, organise)")
    elif amer > brit:
        traits.append("American spelling (color, organize)")
    if emoji >= 0.3:
        traits.append("uses emoji")
    elif emoji < 0.05:
        traits.append("no emoji")
    if excl > 0.25:
        traits.append("upbeat, with exclamation marks")
    if lower_start > 0.6:
        traits.append("often starts in lower case (keep drafts properly capitalised unless casual)")
    signoffs = [m.group(1).lower() for msg in msgs for m in [_SIGNOFF.search(msg)] if m]
    greet = [m.group(1).lower() for msg in msgs for m in [_GREETING.match(msg)] if m]
    fav_sign = max(set(signoffs), key=signoffs.count) if signoffs else ""
    fav_greet = max(set(greet), key=greet.count) if len(greet) >= 3 else ""
    if fav_greet:
        traits.append(f"opens with “{fav_greet.capitalize()}”")
    if fav_sign:
        traits.append(f"signs off with “{fav_sign.capitalize()}”")
    prof.update({"avg_sentence": round(avg, 1), "traits": traits,
                 "summary": "Writes in " + ", ".join(traits[:-1]) + (" and " + traits[-1] if len(traits) > 1 else traits[0]) + "."})
    _style_cache = (time.time(), prof)
    return prof


def style_block(request_text: str, expert_id: str = "") -> str:
    """For writing requests (or the Writing Coach): write the way the user does."""
    if not ENABLED:
        return ""
    with _lock:
        d = _load()
    if not d["write_like_me"]:
        return ""
    if expert_id != "writer" and not _WRITING.search(request_text or ""):
        return ""
    prof = writing_style()
    if not prof.get("ready"):
        return ""
    return ("[When you draft something for the user to send as themselves, match their own style: "
            + "; ".join(prof["traits"]) + ". Keep it natural; don't mention this.]")
