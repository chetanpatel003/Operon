"""What Oculiz says, written by code (F78): a fact line for each command that
worked, filled from what its steps reported; the confirm card's words,
filled from the parsed command and its expanded steps; and Show details (the
real command lines). The model's words never reach a fact line or a card;
its note() shows only when every command in the round worked (gate_notes).
"""

from __future__ import annotations

import os

import string

from . import facts9, fmt
from .command import Command, Round
from .pack import verb
from .run import Outcome, RunCtx

GENERIC = "Done."


def _fill(template: str, fields: dict) -> str:
    """The template with its fields; "" when a field is missing (the caller falls back)."""
    names = {f for _, f, _, _ in string.Formatter().parse(template) if f}
    if not names <= fields.keys():
        return ""
    return template.format(**{k: fields[k] for k in names})


def _paths_of(o: Outcome, key: str) -> list[str]:
    return [s.args[key] for s in o.steps if key in s.args]


def _summary(out: dict, folder: str, rc: RunCtx) -> str:
    from ..platform.files import summary_line

    total = out.get("total", 0)
    if not total:
        return f"{fmt.where(folder, rc.home)} is empty." if out.get("folder") else "Nothing found."
    w = fmt.where(folder, rc.home)
    return f"{w[0].upper() + w[1:]}: {summary_line(out.get('counts') or {})}."


