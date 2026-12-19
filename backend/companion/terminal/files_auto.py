"""P10: Files automations. "Every Friday at 6 pm tidy my Downloads", "when a
PDF lands in Downloads move it to Documents/Invoices". Kept in the same store
as other automations (backend/automations.py, type "files"); never cron,
launchd or the Windows task scheduler, and no model is ever called by a run.

The trigger and action are read from the user's own words by code (parse).
An unattended run moves only what the user's "Always allow" grants cover, at
most 50 files; anything else waits and notifies. Each run is in "What Oculiz
did" with Undo.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import uuid

from ... import automations, testclock
from . import did, fmt, switches

TYPE = "files"
STABLE_S = 60  # a file changed this recently may still be arriving
PARTIAL = (".crdownload", ".part", ".download", ".partial", ".tmp", ".oculizpart", ".opdownload")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_HINDI_DAYS = ("somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "ravivar")
FOLDERS = ("downloads", "desktop", "documents", "pictures")
KIND_WORDS = {"pdf": "pdf", "pdfs": "pdf", "picture": "image", "pictures": "image", "photo": "image",
              "photos": "image", "image": "image", "images": "image", "screenshot": "screenshot",
              "screenshots": "screenshot", "video": "video", "videos": "video", "zip": "archive",
              "installer": "installer", "installers": "installer", "document": "document", "documents": "document"}
KIND_NAME = {"pdf": "a PDF", "image": "a picture", "screenshot": "a screenshot", "video": "a video",
             "archive": "a zip", "installer": "an installer", "document": "a document"}
TIDY_INTO = {"image": "Images", "screenshot": "Images", "pdf": "Documents", "document": "Documents",
             "installer": "Installers", "archive": "Archives", "video": "Videos", "audio": "Audio"}
_last: str = ""  # the automation last named, for "delete it" (memory only)


# -- reading the words ---------------------------------------------------------------------------------------------
def _time(text: str) -> str | None:
    m = re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?|\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?|baje)\b"
                  r"|\bto\s+(\d{1,2}):(\d{2})\b", text, re.I)
    if not m:
        return None
    g = m.groups()
    hour, minute, half = (g[0], g[1], g[2]) if g[0] else (g[3], g[4], g[5]) if g[3] else (g[6], g[7], None)
    h, mins = int(hour), int(minute or 0)
    half = (half or "").lower().replace(".", "")
    if half == "pm" and h < 12:
        h += 12
    elif half == "am" and h == 12:
        h = 0
    elif half == "baje" and h < 12 and re.search(r"\bshaam\b", text, re.I):
        h += 12
    return f"{h:02d}:{mins:02d}" if h < 24 and mins < 60 else None


def _schedule(text: str) -> dict | None:
    t = text.lower()
    day = next((i for i in range(7) if re.search(rf"\b(?:{DAYS[i]}s?|{_HINDI_DAYS[i]})\b", t)), None)
    if not re.search(r"\b(?:every|each|daily|weekly|monthly|weekdays|har|roz)\b", t):
        return None
    when = _time(text) or "18:00"
    if day is not None:
        return {"kind": "weekly", "day": day, "time": when}
    if re.search(r"\bweekdays?\b", t):
        return {"kind": "weekdays", "time": when}
    if re.search(r"\b(?:month|monthly|mahine)\b", t):
        return {"kind": "monthly", "date": 1, "time": when}
    if re.search(r"\b(?:every\s+day|daily|har\s+(?:din|roz|shaam|subah)|roz|each\s+day|every\s+(?:morning|evening))\b", t):
        return {"kind": "daily", "time": when}
    return None


def _named_folder(word: str, home: str) -> str:
    return os.path.join(home, word.capitalize())


def _dest(words: str, folder: str, home: str) -> str:
    """"documents/invoices", "my Invoices folder": a place under the home folder, never outside it."""
    d = re.sub(r"^(?:my|the|a)\s+|\s+(?:folder|directory)$", "", words.strip().strip("\"'."), flags=re.I)
    parts = [p for p in re.split(r"[\\/]", d.replace("~", "")) if p not in ("", ".", "..")]
    if not parts or any(len(p) > 60 for p in parts):
        return ""
    parts = [p[:1].upper() + p[1:] for p in parts]
    from .. import folders

    if parts[0].lower() in FOLDERS:
        return folders.where_kept(os.path.join(home, *parts), home)
    in_documents = folders.where_kept(os.path.join(home, "Documents", *parts), home)
    return in_documents if os.path.isdir(in_documents) else os.path.join(folder, *parts)


def parse(text: str, home: str) -> dict | None:
    """The automation the words describe, or None when they don't describe one fully."""
    t = " ".join((text or "").split())
    folder_word = re.search(r"\b(downloads|desktop|documents|pictures)\b", t, re.I)
    kinds = "|".join(KIND_WORDS)
    arrives = re.search(
        rf"\b(?:when(?:ever)?|if)\b.{{0,20}}?\b({kinds})\b.{{0,25}}?\b(?:lands?|arrives?|shows?\s+up|appears?|comes?|"
        r"is\s+(?:saved|downloaded))\b.{0,10}?\b(?:in|on|into)?\s*(?:my\s+|the\s+)?(downloads|desktop|documents|pictures)\b"
        r".{0,20}?\b(?:move|put|file|send)\b\s+(?:it\s+|them\s+)?(?:to|into|in)\s+(.+?)[.!]?$", t, re.I)
    hindi = re.search(rf"\bjab\b.{{0,20}}?(downloads|desktop)\b.{{0,20}}?\b({kinds})\b.{{0,15}}?\baa?ye?\b.{{0,15}}?"
                      r"(?:use\s+)?(.+?)\s+(?:mein|me)\s+(?:daal|dal|rakh|move)", t, re.I)
    if arrives or hindi:
        kind_word, where, dest = (arrives.group(1), arrives.group(2), arrives.group(3)) if arrives \
            else (hindi.group(2), hindi.group(1), re.sub(r"^(?:to|toh)\s+", "", hindi.group(3).strip(), flags=re.I))
        folder = _named_folder(where, home)
        target = _dest(dest, folder, home)
        if not target or os.path.normcase(target) == os.path.normcase(folder):
            return None
        kind = KIND_WORDS[kind_word.lower()]
        return {"action": "move", "kind": kind, "folder": folder, "dest": target, "trigger": "arrives"}
    schedule = _schedule(t)
    if schedule and folder_word and re.search(r"\b(?:tidy|clean|organi[sz]e|sort|saaf|theek|arrange)\b", t, re.I):
        return {"action": "tidy", "folder": _named_folder(folder_word.group(1), home), "dest": "", "kind": "",
                "trigger": "schedule", "schedule": schedule}
    return None


