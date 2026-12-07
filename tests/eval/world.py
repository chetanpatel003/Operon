"""The eval's world: a recorded snapshot that changes as the simulated user
(or "Do it for me") acts. Each task step names the control(s) it expects
and the effects a click on it has; the screens after the first are the
recording with those effects applied (synthetic, said so in the report).

Effects (each a dict with "op"):
  select   {name, group: [names]}  state "selected" on name, off the others in group
  check    {name, on}               state "checked" on or off
  value    {name, value, kind?, rect?}  the control's value
  menu     {under, items: [names]}  menu items appear below the control `under`
  close_menu                         the open menu's items go away
  add      {controls: [...]}        controls appear (in the windows `under`'s window, or the first)
  remove   {names: [...]}           controls with those names go away (every window)
  drop_window {title}               the window goes away (a sheet closing)
  focus    {name}                   keyboard focus on the control
"""

from __future__ import annotations

import base64
import copy
import io
from pathlib import Path

MENU_ROW = 22


def _match(c: dict, want: dict) -> bool:
    if want.get("name") is not None and (c.get("name") or "") != want["name"]:
        return False
    if want.get("kind") and c.get("kind") != want["kind"]:
        return False
    if want.get("rect") and list(c.get("rect") or []) != list(want["rect"]):
        return False
    return True


