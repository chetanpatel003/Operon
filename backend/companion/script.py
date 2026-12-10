"""The line protocol the model answers in, and its parser.

The model streams back one command per line:

    say("That's the Export button, top right.")
    ring(1104, 18, 92, 34, "Export")
    next(["Export as PDF", "What does Share do?"])

`say` lines are spoken; every mark after a say belongs to that line and is
drawn while it's being heard. Coordinates are in the screenshot's own pixel
space (top-left origin) and are mapped back to the real screen later.

This is *parsed*, never executed: each line goes through Python's `ast` as a
single call to a known name with literal arguments only. Anything else is
dropped — except plain prose, which a weaker model sometimes writes instead
of say(...), and which is kept as speech so the user still gets an answer.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

MAX_LABEL = 40
MAX_SAY = 400
MAX_NEXT = 3

# name -> (positional parameter names, required count)
SIGNATURES: dict[str, tuple[tuple[str, ...], int]] = {
    "say": (("text",), 1),
    "point": (("x", "y", "label"), 2),
    "ring": (("x", "y", "w", "h", "label"), 4),
    "box": (("x", "y", "w", "h", "label"), 4),
    "arrow": (("x1", "y1", "x2", "y2", "label"), 4),
    "num": (("x", "y", "n"), 3),
    "underline": (("x", "y", "w"), 3),
    "note": (("x", "y", "text"), 3),
    "card": (("title", "lines", "x", "y"), 2),
    "target": (("x", "y", "w", "h", "label"), 4),
    "wait_for_user": (("label",), 0),
    "step": (("n", "total"), 1),
    "plan": (("steps",), 1),
    "next": (("items",), 1),
    "done": ((), 0),
    "handoff": (("task", "title"), 1),
    "copy": (("text",), 1),
    "open_url": (("url",), 1),
    "title": (("text",), 1),
    "need_screen": (("reason",), 0),
    "need_files": (("what",), 0),   # phase 8 (F79): Query and Look hand the request to Files
}

# Marks the overlay draws, as opposed to control commands.
MARKS = {"point", "ring", "box", "arrow", "num", "underline", "note", "card", "target"}

_CALL_START = re.compile(r"^\s*([a-z_]+)\s*\(")
# A control from the CONTROLS list, by its number: ring(#12, "Export").
_REF = re.compile(r"(?<![\w\"'])#\s*(\d{1,4})\b")
_REF_ARG = re.compile(r"^__c(\d+)$")
# Marks that can take a control reference instead of coordinates.
_REFABLE = {"ring", "box", "target", "point", "underline", "num"}
_FENCE = re.compile(r"^\s*```")
_JS_LITERALS = {"true": "True", "false": "False", "null": "None"}


@dataclass
class Command:
    cmd: str
    args: dict = field(default_factory=dict)
    # The numbers exactly as the model wrote them (before any clamping or snapping). Numbers only, for the trace.
    raw: list | None = None

    def to_dict(self) -> dict:
        return {"cmd": self.cmd, **self.args}


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("not a number")
    return float(v)


def _text(v, limit: int) -> str:
    if v is None:
        return ""
    s = str(v).replace("\n", " ").strip()
    return s[:limit]


def _jsish_to_py(src: str) -> str:
    """true/false/null outside of strings -> Python literals (models trained
    on JS sometimes slip into it)."""
    out, i, quote = [], 0, None
    while i < len(src):
        ch = src[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(src):
                out.append(src[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            i += 1
            continue
        m = re.match(r"(true|false|null)\b", src[i:])
        if m and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] == "_")):
            out.append(_JS_LITERALS[m.group(1)])
            i += len(m.group(1))
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _refs_to_tokens(src: str) -> str:
    """#12 outside of strings -> "__c12"."""
    out, i, quote = [], 0, None
    while i < len(src):
        ch = src[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(src):
                out.append(src[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            i += 1
            continue
        m = _REF.match(src, i)
        if m:
            out.append(f'"__c{m.group(1)}"')
            i = m.end()
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse_call(line: str) -> tuple[str, list, dict] | None:
    """`name(arg, ..., key=value)` with literal args only -> (name, args, kwargs)."""
    src = line.strip().rstrip(";").strip()
    if not _CALL_START.match(src):
        return None
    if "#" in src:
        src = _refs_to_tokens(src)
    try:
        node = ast.parse(_jsish_to_py(src), mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return None
    try:
        args = [ast.literal_eval(a) for a in node.args]
        kwargs = {k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg}
    except (ValueError, SyntaxError, TypeError):
        return None
    return node.func.id, args, kwargs


class Canvas:
    """Clamps and normalises geometry to the screenshot, and knows the
    numbered controls (CONTROLS list) so marks can point at them by id."""

    def __init__(self, w: int, h: int, controls: list[dict] | None = None) -> None:
        self.w, self.h = w, h
        self.controls = {int(c["id"]): c for c in (controls or []) if c.get("id") is not None}

    def x(self, v) -> float:
        return round(min(max(_num(v), 0.0), float(self.w)), 1)

    def y(self, v) -> float:
        return round(min(max(_num(v), 0.0), float(self.h)), 1)

    def outside(self, cx, cy) -> bool:
        """A spot that isn't on the screenshot: the model's numbers are wrong (or in another scale)."""
        return not (0 <= _num(cx) <= self.w and 0 <= _num(cy) <= self.h)

    def rect(self, x, y, w, h, min_size: float = 6.0) -> tuple[float, float, float, float]:
        x, y, w, h = _num(x), _num(y), _num(w), _num(h)
        if w < 0:
            x, w = x + w, -w
        if h < 0:
            y, h = y + h, -h
        w, h = max(w, min_size), max(h, min_size)
        x = min(max(x, 0.0), self.w - min_size)
        y = min(max(y, 0.0), self.h - min_size)
        w = min(w, self.w - x)
        h = min(h, self.h - y)
        return round(x, 1), round(y, 1), round(w, 1), round(h, 1)


def build(name: str, args: list, kwargs: dict, canvas: Canvas) -> Command | None:
    """Validate one parsed call into a Command, or None if it's not usable."""
    sig = SIGNATURES.get(name)
    if sig is None:
        return None
    if name in _REFABLE and args and isinstance(args[0], str) and _REF_ARG.match(args[0]):
        return _build_ref(name, args, kwargs, canvas)
    if name in ("ring", "target", "box") and len(args) >= 2 and all(
            isinstance(a, (int, float)) and not isinstance(a, bool) for a in args[:2]) and (
            len(args) == 2 or isinstance(args[2], str)):
        # Two coordinates and a label: a spot, to be matched to the control there.
        label = args[2] if len(args) > 2 else kwargs.get("label")
        try:
            x, y = canvas.x(args[0]), canvas.y(args[1])
        except ValueError:
            return None
        cmd = Command(name, {"x": x - 12, "y": y - 12, "w": 24.0, "h": 24.0, "label": _text(label, MAX_LABEL), "spot": True},
                      raw=[args[0], args[1]])
        if canvas.outside(args[0], args[1]):
            cmd.args["offscreen"] = True
        return resolve(cmd, canvas)
    params, required = sig
    if len(args) > len(params):
        args = args[: len(params)]
    values = dict(zip(params, args))
    for k, v in kwargs.items():
        if k in params:
            values[k] = v
    if any(p not in values for p in params[:required]):
        return None
    try:
        if name == "say":
            text = _text(values["text"], MAX_SAY)
            return Command("say", {"text": text}) if text else None
        if name == "point":
            cmd = Command("point", {"x": canvas.x(values["x"]), "y": canvas.y(values["y"]),
                                    "label": _text(values.get("label"), MAX_LABEL)}, raw=[values["x"], values["y"]])
            if canvas.outside(values["x"], values["y"]):
                cmd.args["offscreen"] = True
            return resolve(cmd, canvas)
        if name in ("ring", "box", "target"):
            x, y, w, h = canvas.rect(values["x"], values["y"], values["w"], values["h"])
            cmd = Command(name, {"x": x, "y": y, "w": w, "h": h, "label": _text(values.get("label"), MAX_LABEL)},
                          raw=[values["x"], values["y"], values["w"], values["h"]])
            if canvas.outside(_num(values["x"]) + _num(values["w"]) / 2, _num(values["y"]) + _num(values["h"]) / 2):
                cmd.args["offscreen"] = True
            return resolve(cmd, canvas)
        if name == "arrow":
            return Command("arrow", {
                "x1": canvas.x(values["x1"]), "y1": canvas.y(values["y1"]),
                "x2": canvas.x(values["x2"]), "y2": canvas.y(values["y2"]),
                "label": _text(values.get("label"), MAX_LABEL),
            })
        if name == "num":
            n = int(_num(values["n"]))
            return Command("num", {"x": canvas.x(values["x"]), "y": canvas.y(values["y"]), "n": max(0, min(n, 99))})
        if name == "underline":
            x, y = canvas.x(values["x"]), canvas.y(values["y"])
            return Command("underline", {"x": x, "y": y, "w": round(min(max(_num(values["w"]), 4.0), canvas.w - x), 1)})
        if name == "note":
            text = _text(values["text"], 80)
            return Command("note", {"x": canvas.x(values["x"]), "y": canvas.y(values["y"]), "text": text}) if text else None
        if name == "card":
            lines = values["lines"]
            if isinstance(lines, str):
                lines = [lines]
            if not isinstance(lines, (list, tuple)):
                return None
            lines = [_text(line, 120) for line in lines if _text(line, 120)][:8]
            args_out = {"title": _text(values["title"], 60), "lines": lines}
            if values.get("x") is not None and values.get("y") is not None:
                args_out["x"], args_out["y"] = canvas.x(values["x"]), canvas.y(values["y"])
            return Command("card", args_out) if (args_out["title"] or lines) else None
        if name == "wait_for_user":
            return Command("wait_for_user", {"label": _text(values.get("label"), 60)})
        if name == "plan":
            from . import guide_advance

            clean, meta = guide_advance.normalize(values["steps"])  # F120: a step may be a string or an object
            if not clean:
                return None
            args_out = {"steps": clean}
            if any(meta):
                args_out["meta"] = meta
            return Command("plan", args_out)
        if name == "step":
            n = int(_num(values["n"]))
            total = values.get("total")
            total = int(_num(total)) if total is not None else None
            return Command("step", {"n": max(1, n), "total": total if total and total >= n else None})
        if name == "next":
            items = values["items"]
            if isinstance(items, str):
                items = [items]
            if not isinstance(items, (list, tuple)):
                return None
            clean = []
            for it in items:
                # Accept ["label", "what to ask"] pairs too.
                if isinstance(it, (list, tuple)) and it:
                    it = it[0]
                t = _text(it, 70)
                if t:
                    clean.append(t)
            return Command("next", {"items": clean[:MAX_NEXT]}) if clean else None
        if name == "done":
            return Command("done", {})
        if name == "handoff":
            task = _text(values["task"], 2000)
            return Command("handoff", {"task": task, "title": _text(values.get("title"), 60)}) if task else None
        if name == "copy":
            text = str(values["text"])[:8000]
            return Command("copy", {"text": text}) if text.strip() else None
        if name == "open_url":
            url = _text(values["url"], 2000)
            # A web page, or a mailto: draft (it opens the mail app; never sends). The gate checks both.
            return Command("open_url", {"url": url}) if re.match(r"^(?:https?://|mailto:)", url, re.I) else None
        if name == "title":
            t = _text(values["text"], 80)
            return Command("title", {"text": t}) if t else None
        if name == "need_screen":
            return Command("need_screen", {"reason": _text(values.get("reason"), 120)})
        if name == "need_files":
            return Command("need_files", {"what": _text(values.get("what"), 120)})
    except (ValueError, TypeError, KeyError):
        return None
    return None


_WORDS = re.compile(r"[a-z0-9]+")


def _words(t: str) -> set[str]:
    return {w for w in _WORDS.findall((t or "").lower()) if w not in {"the", "a", "an", "button", "icon", "here", "click", "this"}}


def name_score(label: str, name: str) -> float:
    """How well a mark's label names a control: 2.0 the same words, else the share of words they have."""
    want, have = _words(label), _words(name)
    if not want or not have:
        return 0.0
    if (name or "").strip().lower() == (label or "").strip().lower():
        return 2.0
    return len(want & have) / max(len(want), len(have))


# Words that say what KIND of thing it is ("text box", "email field"), not what it is called.
_KIND_WORDS = {"text", "box", "field", "input", "textbox", "bar", "checkbox", "check", "dropdown", "drop", "down",
               "menu", "link", "tab", "toggle", "switch", "slider", "list", "area", "cell", "row", "column"}


def names_agree(label: str, name: str) -> bool | None:
    """Whether a label and a control's name can be the same thing. None when either says nothing to compare
    (an unnamed control, or a label like "here" or "text box")."""
    want, have = _words(label) - _KIND_WORDS, _words(name)
    if not want or not have:
        return None
    return want <= have or have <= want or len(want & have) / len(want | have) >= 0.5


def _centre_distance(c: dict, point) -> float:
    x, y, w, h = c["rect"]
    return ((x + w / 2 - point[0]) ** 2 + (y + h / 2 - point[1]) ** 2) ** 0.5


def _contains_point(c: dict, point, slack: float = 8) -> bool:
    x, y, w, h = c["rect"]
    return x - slack <= point[0] <= x + w + slack and y - slack <= point[1] <= y + h + slack


# A name match is taken when one candidate is clearly nearer the model's spot than the next.
CLEARLY_NEARER = 0.5


def match_control(label: str, controls: dict, near: tuple[float, float] | None = None) -> dict | None:
    """The control a mark's label names ("Settings" -> the Settings button). Several that fit as well are
    decided by the model's spot only when it is on one of them or clearly nearer one; otherwise None:
    ringing one of two "Save" buttons on a coin toss is worse than not claiming either."""
    if not _words(label) or not controls:
        return None
    scored = [(name_score(label, c.get("name", "")), c) for c in controls.values()]
    scored = [(sc, c) for sc, c in scored if sc >= 0.5]
    if not scored:
        return None
    best = max(sc for sc, _ in scored)
    cands = [c for sc, c in scored if sc >= best - 0.001]
    if best < 0.999:
        # The label says more or less than the name ("Export Pdf" for a button called "Export"): that may be
        # another thing altogether, so it only counts where the model is actually pointing.
        cands = [c for c in cands if near is not None and _contains_point(c, near, slack=24)]
        if not cands:
            return None
    cands = [c for c in cands if c.get("enabled", True)] or cands
    unique: list[dict] = []
    for c in cands:  # the same control listed twice (a split button's two halves share one box)
        if not any(_iou(c["rect"], u["rect"]) >= 0.8 for u in unique):
            unique.append(c)
    if len(unique) == 1:
        return unique[0]
    if near is None:
        return None
    on = [c for c in unique if _contains_point(c, near)]
    if len(on) == 1:
        return on[0]
    a, b = sorted(on or unique, key=lambda c: _centre_distance(c, near))[:2]
    return a if _centre_distance(a, near) < CLEARLY_NEARER * _centre_distance(b, near) else None


def twins(label: str, controls: list[dict]) -> list[dict]:
    """The two or three different controls that are all called exactly what the label says, in reading order.
    Nothing can tell which was meant, so the user is shown each one by number. Empty for any other count."""
    found: list[dict] = []
    for c in controls:
        if name_score(label, c.get("name", "")) < 0.999 or not c.get("enabled", True):
            continue
        if not any(_iou(c["rect"], u["rect"]) >= 0.5 for u in found):
            found.append(c)
    if not 2 <= len(found) <= 3:
        return []
    return sorted(found, key=lambda c: (c["rect"][1], c["rect"][0]))


def control_at(x: float, y: float, controls: dict, slack: float = 8) -> dict | None:
    """The smallest listed control containing the point (with a little slack)."""
    hits = [c for c in controls.values()
            if c["rect"][0] - slack <= x <= c["rect"][0] + c["rect"][2] + slack
            and c["rect"][1] - slack <= y <= c["rect"][1] + c["rect"][3] + slack]
    return min(hits, key=lambda c: c["rect"][2] * c["rect"][3]) if hits else None


def resolve(cmd: Command, canvas: Canvas) -> Command | None:
    """Pin a coordinate mark onto a real control when we can tell which one: by its label first (weaker models
    guess positions badly but name things right), then by what's under the spot, as long as the names don't
    say it's something else. What can't be pinned keeps source "guess" and is drawn as one ("none" when its
    numbers weren't on the screen at all)."""
    a = cmd.args
    if cmd.cmd not in ("ring", "target", "box", "point") or not canvas.controls or a.get("snapped"):
        return _unpinned(cmd)
    if cmd.cmd == "point":
        cx, cy = a["x"], a["y"]
    else:
        cx, cy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    near = None if a.get("offscreen") else (cx, cy)
    c = match_control(a.get("label", ""), canvas.controls, near)
    if c is None and near is not None and (a.get("spot") or cmd.cmd != "box"):
        c = control_at(cx, cy, canvas.controls)
        if c is not None and names_agree(a.get("label", ""), c.get("name", "")) is False:
            # Something else is under the spot. Only an almost identical box says the model meant it anyway.
            if cmd.cmd == "point" or a.get("spot") or _iou((a["x"], a["y"], a["w"], a["h"]), c["rect"]) < 0.8:
                c = None
        if c is not None and cmd.cmd == "ring" and not a.get("spot"):
            # A drawn ring much bigger than the control under its centre is
            # about something else (an area): leave it alone.
            x, y, w, h = c["rect"]
            if a["w"] * a["h"] > 9 * max(1.0, w * h):
                c = None
    if c is None:
        return _unpinned(cmd)
    x, y, w, h = (float(v) for v in c["rect"])
    if cmd.cmd == "point":
        return Command("point", {"x": round(x + w / 2, 1), "y": round(y + h / 2, 1), "label": a.get("label", ""),
                                 "source": "control"}, raw=cmd.raw)
    return Command(cmd.cmd, {"x": x, "y": y, "w": w, "h": h, "label": a.get("label") or c.get("name", ""),
                             "control": c.get("id"), "snapped": True, "source": "control"}, raw=cmd.raw)


def _unpinned(cmd: Command) -> Command | None:
    """A mark nothing here could confirm. The last gate (session._snap) may still confirm it by asking the
    screen; what it can't, it labels "guess" ("none" when its numbers weren't on the screen at all)."""
    return _spot_fallback(cmd) if cmd.args.get("spot") else cmd


def _iou(a, b) -> float:
    from .platform.shared import iou

    return iou(tuple(a), tuple(b))


def _spot_fallback(cmd: Command) -> Command:
    a = cmd.args
    if cmd.cmd == "target":
        return Command("target", {k: v for k, v in a.items() if k != "spot"}, raw=cmd.raw)
    out = {"x": round(a["x"] + a["w"] / 2, 1), "y": round(a["y"] + a["h"] / 2, 1), "label": a.get("label", "")}
    if a.get("offscreen"):
        out["offscreen"] = True
    return Command("point", out, raw=cmd.raw)


def _build_ref(name: str, args: list, kwargs: dict, canvas: Canvas) -> Command | None:
    """ring(#12, "label") etc.: the exact box of control 12."""
    c = canvas.controls.get(int(_REF_ARG.match(args[0]).group(1)))
    if c is None:
        return None
    x, y, w, h = (float(v) for v in c["rect"])
    x, y, w, h = canvas.rect(x, y, w, h, min_size=4.0)
    rest = [a for a in args[1:] if isinstance(a, (str, int, float))]
    label = kwargs.get("label")
    if label is None:
        label = next((a for a in rest if isinstance(a, str)), None)
    label = _text(label if label is not None else c.get("name"), MAX_LABEL)
    if name in ("ring", "box", "target"):
        return Command(name, {"x": x, "y": y, "w": w, "h": h, "label": label, "control": c.get("id"), "snapped": True,
                              "source": "control"})
    if name == "point":
        return Command("point", {"x": round(x + w / 2, 1), "y": round(y + h / 2, 1), "label": label, "source": "control"})
    if name == "underline":
        return Command("underline", {"x": x, "y": round(y + h, 1), "w": w})
    if name == "num":
        n = next((a for a in rest if isinstance(a, (int, float)) and not isinstance(a, bool)), kwargs.get("n", 1))
        try:
            n = int(n)
        except (TypeError, ValueError):
            n = 1
        return Command("num", {"x": round(x, 1), "y": round(y, 1), "n": max(0, min(n, 99))})
    return None


_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def _balanced(text: str) -> bool:
    """Whether all ( [ { outside string literals are closed."""
    depth = 0
    quote = ""
    esc = False
    for ch in text:
        if quote:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
    return depth <= 0 and not quote


_JOIN = re.compile(r"^\s*(?:;|,|then|and then|&&)?\s*$", re.I)


def split_calls(line: str) -> list[str] | None:
    """F48: several commands on one line, joined by "then", ";" or spaces
    (`target(#12, "Email") then wait_for_user("Type it")`) -> each call's
    text. None unless the line is only calls and those joiners: anything
    else between them (prose, code) keeps the line whole, so it's dropped."""
    calls, depth, quote, esc, start, i = [], 0, "", False, None, 0
    gap_from = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "([{":
            if depth == 0 and ch == "(":
                m = re.search(r"[a-z_]+\s*$", line[gap_from:i])
                if m is None:
                    return None
                name_at = gap_from + m.start()
                if not _JOIN.match(line[gap_from:name_at]):
                    return None
                start = name_at
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                return None
            if depth == 0 and ch == ")" and start is not None:
                calls.append(line[start:i + 1])
                start, gap_from = None, i + 1
        i += 1
    if depth or quote or not calls or not _JOIN.match(line[gap_from:]):
        return None
    return calls if len(calls) > 1 else None


def prose_to_say(line: str) -> list[Command]:
    """A line of plain prose -> say() commands, one per sentence. Markdown
    decoration (bullets, bold, headings) is stripped since it's spoken."""
    text = re.sub(r"^\s*(?:[-*•]|\d+[.)]|#+)\s*", "", line)
    text = re.sub(r"[*_`]{1,3}", "", text).strip()
    if not text or len(text) < 2:
        return []
    return [Command("say", {"text": s.strip()[:MAX_SAY]}) for s in _SENTENCE.split(text) if s.strip()]


class ScriptParser:
    """Feed streamed model text; get Commands as each line completes."""

    def __init__(self, w: int, h: int, controls: list[dict] | None = None) -> None:
        self.canvas = Canvas(w, h, controls)
        self._buf = ""
        self._in_fence = False
        self._pending = ""  # a command split over several lines, e.g. next([ ... ])
        self.dropped: list[str] = []

    def feed(self, chunk: str) -> list[Command]:
        self._buf += chunk
        out: list[Command] = []
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            out.extend(self._line(line))
        return out

    def close(self) -> list[Command]:
        rest, self._buf = self._buf, ""
        out = self._line(rest) if rest.strip() else []
        if self._pending:
            pending, self._pending = self._pending, ""
            self.dropped.append(pending[:200])
        return out

    def _line(self, line: str) -> list[Command]:
        if _FENCE.match(line):
            self._in_fence = not self._in_fence
            return []
        stripped = line.strip()
        # A command written over several lines: collect it until its brackets close.
        if self._pending:
            self._pending += " " + stripped
            if _balanced(self._pending) or len(self._pending) > 2000:
                stripped, self._pending = self._pending, ""
            else:
                return []
        elif _CALL_START.match(stripped) and not _balanced(stripped):
            self._pending = stripped
            return []
        # Stray punctuation ("])", "}", ",") is never speech.
        if stripped and not re.search(r"[A-Za-z0-9]", stripped):
            return []
        if not stripped or stripped.startswith(("#", "//")) and not _CALL_START.match(stripped):
            return []
        parsed = parse_call(stripped)
        if parsed:
            cmd = build(*parsed, self.canvas)
            if cmd is None:
                self.dropped.append(stripped[:200])
                return []
            return [cmd]
        parts = split_calls(stripped) if _CALL_START.match(stripped) else None
        if parts:
            cmds = [build(*pc, self.canvas) if (pc := parse_call(p)) else None for p in parts]
            if all(c is not None for c in cmds):
                return cmds  # F48: every command on the line, in order
        if _CALL_START.match(stripped):
            # Looked like a command but didn't parse (unknown name, bad args,
            # an expression) — never speak code out loud.
            self.dropped.append(stripped[:200])
            return []
        return prose_to_say(stripped)
