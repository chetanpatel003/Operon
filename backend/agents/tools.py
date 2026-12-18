"""The tools a background job can use, and their safety rules.

A job works inside its own folder. It can read files anywhere the user can,
but writes only inside its folder, and anything that looks destructive
outside it (deleting, moving, formatting) needs the user's yes first.
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

MAX_OUTPUT = 12000

SCHEMAS = [
    {"type": "function", "function": {
        "name": "update_plan",
        "description": "Set or update your step-by-step plan. The user sees it as your progress. Keep it to 3-8 short steps; mark each pending, in_progress or done.",
        "parameters": {"type": "object", "properties": {"steps": {"type": "array", "items": {
            "type": "object", "properties": {
                "text": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "in_progress", "done"]}},
            "required": ["text", "status"]}}}, "required": ["steps"]}}},
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Run a Windows PowerShell command in your working folder and get its output. Use it for files, Python scripts, installing packages into tmp/, converting documents, etc. Long-running servers are not allowed.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"},
            "timeout_s": {"type": "integer", "description": "Default 120, max 600."}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Create or overwrite a text file inside your working folder (path relative to it, e.g. output/report.md or tmp/build.py).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                       "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "make_file",
        "description": ("Make a finished file: Word (.docx), PDF (.pdf), Excel (.xlsx), PowerPoint (.pptx), .csv, .md, "
                        ".txt or a web page (.html); the name's extension picks the format. No Python needed. Write ALL "
                        "the content, one line per item: '# Title', '## Heading' (a deck: a new slide; a workbook: "
                        "the next table's sheet), plain paragraphs, '- bullet', '1. step', '> speaker note', table rows "
                        "'| Month | Sales |' then '| Jan | 1,200 |' (a cell '=SUM(B2:B4)' is a formula), 'chart: column "
                        "Sales vs Month' after its table (column, bar, line, pie, scatter), 'pivot: sum Sales by Region' (sum, "
                        "count, average, max, min; 'by Region and Month' for columns too), 'transition: fade' and "
                        "'animate: fade' for a deck's effects, '---' a page break or new "
                        "slide; **bold** inside a line. It goes in output/; save_to also saves a copy in a folder the "
                        "user named (never overwriting), and open shows it to them."),
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "The file name, e.g. 'Coffee market report.docx'."},
            "lines": {"type": "array", "items": {"type": "string"}, "description": "The content, one line each."},
            "save_to": {"type": "string", "description": "A folder the user named: '~/Downloads', '~/Documents', "
                                                         "'~/Desktop' or a full path. Leave out to keep it in output/."},
            "open": {"type": "boolean", "description": "Open it for the user when done (when they'd want to see it)."}},
            "required": ["name", "lines"]}}},
    {"type": "function", "function": {
        "name": "open_file",
        "description": "Open a file you made, or a folder or file the user named, for them to see (in its own app).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a text file (relative to your folder, or an absolute path on this PC).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "List a folder (relative to your folder, or absolute).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "web_search",
        "description": "Search the web. Returns an answer with source links. Use for facts, news, prices, companies, people.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "fetch_url",
        "description": "Download a web page (or text file) and return its readable text.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "app_find_action",
        "description": "Find the actions available in the user's connected apps (Gmail, Google Calendar, Slack, Notion, GitHub, ...) for a task, e.g. 'find unread emails from my boss in Gmail' or 'create a Google Calendar event'. Returns action slugs with their parameters and whether the app is connected. Use this before app_run_action.",
        "parameters": {"type": "object", "properties": {"task": {"type": "string", "description": "What you want to do, in plain words, naming the app."}},
                       "required": ["task"]}}},
    {"type": "function", "function": {
        "name": "app_run_action",
        "description": "Run one action from app_find_action in the user's connected app, with arguments matching its parameters. Actions that send, create, change or delete something ask the user first automatically.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "description": "The action slug, e.g. GMAIL_FETCH_EMAILS."},
            "arguments": {"type": "object", "description": "The action's arguments."},
            "summary": {"type": "string", "description": "One plain sentence describing exactly what this will do, shown to the user if it needs their OK (e.g. 'Send an email to Sam <sam@x.com> with the subject \"Q3 report\"')."}},
            "required": ["action", "arguments"]}}},
    {"type": "function", "function": {
        "name": "ask_user",
        "description": "Ask the user a question only they can answer (which account, their own details, a choice that changes the result) or to approve something risky. Bundle everything you need into one message. Your work pauses until they reply.",
        "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}}},
    {"type": "function", "function": {
        "name": "finish",
        "description": "Finish the job. `summary` is your final message to the user: lead with the result, then only what helps. `files` lists the deliverables you made (paths relative to your folder).",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}}},
            "required": ["summary"]}}},
]

# -- tiers (F40): every job tool through the trust gate (companion/gate.decide_job) --------
JOB_TOOLS = frozenset(s["function"]["name"] for s in SCHEMAS)  # the job profile's tool list
TIERS = {
    "update_plan": "read_only", "ask_user": "read_only", "finish": "read_only",
    "read_file": "read_only", "list_dir": "read_only", "web_search": "read_only", "app_find_action": "read_only",
    "write_file": "reversible",   # inside the job's folder only (resolve refuses anything else)
    "make_file": "reversible",    # a new file in output/ (and a new copy where the user said; never an overwrite)
    "open_file": "reversible",    # shows a file or folder; the gate asks for one the job didn't make or wasn't named
    "fetch_url": "per_call",      # no query string: a plain read; with one: by the gate's rules
    "run_command": "per_call",    # needs_approval: irreversible; otherwise reversible
    "app_run_action": "per_call",  # sends, creates, changes, deletes: irreversible; reads: read_only
}


def tier_of(name: str, args: dict, workspace: Path) -> str:
    """read_only, reversible or irreversible for one call."""
    from urllib.parse import urlsplit

    t = TIERS.get(name, "irreversible")
    if t != "per_call":
        return t
    args = args if isinstance(args, dict) else {}
    if name == "fetch_url":  # no query string and an ordinary path: a plain read (F42)
        from ..companion.gate import odd_path

        url = str(args.get("url") or "")
        return "reversible" if (urlsplit(url).query or odd_path(url)) else "read_only"
    if name == "run_command":
        return "irreversible" if needs_approval(str(args.get("command") or ""), workspace) else "reversible"
    if name == "app_run_action":
        from ..connected_apps import service as apps

        return "irreversible" if apps.needs_approval(str(args.get("action") or "")) else "read_only"
    return "irreversible"


# Commands that change or remove things; outside the job folder they need a yes.
_DESTRUCTIVE = re.compile(
    r"\b(remove-item|rm|rmdir|rd|del|erase|move-item|mv|rename-item|ren|format(-volume)?|diskpart|"
    r"clear-content|set-content|out-file|shutdown|restart-computer|stop-computer|reg\s+delete|"
    r"remove-itemproperty|stop-process|taskkill|cipher|takeown|icacls)\b",
    re.I,
)
_ABS_PATH = re.compile(r"(?:[A-Za-z]:\\|\\\\|%[A-Z]+%|\$env:|~[\\/])")


def needs_approval(command: str, workspace: Path) -> str | None:
    """A reason to ask first, or None if the command is fine to run."""
    if not _DESTRUCTIVE.search(command):
        return None
    ws = str(workspace).lower()
    for m in re.finditer(r"[A-Za-z]:\\[^\s'\"|;&]*", command):
        if not m.group(0).lower().startswith(ws):
            return f"It changes or deletes something outside the job's folder ({m.group(0)})."
    if re.search(r"(\$env:|%[A-Z]+%|~[\\/]|\\\\)", command, re.I):
        return "It changes or deletes something outside the job's folder."
    if re.search(r"\b(format(-volume)?|diskpart|shutdown|restart-computer|stop-computer|reg\s+delete)\b", command, re.I):
        return "It changes system settings."
    return None


def resolve(workspace: Path, path: str, write: bool = False) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(path)))
    if not p.is_absolute():
        p = workspace / p
    p = p.resolve()
    if write:
        try:
            p.relative_to(workspace.resolve())
        except ValueError as e:
            raise PermissionError("Files can only be written inside the job's folder.") from e
    return p


def _truncate(s: str, limit: int = MAX_OUTPUT) -> str:
    if len(s) <= limit:
        return s
    half = limit // 2
    return s[:half] + f"\n…[{len(s) - limit} characters cut]…\n" + s[-half:]


def run_command(workspace: Path, command: str, timeout_s: int = 120) -> str:
    timeout_s = max(5, min(int(timeout_s or 120), 600))
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if sys.platform == "win32":
        args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command]
        flags = 0x08000000  # CREATE_NO_WINDOW
    else:
        args = ["/bin/bash", "-lc", command]
        flags = 0
    try:
        from backend.companion.platform import proc

        r = proc.call(args, cwd=str(workspace), capture_output=True, timeout=timeout_s, env=env,
                           creationflags=flags, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return f"[timed out after {timeout_s}s]"
    out = r.stdout.decode("utf-8", "replace")
    err = r.stderr.decode("utf-8", "replace")
    text = out + (("\n[stderr]\n" + err) if err.strip() else "")
    return _truncate(f"[exit {r.returncode}]\n{text.strip()}")


def write_file(workspace: Path, path: str, content: str) -> str:
    p = resolve(workspace, path, write=True)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"wrote {p.relative_to(workspace.resolve())} ({len(content)} chars)"


KNOWN_FOLDERS = ("desktop", "documents", "downloads", "pictures", "music", "videos")


def save_folder(where: str) -> Path:
    """The folder a deliverable is saved to: a known name ("Downloads", "my documents"), "~/…", or a full path.
    It must exist (a job never makes folders outside its own) and be under the user's home."""
    w = " ".join(str(where or "").strip().strip("\"'").split())
    low = w.lower().removeprefix("my ").removesuffix(" folder").strip()
    home = Path.home()
    if low in KNOWN_FOLDERS or low == "download":
        p = home / ("Downloads" if low.startswith("download") else low.capitalize())
    else:
        p = home / w[2:] if w[:2] in ("~/", "~\\") else home if w == "~" else Path(os.path.expandvars(w))
        if not p.is_absolute():
            p = home / p
    p = p.resolve()
    try:
        p.relative_to(home.resolve())
    except ValueError as e:
        raise PermissionError("I can only save into folders in your home folder.") from e
    if not p.is_dir():
        raise PermissionError(f"There's no folder {p}.")
    return p