class World:
    def __init__(self, snap: dict) -> None:
        self.snap = copy.deepcopy(snap)
        self.clicks = 0

    # -- reading -----------------------------------------------------------------
    def lists(self):
        """Every control list (each window's answers) in the snapshot."""
        for answers in (self.snap.get("elements") or {}).values():
            for a in answers:
                yield a

    def find(self, want: dict) -> dict | None:
        for a in self.lists():
            for c in a:
                if _match(c, want):
                    return c
        return None

    def all(self, want: dict) -> list[dict]:
        return [c for a in self.lists() for c in a if _match(c, want)]

    def holds(self, cond: dict) -> bool:
        """One final-state condition: {name, kind?, state?, not_state?, value?, absent?}."""
        found = self.all(cond)
        if cond.get("absent"):
            return not found
        if not found:
            return False
        c = found[0]
        if cond.get("state") and cond["state"] not in (c.get("state") or []):
            return False
        if cond.get("not_state") and cond["not_state"] in (c.get("state") or []):
            return False
        if "value" in cond and (c.get("value") or "") != cond["value"]:
            return False
        return True

    # -- acting ------------------------------------------------------------------
    def apply(self, effects: list[dict]) -> None:
        for e in effects or []:
            getattr(self, "_" + e["op"])(e)

    def _each(self, name: str, **kw):
        want = {"name": name, **{k: v for k, v in kw.items() if v}}
        return self.all(want)

    def _select(self, e):
        for other in e.get("group") or []:
            for c in self._each(other):
                c["state"] = [s for s in (c.get("state") or []) if s != "selected"]
        for c in self._each(e["name"], kind=e.get("kind")):
            c["state"] = sorted(set(c.get("state") or []) | {"selected"})

    def _check(self, e):
        for c in self._each(e["name"], kind=e.get("kind")):
            st = set(c.get("state") or [])
            st = st | {"checked"} if e.get("on", True) else st - {"checked"}
            c["state"] = sorted(st)

    def _value(self, e):
        for c in self.all({"name": e["name"], "kind": e.get("kind"), "rect": e.get("rect")}):
            c["value"] = e["value"]

    def _menu(self, e):
        """A menu opens below `under` (kind optional). `keep`: a submenu, opened
        beside its item with the parent menu still open."""
        if not e.get("keep"):
            self._close_menu({})
        for a in self.lists():
            under = next((c for c in a if _match(c, {"name": e["under"], "kind": e.get("kind")})), None)
            if under is None:
                continue
            x, y, w, h = under["rect"]
            x0, y0 = (x + w, y) if e.get("keep") else (x, y + h)
            # As a real snapshot shows an open menu: its items are in the open menu ("popup"),
            # and a pop-up that was "closed" is "expanded" now (bf-submit: the model was told
            # the size box was still closed, so it rang the box again).
            st = list(under.get("state") or [])
            if "closed" in st:
                under["state"] = [("expanded" if x == "closed" else x) for x in st]
                under["_was_closed"] = True
            for i, name in enumerate(e["items"]):
                a.append({"kind": "menuitem", "name": name, "rect": [x0, y0 + MENU_ROW * i, 240, MENU_ROW],
                          "enabled": True, "popup": True, "_menu": True})

    def _close_menu(self, e):
        for a in self.lists():
            a[:] = [c for c in a if not c.get("_menu")]
            for c in a:
                if c.pop("_was_closed", False):
                    c["state"] = [("closed" if x == "expanded" else x) for x in (c.get("state") or [])]

    def _add(self, e):
        target = None
        if e.get("under"):
            target = next((a for a in self.lists() if any(_match(c, {"name": e["under"]}) for c in a)), None)
        target = target if target is not None else next(self.lists())
        for c in e["controls"]:
            target.append({"enabled": True, **copy.deepcopy(c)})

    def _remove(self, e):
        names = set(e["names"])
        for a in self.lists():
            a[:] = [c for c in a if (c.get("name") or "") not in names]

    def _drop_window(self, e):
        keep = [w for w in self.snap.get("app_windows") or [] if w.get("title") != e["title"]]
        gone = {str(w.get("hwnd")) for w in self.snap.get("app_windows") or [] if w.get("title") == e["title"]}
        self.snap["app_windows"] = keep
        for k in gone:
            self.snap["elements"].pop(k, None)
        under = self.snap.get("under") or {}
        if str(under.get("hwnd")) in gone and keep:
            self.snap["under"] = dict(keep[0])

    def _focus(self, e):
        c = self.find({"name": e["name"], "kind": e.get("kind")})
        self.snap["focused"] = {"rect": list(c["rect"]), "kind": c.get("kind", ""), "name": c.get("name", "")} if c else None

    def at(self, x: float, y: float) -> dict | None:
        """The smallest control at a point (logical)."""
        best = None
        for a in self.lists():
            for c in a:
                cx, cy, cw, ch = c["rect"]
                if cx <= x < cx + cw and cy <= y < cy + ch and (best is None or cw * ch < best["rect"][2] * best["rect"][3]):
                    best = c
        return best

    # -- a screenshot for live mode -------------------------------------------------
    def render(self) -> str:
        """The screen drawn from the controls (boxes and labels), base64 PNG at
        the recording's screenshot size (JPEG, like the app's captures). Fixtures keep
        no real screenshot."""
        from PIL import Image, ImageDraw

        mon = self.snap.get("monitor") or {"x": 0, "y": 0, "w": 1470, "h": 956}
        shot = self.snap.get("shot") or {}
        W, H = int(shot.get("w") or mon["w"]), int(shot.get("h") or mon["h"])
        sx, sy = W / mon["w"], H / mon["h"]
        img = Image.new("RGB", (W, H), (236, 236, 238))
        d = ImageDraw.Draw(img)

        def box(r):
            x, y, w, h = r
            return [(x - mon["x"]) * sx, (y - mon["y"]) * sy, (x - mon["x"] + w) * sx, (y - mon["y"] + h) * sy]

        def draw(c):
            b = box(c["rect"])
            st = c.get("state") or []
            fill = (40, 110, 230) if "selected" in st else ((235, 242, 255) if c.get("_menu") else None)
            d.rectangle(b, fill=fill, outline=(120, 120, 120) if c.get("enabled", True) else (200, 200, 200))
            label = c.get("value") or c.get("name") or ""
            if "checked" in st:
                label = "[x] " + label
            elif c.get("kind") == "checkbox":
                label = "[ ] " + label
            d.text((b[0] + 3, b[1] + 2), label[:40], fill=(255, 255, 255) if "selected" in st else (20, 20, 20))

        def inside(c, r):
            x, y, w, h = c["rect"]
            return r[0] <= x + w / 2 <= r[0] + r[2] and r[1] <= y + h / 2 <= r[1] + r[3]

        def menubar(c):
            return c.get("kind") == "menuitem" and c["rect"][1] < 30 and not c.get("_menu")

        # Back to front: each window's frame, then only its own controls inside it,
        # so a window behind never shows through the one in front (F: phase 6 eval).
        wins = list(self.snap.get("app_windows") or [])
        menus: dict = {}
        for w in reversed(wins):
            r = w.get("rect")
            items = (self.snap["elements"].get(str(w.get("hwnd"))) or [[]])[-1]
            if r:
                b = box(r)
                d.rectangle(b, fill=(255, 255, 255), outline=(150, 150, 150))
                d.text((b[0] + 80, b[1] + 4), w.get("title") or "", fill=(60, 60, 60))
            for c in items:
                if c.get("_menu"):
                    menus[(c.get("name"), tuple(c["rect"]))] = c
                elif not menubar(c) and (not r or inside(c, r)):
                    draw(c)
        # The menu bar: the front app's only.
        d.rectangle([0, 0, W, 24 * sy], fill=(245, 245, 245))
        front = (self.snap["elements"].get(str(wins[0].get("hwnd"))) or [[]])[-1] if wins else []
        for c in front:
            if menubar(c):
                draw(c)
        for c in menus.values():  # menus a step opened: on top of everything
            draw(c)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)  # what the app's own captures send
        return base64.b64encode(buf.getvalue()).decode("ascii")


def load_tasks(path: Path | None = None) -> list[dict]:
    import json

    p = path or Path(__file__).with_name("tasks.json")
    return json.loads(p.read_text(encoding="utf-8"))["tasks"]