# -- what the user approves ----------------------------------------------------------------------------------------
KIND_PLURAL = {"image": "pictures", "screenshot": "screenshots", "pdf": "PDFs", "document": "documents",
               "installer": "installers", "archive": "zips and archives", "video": "videos", "audio": "audio"}
CHANGED = "a folder it uses has changed since you made it. Delete it and make it again."


def _real(path: str) -> str:
    from .. import folders

    return str(folders.normalise(path))


def approval(spec: dict) -> dict:
    """Exactly what a run may do, as shown on the card and saved: each kind of file and the one folder it
    goes to, with links already followed. A run reads this, never today's code table."""
    root = _real(spec["folder"])
    if spec["action"] == "tidy":
        return {"moves_root": root, "moves": {k: os.path.join(root, name) for k, name in TIDY_INTO.items()}}
    dest = _real(spec["dest"])
    kinds = [spec["kind"], *(["screenshot"] if spec["kind"] == "image" else [])]
    return {"moves_root": root, "dest": dest, "moves": {k: dest for k in kinds}}


def card_lines(spec: dict, home: str) -> list[str]:
    by_dest: dict[str, list[str]] = {}
    for kind, dest in spec["moves"].items():
        by_dest.setdefault(dest, []).append(KIND_PLURAL.get(kind, kind))
    lines = []
    for dest, kinds in by_dest.items():
        what = " and ".join(kinds)
        lines.append(f"{what[0].upper() + what[1:]} → {_under_home(dest, home)}")
    return [*lines, "Anything else stays where it is"]