def _span(minutes: int) -> str:
    if minutes % 60 == 0:
        return fmt.plural(minutes // 60, "hour")
    return fmt.plural(minutes, "minute")


def _setting_line(out: dict, rc: RunCtx) -> str:
    """P6: what a device setting is now, from what the recipe reported."""
    name, value = out.get("name", ""), out.get("new", "")
    if name == "brightness":
        return f"Brightness set to {value}%."
    if name == "keep_awake":
        return "Your computer can sleep again." if value == "0" else \
            f"Keeping your computer awake for {_span(int(value))}."
    if name == "display":
        said = {"pc_only": "only this screen", "duplicate": "both screens showing the same thing",
                "extend": "both screens, extended", "second_only": "only the other monitor"}.get(value, value)
        return f"You were already on {said}." if out.get("unchanged") else f"Done: you're on {said} now."
    label = {"bluetooth": "Bluetooth", "wifi": "Wi-Fi",
             "night_shift": "Night light" if rc.os_name == "win" else "Night Shift"}.get(name, name)
    if out.get("unchanged"):
        return f"{label} was already {value}."
    if name == "wifi" and value == "off":
        return "Wi-Fi is off. Say \"turn on Wi-Fi\" to reconnect: that works offline."
    return f"{label} is {value}."


def fields_for(o: Outcome, rc: RunCtx) -> tuple[str, dict]:
    """(form, fields) for a command that worked: from its steps and what they reported."""
    c, v, outs = o.cmd, o.cmd.verb, o.outs
    first = outs[0] if outs else {}
    s0 = o.steps[0].args if o.steps else {}
    f: dict = {"file_manager": "Finder" if rc.os_name == "mac" else "File Explorer"}
    if facts9.handles(v):
        return "", {"summary": facts9.line(v, first, rc.os_name)}
    if v in ("device_setting", "wifi_off", "keep_awake"):
        return "", {"line": _setting_line(first, rc)}
    if v == "automation_create":
        spec = s0.get("spec") or {}
        from .. import grants

        covered = any(g.kind == grants.FILES and grants._within(spec.get("folder", ""), g.folder)
                      for g in grants.all_grants())
        note = "" if covered else (" Until you choose Always allow for "
                                   f"{fmt.name(spec.get('folder', ''))}, it will ask you before moving anything.")
        return "", {"title": first.get("title", ""), "note": note}
    if v in ("automation_change", "automation_list"):
        return "", {"summary": first.get("summary", "")}
    if v == "automation_delete":
        return "", {"title": first.get("title", "")}
    if v == "automation_review":
        return "", {"things": fmt.things(_paths_of(o, "src"))}
    if v == "backup_now":
        return "", {"what": s0.get("what", "")}
    if v.startswith("tab_") or v == "window_close":
        return "", {}
    if v in ("media_play_pause", "media_next", "media_previous"):
        return "" if first.get("told") else "closed", {}
    if v == "screenshot":
        return first.get("form", ""), {"name": first.get("name", ""), "where": first.get("where", "") or "Desktop"}
    if v in ("copy_path", "copy_text", "eject"):
        return "", {"name": first.get("name", "")}
    if v == "print_file":
        return "", {"name": first.get("name", ""), "printer": first.get("printer", "")}
    if v == "default_browser":
        return first.get("form", ""), {"app": first.get("app", "")}
    if v == "list":
        if o.steps and o.steps[0].op == "stat_many":
            return "", {"summary": f"{fmt.plural(first.get('total', 0), 'file')} match."}
        return "", {"summary": _summary(first, s0.get("folder", ""), rc)}
    if v == "find":
        if not o.steps:
            return "", {"summary": "Nothing matched, so nothing was deleted."}
        if o.steps[0].op == "trash":
            return "", {"summary": f"Moved {fmt.things(_paths_of(o, 'path'))} to Oculiz's trash."}
        from ..platform.files import summary_line

        where = fmt.where(s0.get("folder", ""), rc.home)
        if not first.get("total"):
            what = (c.args.get("name") or "files").strip("*") or "files"
            return "none", {"what": what if what != "files" else "matching files", "where": where}
        if first.get("total") == 1 and first.get("entries"):
            # Step 10c: one match is named ("where is reports.pdf" -> "Found Report.pdf in Desktop."), so a loose
            # match is visible to the user too; two or more keep the count line.
            return "", {"summary": f"Found {fmt.name(first['entries'][0]['name'])} in {where}."}
        return "", {"summary": f"Found {summary_line(first.get('counts') or {})} in {where}."}
    if v == "size":
        total = sum(x.get("bytes", 0) for x in outs)
        return "", {"name": fmt.things(_paths_of(o, "path")), "size": fmt.size(total)}
    if v == "info":
        e = (first.get("entries") or [{}])[0]
        return "", {"name": e.get("name", ""), "kind": fmt.a_kind(e.get("kind", "")).split(" ", 1)[-1],
                    "size": fmt.size(e.get("size")), "when": fmt.when(e.get("mtime"))}
    if v in ("open", "open_risky") and first.get("front") is False:
        return "behind", {"name": fmt.name(first.get("path") or s0.get("path", ""))}
    if v in ("open", "open_risky"):
        f["name"] = fmt.name(s0.get("path", ""))
        return ("folder" if first.get("folder") else ""), f
    if v == "reveal":
        f["name"] = fmt.name(s0.get("path", ""))
        return "", f
    if v == "open_url":
        from .. import sites

        return "", {"title": sites.name_for(first.get("url") or s0.get("url", "")) or first.get("host") or "the page"}
    if v in ("make_folder", "touch"):
        p = s0.get("path", "")
        return "", {"name": fmt.name(p), "where": fmt.where(fmt._pm(p).dirname(p), rc.home)}
    if v in ("move", "copy"):
        srcs = _paths_of(o, "src")
        if o.steps and all(s.op == "rename" for s in o.steps) and len(o.steps) == 1:
            return "", {"old": fmt.name(s0["src"]), "new": s0["new_name"]}
        dst = next((s.args["dst"] for s in o.steps if "dst" in s.args), "")
        return "", {"things": fmt.things(srcs), "where": fmt.where(dst, rc.home)}
    if v == "rename":
        if len(o.steps) == 1:
            return "", {"old": fmt.name(s0["src"]), "new": s0["new_name"]}
        return "", {"old": fmt.things(_paths_of(o, "src")), "new": f"names starting “{c.args.get('prefix', '')}”"}
    if v in ("trash", "dev_junk"):
        paths = _paths_of(o, "path")
        size = sum(_bytes(x) for x in outs)
        return "", {"things": fmt.things(paths), "size": fmt.size(size)}
    if v == "zip":
        return "", {"name": fmt.name(first.get("to", s0.get("out", ""))),
                    "where": fmt.where(fmt._pm(s0.get("out", "")).dirname(s0.get("out", "")), rc.home),
                    "things": fmt.plural(first.get("count", 0), "file")}
    if v == "unzip":
        to = first.get("to", "")
        return "", {"name": fmt.name(s0.get("path", "")), "where": fmt.where(to, rc.home),
                    "things": fmt.plural(first.get("count", 0), "file")}
    if v == "empty_oculiz_trash":
        return "", {"size": fmt.size(first.get("bytes"))}
    if v == "read":
        return "", {"name": ", ".join(fmt.name(x.get("path", "")) for x in outs if isinstance(x, dict))}
    if v == "search_text":
        where = fmt.where((s0.get("paths") or [""])[0], rc.home)
        if not first.get("total"):
            return "none", {"needle": first.get("needle", ""), "where": where}
        return "", {"needle": first.get("needle", ""), "things": fmt.things([e["path"] for e in first["entries"]])}
    if v == "text_replace":
        return "", {"old": s0.get("old", ""), "new": s0.get("new", ""), "name": fmt.name(s0.get("path", "")),
                    "count": fmt.plural(first.get("count", 0), "time")}
    if v == "sheet_edit":
        p = first.get("path") or s0.get("path", "")
        return "", {"did": _did_to_sheet(first, s0), "sheet": first.get("sheet", ""), "name": fmt.name(p),
                    "note": _note(first, rc)}
    if v in ("doc_create", "doc_append", "sheet_chart", "make"):
        p = first.get("path") or s0.get("path", "")
        f = {"name": fmt.name(p), "where": fmt.where(fmt._pm(p).dirname(p), rc.home), "chart": first.get("chart", ""),
             "y": first.get("y", s0.get("y", "")), "x": first.get("x", s0.get("x", "")), "sheet": first.get("sheet", "")}
        f["note"] = _note(first, rc)
        if first.get("op") == "live" and v == "sheet_chart":
            return "live", f
        if first.get("sampled"):
            f.update(points=f"{first.get('rows', 0):,}", total=f"{first.get('total', 0):,}")
            return "sampled", f
        return ("new" if first.get("op") == "create" and v not in ("doc_create", "make") else ""), f
    if v in ("text_append", "text_create"):
        p = s0.get("path", "")
        return "", {"name": fmt.name(p), "where": fmt.where(fmt._pm(p).dirname(p), rc.home)}
    if v in ("image_convert", "image_resize", "image_rotate"):
        paths = _paths_of(o, "path")
        return "", {"things": fmt.things(paths), "fmt": str(s0.get("fmt", "")).upper(),
                    "where": fmt.where(fmt._pm(paths[0]).dirname(paths[0]) if paths else "", rc.home)}
    if v == "pdf_merge":
        out = first.get("to") or s0.get("out", "")
        return "", {"count": len(s0.get("srcs") or []), "name": fmt.name(out),
                    "where": fmt.where(fmt._pm(out).dirname(out), rc.home)}
    if v == "pdf_split":
        return "", {"name": fmt.name(s0.get("path", "")), "count": first.get("count", 0),
                    "where": fmt.where(first.get("to", ""), rc.home)}
    if v == "duplicates":
        if not first.get("total_groups"):
            return "none", {"where": fmt.where(s0.get("path", ""), rc.home)}
        return "", {"groups": fmt.plural(first["total_groups"], "set"),
                    "extra": fmt.plural(first["extra"], "extra copy", "extra copies"), "size": fmt.size(first["bytes"]),
                    "where": fmt.where(s0.get("path", ""), rc.home)}
    if v == "apps_list":
        names = first.get("apps") or []
        return "", {"summary": f"You have {fmt.plural(len(names), 'app')}" + (", including " + ", ".join(names[:5])
                                                                            if names else "") + "."}
    if v in ("launch_app", "launch_app_elsewhere", "quit_app", "force_quit_app", "uninstall_app"):
        return "", {"app": first.get("app") or c.args.get("app", "")}
    if v == "open_with":
        return "", {"name": fmt.name(first.get("path", "")), "app": first.get("app", "")}
    if v in ("install", "uninstall_pkg"):
        return "", {"pkg": first.get("pkg", ""), "tool": first.get("tool", "")}
    if v == "upgrade":
        return "", {"what": first.get("what", ""), "tool": first.get("tool", "")}
    if v == "startup_list":
        items = first.get("items") or []
        return "", {"summary": (f"{fmt.plural(len(items), 'thing')} start{'s' if len(items) == 1 else ''} when you "
                                f"log in: " + ", ".join(i["name"] for i in items[:6]) + ".") if items
                    else "Nothing of yours starts when you log in."}
    if v == "startup_remove":
        return "", {"name": first.get("name", "")}
    if v == "default_app":
        return first.get("form", ""), {"ext": first.get("ext", ""), "app": first.get("app", "")}
    if v == "download":
        return "", {"name": first.get("name", ""), "size": fmt.size(first.get("bytes"))}
    if v == "caches_clear":
        return "", {"size": fmt.size(sum((x or {}).get("bytes", 0) for x in outs if isinstance(x, dict)))}
    if v == "empty_system_trash":
        return "", {"bin": "Trash" if rc.os_name == "mac" else "Recycle Bin", "size": fmt.size(first.get("bytes"))}
    if v == "memory":
        return "", {"summary": f"{fmt.size(first['used'])} of {fmt.size(first['total'])} memory in use "
                               f"({first['percent']:.0f}%); {fmt.size(first['available'])} free."}
    if v == "processes":
        rows = first.get("rows") or []
        top = ", ".join(f"{r['name']} ({fmt.size(r['memory'])})" for r in rows[:3])
        return "", {"summary": f"Using the most memory: {top}." if top else "Nothing's running that I can see."}
    if v == "system_info":
        return "", {"summary": f"{first['os']}, {first['cpus']} cores, {fmt.size(first['memory'])} memory."}
    if v == "battery":
        if not first:
            return "none", {}
        return "", {"percent": first["percent"], "state": "charging" if first["plugged"] else "on battery"}
    if v == "disk_free":
        return "", {"summary": f"{fmt.size(first['free'])} free of {fmt.size(first['total'])}."}
    if v == "disk_report":
        return "", {"summary": disk_line(first)}
    return "", {}


def _bytes(out) -> int:
    if not isinstance(out, dict):
        return 0
    a = out.get("after")
    return a[0] if isinstance(a, list) and a else 0


def _note(out: dict, rc: RunCtx) -> str:
    """What the user should know about how a change was kept (from what the platform reported)."""
    parts = []
    if out.get("op") == "live":
        if out.get("sampled"):
            parts.append(f"{out.get('total', 0):,} rows are too many to draw, so it shows {out.get('rows', 0):,} "
                         "spread across them.")
        if out.get("saved_as"):
            parts.append(f"A CSV can't keep that, so it's saved as {fmt.name(out['saved_as'])}; the CSV is unchanged.")
        elif out.get("saved") is False:
            key = "Ctrl+S" if rc.os_name == "win" else "Cmd+S"
            parts.append(f"You had unsaved changes, so I haven't saved: press {key} to keep it.")
    if out.get("copy_of"):
        parts.append(f"{fmt.name(out['copy_of'])} is unchanged.")
    return "".join(" " + p for p in parts)


def _did_to_sheet(out: dict, step: dict) -> str:
    what, span = out.get("what") or step.get("what", ""), out.get("range") or step.get("target", "")
    if what == "sort":
        return f"Sorted by {out.get('column', '')}, {out.get('order', '')},"
    if what == "set":
        shown = ", ".join(str(v) for v in step.get("values") or [])[:80]
        return f"Put {shown} in {span}"
    return {"fill": f"Filled {span}", "bold": f"Made {span} bold", "format": f"Formatted {span}"}.get(
        what, f"Changed {span}")


def fact(o: Outcome, rc: RunCtx) -> str:
    """The line for a command that worked; "" for one that didn't (no fact line without success)."""
    if not o.ok or o.cmd.verb == "cd":
        return ""
    if not o.steps and o.notes:
        return o.notes[0]
    if o.cmd.verb == "size":
        return size_line(o, rc)
    v = verb(o.cmd.verb)
    if v is not None and o.cmd.verb == "move" and len(o.steps) == 1 and o.steps[0].op == "rename":
        v = verb("rename")  # mv a.txt b.txt in one folder: a rename, said as one
    if v is None:
        return ""
    form, fields = fields_for(o, rc)
    if o.steps and o.steps[0].args.get("shown"):
        fields["app"] = o.steps[0].args["shown"]  # F100
    tpl = v.fact.get(form) or v.fact.get("", "")
    return _fill(tpl, fields) or GENERIC


SIZE_ROWS = 10


def _size_name(path: str, rc: RunCtx) -> str:
    p = str(path).rstrip("\\/")
    return "Your home folder" if rc.home and p == rc.home.rstrip("\\/") else fmt.name(p)


def size_line(o: Outcome, rc: RunCtx) -> str:
    """F102: how much each folder or file takes on disk, biggest first (at most SIZE_ROWS); "at least" for one a
    time limit or Stop cut short; a disk's root says its free space instead."""
    parts, rows = [], []
    for s, x in zip(o.steps, o.outs):
        if not isinstance(x, dict):
            continue
        if s.op == "disk_free":
            parts.append(f"{fmt.size(x.get('free'))} free of {fmt.size(x.get('total'))}.")
        elif s.op == "size":
            rows.append((_size_name(s.args.get("path", ""), rc), int(x.get("bytes") or 0), bool(x.get("partial"))))
    if len(rows) > 1:
        rows.sort(key=lambda r: (-r[1], r[0].lower()))
    for name, n, cut in rows[:SIZE_ROWS]:
        parts.append(f"{name} uses {'at least ' if cut else ''}{fmt.size(n)}.")
    if len(rows) > SIZE_ROWS:
        parts.append(f"And {len(rows) - SIZE_ROWS} more.")
    return " ".join(parts) or GENERIC


def disk_line(out: dict) -> str:
    """P5, F102: free space, then the biggest folders in home (top 10), from what disk_report counted."""
    line = f"{fmt.size(out.get('free'))} free of {fmt.size(out.get('total'))}."
    rows = out.get("folders") or []
    if rows:
        line += " Biggest folders in your home: " + ", ".join(
            f"{r['name']} {'at least ' if r.get('partial') else ''}{fmt.size(r['bytes'])}" for r in rows) + "."
    if out.get("partial") and out.get("counted", 0) < out.get("of", 0):
        line += f" I counted {out.get('counted', 0)} of {out.get('of', 0)} folders before stopping."
    return line


def scan_title(o: Outcome) -> str:
    """F102: the progress card's heading for a long read."""
    ops = {s.op for s in o.steps}
    if "disk_report" in ops:
        return "Looking at your disk"
    if "size" in ops:
        return "Counting sizes"
    return "Looking through your files"


def progress_title(step) -> str:
    """The progress card's heading for a long step (F84), from code only."""
    a = step.args
    if step.op == "download":
        return f"Downloading {a.get('name') or 'a file'}"
    if step.op == "install":
        return f"Installing {a.get('pkg', '')}"
    if step.op == "uninstall_pkg":
        return f"Uninstalling {a.get('pkg', '')}"
    if step.op == "speed_test":
        return "Testing your internet speed"
    if step.op == "upgrade":
        return "Updating " + (", ".join(a.get("pkgs") or []) or "your apps")
    return "Scanning your computer"


def card(o: Outcome, rc: RunCtx) -> str:
    """The confirm card's line for an ask-first command (or a plan line for a change), from code only."""
    c, v = o.cmd, verb(o.cmd.verb)
    if v is None or not v.card:
        return ""
    s0 = o.steps[0].args if o.steps else {}
    f: dict = dict(c.args)
    f = {k: val for k, val in f.items() if isinstance(val, (str, int, float))}
    paths = [s.args.get("path") or s.args.get("src") for s in o.steps if s.args.get("path") or s.args.get("src")]
    f.setdefault("things", fmt.things(paths) if paths else "")
    if paths:
        f.setdefault("name", fmt.name(paths[0]))
    if c.verb in ("open_risky",):
        f["name"] = fmt.name(s0.get("path", ""))
    if c.verb.startswith("automation_"):
        f.update({k: s0[k] for k in ("plain", "title", "question") if k in s0})
    if c.verb == "backup_now":
        f["what"] = s0.get("what", "")
    if c.verb == "screenshot":
        f["target"] = "the front window" if s0.get("target") == "window" else "your screen"
        f["where"] = fmt.name(os.path.dirname(s0.get("path", ""))) or "Desktop"
    if c.verb == "print_file":
        f["printer"] = s0.get("printer", "")
        f["pages"] = f" ({fmt.plural(s0['pages'], 'page')})" if s0.get("pages") else ""
    if s0.get("shown"):
        f["app"] = s0["shown"]
    if "apps" in s0:
        names = s0["apps"]
        more = f" and {len(names) - 8} more" if names and len(names) > 8 else ""
        f["open"] = "" if names is None else " No other apps are open." if not names \
            else f" Open: {', '.join(names[:8])}{more}."
    elif c.verb in ("sleep", "restart", "shut_down", "sign_out"):
        f["open"] = ""
    if c.verb == "download":
        f["size"] = f" ({fmt.size(s0['bytes'])})" if s0.get("bytes") else ""
    if "dst" in s0:
        f["where"] = fmt.where(s0["dst"], rc.home)
    elif paths and "where" not in f:
        f["where"] = fmt.where(fmt._pm(paths[0]).dirname(paths[0]), rc.home)
    if c.verb in ("caches_clear", "dev_junk", "empty_oculiz_trash", "empty_system_trash"):
        f["size"] = fmt.size(sum(_size_of(p) for p in paths)) if paths else f.get("size", "")
    if c.verb == "empty_oculiz_trash":
        from . import trash

        t = trash.summary()
        f["size"], f["things"] = fmt.size(t["bytes"]), fmt.plural(t["files"], "file")
    if c.verb == "rename" and len(o.steps) == 1:
        f["old"], f["new"] = fmt.name(s0["src"]), s0["new_name"]
    if c.verb == "pdf_merge":
        f["name"], f["things"] = fmt.name(s0.get("out", "")), fmt.things(s0.get("srcs") or [])
        f["where"] = fmt.where(fmt._pm(s0.get("out", "")).dirname(s0.get("out", "")), rc.home)
    if c.verb == "image_convert":
        f["fmt"] = str(c.args.get("fmt", "")).upper()
    if c.verb in ("make_folder", "touch", "zip", "unzip"):
        target = s0.get("path") or s0.get("out") or ""
        f["name"] = fmt.name(target)
        f["where"] = fmt.where(fmt._pm(target).dirname(target), rc.home)
    if c.verb == "startup_remove":
        f["extra"] = " This may stop that app's background updater." if rc.os_name == "mac" else ""
    if c.verb == "launch_app_elsewhere" and "path" in s0:
        f["where"] = fmt.where(fmt._pm(s0["path"]).dirname(s0["path"]), rc.home)
    if c.verb == "empty_system_trash":
        f["size"], f["things"] = fmt.size(s0.get("bytes")), fmt.plural(s0.get("items", 0), "item")
    if c.verb == "caches_clear":
        f["where"] = str(c.args.get("where") or "caches")
        f["size"] = fmt.size(sum(_size_of(p) for p in s0.get("paths") or []))
    f.setdefault("bin", "Trash" if rc.os_name == "mac" else "Recycle Bin")
    f.setdefault("extra", "")
    return _fill(v.card, f) or _fill(v.card, {**f, **{k: "" for k in _fields(v.card) if k not in f}})


def _fields(t: str) -> set[str]:
    return {x for _, x, _, _ in string.Formatter().parse(t) if x}


def _size_of(p: str) -> int:
    import os

    try:
        if os.path.isdir(p) and not os.path.islink(p):
            from .run import _tree_size

            return _tree_size(p)
        return os.lstat(p).st_size
    except OSError:
        return 0


def details(rnd: Round) -> list[str]:
    """Show details: the command lines exactly as written, one a line."""
    return [ln for ln in (rnd.raw or "").splitlines() if ln.strip()]


def gate_notes(rnd: Round, outcomes: list[Outcome]) -> list[str]:
    """The model's notes show only when every command in the round worked."""
    if rnd.refused or any(not o.ok for o in outcomes):
        return []
    return list(rnd.notes)


def refusal_line(c: Command) -> str:
    return c.reason