def free_name(folder: Path, name: str) -> Path:
    """name, or "name (2)", "name (3)" … : never an existing file."""
    p = folder / name
    stem, ext = p.stem, p.suffix
    n = 2
    while p.exists():
        p = folder / f"{stem} ({n}){ext}"
        n += 1
    return p


def make_file(workspace: Path, name: str, lines, save_to: str = "", open_after: bool = False, opener=None) -> dict:
    """The finished file in output/ (deliverables.render), a copy in save_to, opened if asked. Returns
    {"made": [paths], "message": text}."""
    from ..companion import deliverables

    raw = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", Path(str(name or "")).name).strip(" .")
    if not raw or not deliverables.ext_of(raw):
        raise ValueError("Give the file a name with its type, e.g. 'Report.docx' or 'Plan.pdf'.")
    data = deliverables.render(raw, lines if isinstance(lines, list) else [str(lines or "")])
    out = workspace.resolve() / "output"
    out.mkdir(parents=True, exist_ok=True)
    first = free_name(out, raw)
    first.write_bytes(data)
    made = [first]
    if save_to:
        dest = free_name(save_folder(save_to), raw)
        dest.write_bytes(data)
        made.append(dest)
    shown = made[-1]
    if open_after:
        (opener or open_path)(shown)
    where = f" and saved it as {shown}" if len(made) > 1 else ""
    return {"made": [str(p) for p in made],
            "message": f"made output/{first.name} ({len(data):,} bytes){where}" + (" and opened it" if open_after else "")}