def changed(a: dict) -> bool:
    """Has a folder the approval names turned into something else (a link elsewhere)? Then nothing moves."""
    moves = a.get("moves")
    if not moves:
        return True
    same = lambda x, y: os.path.normcase(x) == os.path.normcase(y)  # noqa: E731
    return not same(_real(a["folder"]), a["moves_root"]) or any(not same(_real(d), d) for d in set(moves.values()))


# -- words about one ------------------------------------------------------------------------------------------------
def _under_home(path: str, home: str) -> str:
    rel = os.path.relpath(_real(path), _real(home))
    return path if rel.startswith("..") else rel.replace(os.sep, "/")


def when(a: dict) -> str:
    if a.get("trigger") == "arrives":
        return f"When {KIND_NAME.get(a.get('kind'), 'a file')} arrives in {os.path.basename(a['folder'])}"
    return automations.describe(a["schedule"])


def action_words(a: dict, home: str) -> str:
    if a["action"] == "tidy":
        return f"tidy your {_under_home(a['folder'], home)} folder into folders by kind"
    return f"move it to {_under_home(a['dest'], home)}"


def plain(a: dict, home: str) -> str:
    w = when(a)
    return f"{w[0].upper() + w[1:]}, {action_words(a, home)}."


def title_for(a: dict) -> str:
    folder = os.path.basename(a["folder"])
    if a["action"] == "move":
        return f"{a['kind'].upper() if a['kind'] == 'pdf' else a['kind'].capitalize()} filing"
    s = a["schedule"]
    lead = {"weekly": DAYS[s.get("day", 0)].capitalize(), "daily": "Daily", "weekdays": "Weekday",
            "monthly": "Monthly"}[s["kind"]]
    return f"{lead} {folder} tidy"


# -- the store ------------------------------------------------------------------------------------------------------
def entries() -> list[dict]:
    with automations._lock:
        return [a for a in automations._load() if a.get("type") == TYPE]


def _change(aid: str, **fields) -> dict | None:
    with automations._lock:
        items = automations._load()
        for a in items:
            if a.get("id") == aid and a.get("type") == TYPE:
                a.update(fields)
                automations._save(items)
                return a
    return None


def create(spec: dict, home: str) -> dict:
    global _last
    now = testclock.now()
    a = {"type": TYPE, "id": uuid.uuid4().hex[:10], "enabled": True, "created": now, "last_run": 0, "runs": 0,
         "last_status": "", "expert": "", "pending": 0, "home": home, **spec}
    if "moves" not in a:  # the card path brings the very map it showed
        a.update(approval(a))
    a.setdefault("schedule", {"kind": "daily", "time": "00:00"})
    a["title"] = title_for(a)
    a["prompt"] = plain(a, home)
    a["next_run"] = now if a["trigger"] == "arrives" else automations.next_run(a["schedule"], now)
    a["seen"] = _marks(a) if a["trigger"] == "arrives" else []  # only what arrives from now on
    with automations._lock:
        items = automations._load()
        items.insert(0, a)
        automations._save(items)
    _last = a["id"]
    return a


def set_enabled(aid: str, on: bool) -> dict | None:
    a = next((x for x in entries() if x["id"] == aid), None)
    if a is None:
        return None
    nxt = testclock.now() if a["trigger"] == "arrives" else automations.next_run(a["schedule"], testclock.now())
    return _change(aid, enabled=on, off_logged=False, **({"next_run": nxt} if on else {}))


def set_time(aid: str, text: str) -> dict | None:
    a = next((x for x in entries() if x["id"] == aid), None)
    new = _time(text)
    if a is None or a["trigger"] != "schedule" or not new:
        return None
    day = _schedule(f"every {text}")
    schedule = {**a["schedule"], "time": new}
    if day and day["kind"] == "weekly":
        schedule = {"kind": "weekly", "day": day["day"], "time": new}
    changed = {**a, "schedule": schedule}
    return _change(aid, schedule=schedule, title=title_for(changed), prompt=plain(changed, a["home"]),
                   next_run=automations.next_run(schedule, testclock.now()))


def delete(aid: str) -> bool:
    return automations.delete(aid)


def find(words: str, text: str = "") -> tuple[dict | None, str]:
    """The one automation meant by `words` (a name, a day, a folder, "it"); else (None, a line saying which)."""
    global _last
    have = entries()
    if not have:
        return None, "You don't have any automations."
    exact = next((a for a in have if a["id"] == words), None)  # F97: code names it by its id
    if exact is not None:
        _last = exact["id"]
        return exact, ""
    want = [w for w in re.findall(r"[a-z]+", f"{words} {text}".lower())
            if w not in ("my", "the", "one", "it", "that", "this", "automation", "pause", "delete", "resume", "remove",
                         "stop", "start", "run", "change", "review", "to", "at", "a", "pm", "am", "please")]
    scored = [(sum(1 for w in want if w in f"{a['title']} {a['prompt']}".lower()), a) for a in have]
    best = max(s for s, _ in scored)
    hits = [a for s, a in scored if s == best]
    if len(hits) > 1:
        hits = [a for a in hits if a["id"] == _last] or hits
    if len(hits) == 1 and (best or len(have) == 1 or hits[0]["id"] == _last):
        _last = hits[0]["id"]
        return hits[0], ""
    return None, "Which one? " + ", ".join(a["title"] for a in have) + "."


def listing_line() -> str:
    have = entries()
    if not have:
        return "You don't have any automations."
    rows = ", ".join(f"{a['title']} ({when(a)[0].lower() + when(a)[1:]}{'' if a['enabled'] else ', paused'})"
                     for a in have[:8])
    return f"You have {fmt.plural(len(have), 'automation')}: {rows}."


# -- a run ------------------------------------------------------------------------------------------------------------
SEEN_MAX = 2000


def _mark(path: str) -> str:
    """One file as it is now: its name, size and change time. Undo puts back the same file, so it keeps its
    mark; a new download with an old name has a new one."""
    try:
        st = os.lstat(path)
    except OSError:
        return ""
    return f"{os.path.basename(path)}|{st.st_size}|{st.st_mtime_ns}"


def _marks(a: dict) -> list[str]:
    try:
        return [_mark(e.path) for e in os.scandir(a["folder"]) if e.is_file(follow_symlinks=False)]
    except OSError:
        return []


def remember(aid: str, marks: list[str]) -> None:
    """F96: files this automation has moved. One that comes back as it was (Undo) is not moved again; a new
    copy under the same name has its own mark."""
    a = next((x for x in entries() if x["id"] == aid), None)
    if a is not None and marks:
        _change(aid, seen=[*a.get("seen", []), *[m for m in marks if m]][-SEEN_MAX:])


def plan(a: dict, now: float) -> list[tuple[str, str]]:
    """The moves this automation wants now: (file, destination folder). A file still arriving is left."""
    from ..platform.files import kind_of

    out = []
    if changed(a):
        return []
    try:
        found = sorted(os.scandir(a["folder"]), key=lambda e: e.name.lower())
    except OSError:
        return []
    for e in found:
        if not e.is_file(follow_symlinks=False) or e.name.startswith(".") or e.name.lower().endswith(PARTIAL):
            continue
        try:
            if now - e.stat(follow_symlinks=False).st_mtime < STABLE_S:
                continue
        except OSError:
            continue
        dest = a["moves"].get(kind_of(e.name))
        if dest and _mark(e.path) not in a.get("seen", []):  # F96: moved once; taken back means leave it
            out.append((e.path, dest))
    return out


def _allowed(src: str, dst: str, grants) -> bool:
    """May this move happen with nobody there? Only what the gate passes on a grant, or a move whose two ends
    each have the user's "Always allow"."""
    from .. import act, folders, gate, grants as grants_mod, profiles, scope

    if not folders.check(src).ok or folders.check(dst).reason not in ("", "ok", "not_approved"):
        return False
    d = gate.decide("move", {"src": src, "dst": dst}, tier=act.REVERSIBLE, tools=profiles.tools_of("files"),
                    scope=scope.Scope(), grants=tuple(grants))
    if d.row == "granted":
        return True
    return d.row == "out_of_scope" and grants_mod.covers_across("move", {"src": src, "dst": dst}, grants)