def open_path(path: Path) -> None:
    """The user's file or folder, in its own app, through the platform layer (F113)."""
    from ..companion.platform import proc

    if sys.platform == "win32":
        proc.startfile(path)
    else:
        proc.spawn(["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", str(path)])


def read_file(workspace: Path, path: str, offset: int = 0, limit: int = 400) -> str:
    p = resolve(workspace, path)
    if not p.exists():
        return f"not found: {p}"
    if p.is_dir():
        return list_dir(workspace, str(p))
    if p.stat().st_size > 30_000_000:
        return "file too large to read as text"
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    offset = max(0, int(offset or 0))
    limit = max(1, min(int(limit or 400), 2000))
    chunk = lines[offset:offset + limit]
    more = f"\n…({len(lines) - offset - len(chunk)} more lines)" if offset + len(chunk) < len(lines) else ""
    return _truncate("\n".join(chunk) + more)


def list_dir(workspace: Path, path: str) -> str:
    p = resolve(workspace, path or ".")
    if not p.is_dir():
        return f"not a folder: {p}"
    rows = []
    for child in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))[:300]:
        try:
            size = "" if child.is_dir() else f"  {child.stat().st_size:,} B"
        except OSError:
            size = ""
        rows.append(("[dir] " if child.is_dir() else "      ") + child.name + size)
    return "\n".join(rows) or "(empty)"