def run(a: dict, now: float | None = None) -> dict:
    """One unattended run: {"moved": n, "waiting": n}."""
    from .. import grants as grants_mod
    from ..platform import files as F

    now = testclock.now() if now is None else now
    if switches.off() & {"P10", "P1"}:
        if not a.get("off_logged"):
            did.add(f"{a['title']} didn't run: it's turned off in Settings → What Oculiz can do.",
                    task_id=f"auto-{a['id']}", trace_id="", verb="automation", undo=[])
            _change(a["id"], off_logged=True)
        return {"moved": 0, "waiting": 0, "off": True}
    if changed(a):
        if not a.get("changed_told"):
            _tell(a, f"{a['title']} didn't run: {CHANGED}", f"Your {a['title']} didn't run: {CHANGED}")
            _change(a["id"], changed_told=True)
        return {"moved": 0, "waiting": 0, "changed": True}
    moves = plan(a, now)
    grants = grants_mod.all_grants()
    if len(moves) > grants_mod.GRANT_FILES_MAX:
        ready, waiting = [], moves
    else:
        ready = [m for m in moves if _allowed(*m, grants)]
        waiting = [m for m in moves if m not in ready]
    task_id = f"auto-{a['id']}-{int(now)}"
    records, failed, done, stopped = [], 0, [], False
    for src, dst in ready:
        if _stop_asked(a):
            stopped = True
            break
        mark = _mark(src)
        try:
            records.append(F.move(src, dst, task_id))
            done.append(mark)
        except F.FilesError:
            failed += 1
    if records:
        then = ", then stopped because you paused or switched it off" if stopped else ""
        did.add(f"{a['title']} moved {fmt.plural(len(records), 'file')}{then}.", task_id=task_id, trace_id="",
                verb="automation", undo=records)
    fields = {"off_logged": False, "last_run": now, "runs": a.get("runs", 0) + (1 if records else 0),
              "pending": len(waiting), "last_status": "failed: a file couldn't be moved" if failed else "ok"}
    fields["seen"] = [*a.get("seen", []), *done][-SEEN_MAX:]
    signature = sorted(os.path.basename(s) for s, _ in waiting)
    if waiting and signature != a.get("told"):
        notify(a, len(waiting))
    fields["told"] = signature
    _change(a["id"], **fields)
    return {"moved": len(records), "waiting": len(waiting)}


def _stop_asked(a: dict) -> bool:
    """Checked before every file: Settings, a pause or a delete ends a run that is under way."""
    if switches.off() & {"P10", "P1"}:
        return True
    now = next((x for x in entries() if x["id"] == a["id"]), None)
    return now is None or bool(a.get("enabled") and not now.get("enabled"))


def notify(a: dict, n: int) -> None:
    _tell(a, f"{a['title']} is waiting for you: {fmt.plural(n, 'file')} to move.",
          f"Your {a['title']} wants to move {fmt.plural(n, 'file')}: Review")


def _tell(a: dict, logged: str, message: str) -> None:
    from ...agents import jobs

    did.add(logged, task_id=f"auto-{a['id']}", trace_id="", verb="automation", undo=[])
    jobs.broadcast({"type": "automation_needs_you", "id": a["id"], "title": a["title"], "message": message})


def tick(now: float | None = None) -> list[dict]:
    """Run what's due. Schedules missed by more than the catch-up window are skipped, not run late."""
    now = testclock.now() if now is None else now
    reports = []
    for a in entries():
        if not a.get("enabled") or a.get("next_run", 0) > now:
            continue
        if a["trigger"] == "schedule":
            _change(a["id"], next_run=automations.next_run(a["schedule"], now))
            if now - a["next_run"] > automations.CATCH_UP_S:
                continue
        report = run(a, now)
        reports.append({"id": a["id"], **report})
    return reports