_TAG = re.compile(r"<[^>]+>")
_DROP = re.compile(r"<(script|style|noscript|svg|head)[^>]*>.*?</\1>", re.S | re.I)


def html_to_text(raw: str) -> str:
    raw = _DROP.sub(" ", raw)
    raw = re.sub(r"<(br|p|div|li|h[1-6]|tr)\b[^>]*>", "\n", raw, flags=re.I)
    text = html.unescape(_TAG.sub(" ", raw))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def fetch_url(url: str) -> str:
    import httpx

    if not re.match(r"^https?://", url, re.I):
        return "only http(s) URLs can be fetched"
    try:
        r = httpx.get(url, timeout=25.0, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Oculiz/0.1"})
    except httpx.HTTPError as e:
        return f"couldn't fetch: {e}"
    ctype = r.headers.get("content-type", "")
    if "html" in ctype:
        text = html_to_text(r.text)
    elif "json" in ctype or "text" in ctype:
        text = r.text
    else:
        return f"[{r.status_code}] {ctype or 'binary'} content ({len(r.content)} bytes) — download it with run_command instead"
    return _truncate(f"[{r.status_code}] {url}\n\n{text}", 20000)


def describe_call(name: str, args: dict) -> str:
    """One readable line for the job's activity log."""
    if name == "run_command":
        return "Ran: " + (args.get("command") or "")[:160]
    if name == "write_file":
        return "Wrote " + (args.get("path") or "")
    if name == "read_file":
        return "Read " + (args.get("path") or "")
    if name == "list_dir":
        return "Looked in " + (args.get("path") or ".")
    if name == "web_search":
        return "Searched: " + (args.get("query") or "")
    if name == "fetch_url":
        return "Opened " + (args.get("url") or "")[:120]
    if name == "update_plan":
        return "Updated the plan"
    if name == "ask_user":
        return "Asked you a question"
    if name == "app_find_action":
        return "Looked in your apps: " + (args.get("task") or "")[:140]
    if name == "app_run_action":  # written by code, never the model's summary (F40)
        from ..companion.gate import action_name

        return ("Used " + action_name(str(args.get("action") or "")))[:160]
    if name == "finish":
        return "Finished"
    return name + " " + json.dumps(args)[:120]
