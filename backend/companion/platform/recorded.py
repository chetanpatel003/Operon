"""Recorded OS sources: feed a recorded snapshot through a real backend's
own logic (MacPlatform's window parsing, front-window choice, conversion),
with no OS calls. Used by the conformance suite and the F10/F12/F21 tests.

A snapshot holds processed windows; this turns them back into what the OS
reports (CGWindowList dicts on macOS), front to back, so the real parsing
runs on them.
"""

from __future__ import annotations

import os

from ... import apps
from .base import Monitor, Shot, scaled_size

TYPE_BOX = (420, 64)  # Oculiz's type box, roughly


def _elements_by_call(snap: dict):
    calls: dict[str, int] = {}

    def get(hwnd) -> list[dict]:
        key = str(hwnd or 0)
        answers = (snap.get("elements") or {}).get(key) or [[]]
        i = calls.get(key, 0)
        calls[key] = i + 1
        return [dict(c) for c in answers[min(i, len(answers) - 1)]]

    return get


def _smallest_at(snap: dict, px: float, py: float) -> dict | None:
    best = None
    for answers in (snap.get("elements") or {}).values():
        for c in (answers[-1] if answers else []):
            x, y, w, h = c["rect"]
            if x <= px < x + w and y <= py < y + h and (best is None or w * h < best["rect"][2] * best["rect"][3]):
                best = c
    return {"rect": list(best["rect"]), "kind": best.get("kind", ""), "name": best.get("name", "")} if best else None


def _bundle_for(app: str) -> str:
    entry = apps.APPS.get(apps.for_mac(app))
    return sorted(entry[2])[0] if entry and entry[2] else ""


class RecordedMacSource:
    """What macOS would report for a recorded snapshot. `front_infos`: extra
    CGWindowList dicts in front of everything (another app, Oculiz's type
    box). When the recorded front window is Oculiz itself, its type box is
    put in front, as it was when the snapshot was taken (F21)."""

    def __init__(self, snap: dict, scale: float = 2.0, front_infos: list | None = None,
                 shot_b64: str = "") -> None:
        self.snap, self.scale, self.shot_b64 = snap, scale, shot_b64
        self.front_infos = list(front_infos or [])
        self.captures = 0
        self.clipboard: list[str] = []
        self.opened: list[str] = []
        self._elements = _elements_by_call(snap)

    @staticmethod
    def info(app: str, pid: int, hwnd: int, rect, title: str = "", layer: int = 0) -> dict:
        x, y, w, h = rect
        return {"kCGWindowOwnerName": app, "kCGWindowOwnerPID": pid, "kCGWindowNumber": hwnd,
                "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h}, "kCGWindowName": title,
                "kCGWindowLayer": layer, "kCGWindowAlpha": 1.0, "kCGWindowIsOnscreen": True}

    def window_infos(self, on_screen_only: bool = True) -> list:
        s = self.snap
        out = list(self.front_infos)
        front = s.get("window") or {}
        if (front.get("app") or "").lower() == "oculiz":
            cx, cy = s.get("cursor") or (100, 100)
            out.append(self.info("Oculiz", int(front.get("pid") or 99999), 1, [cx, cy, *TYPE_BOX], "Oculiz"))
        seen: set = set()
        if s.get("all_windows"):  # recorded with every display (F17/F18): z-order as it was
            for w in s["all_windows"]:
                if w.get("hwnd") and w.get("rect") and w["hwnd"] not in seen:
                    seen.add(w["hwnd"])
                    out.append(self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"],
                                         w.get("title", ""), layer=101 if w.get("popup") else 0))
        for w in s.get("popup_windows") or []:
            if w["hwnd"] in seen:
                continue
            out.append(self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"],
                                 w.get("title", ""), layer=101))
            seen.add(w["hwnd"])
        for w in [*(s.get("app_windows") or []), s.get("under"), front]:
            if w and w.get("hwnd") and w.get("rect") and w["hwnd"] not in seen:
                seen.add(w["hwnd"])
                out.append(self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"],
                                     w.get("title", "")))
        if not on_screen_only:
            for w in s.get("off_screen") or []:
                if w.get("hwnd") and w.get("rect"):
                    i = self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"], w.get("title", ""))
                    i["kCGWindowIsOnscreen"] = False
                    out.append(i)
        return out

    def own_pids(self) -> set[int]:
        return {os.getpid()}

    def bundle_id(self, pid: int) -> str:
        for i in self.window_infos():
            if int(i["kCGWindowOwnerPID"]) == pid:
                return _bundle_for(i["kCGWindowOwnerName"])
        return ""

    def workspace_front(self) -> tuple[int, str]:
        w = self.snap.get("window") or {}  # what NSWorkspace said when recorded (stale: F10)
        return int(w.get("pid") or 0), str(w.get("app") or "")

    def monitors(self) -> list[Monitor]:
        mons = self.snap.get("monitors") or [self.snap["monitor"]]
        return [Monitor.from_dict({**m, "index": i, "scale": self.scale}) for i, m in enumerate(mons)]

    def cursor(self) -> tuple[int, int]:
        c = self.snap.get("cursor") or (0, 0)
        return int(c[0]), int(c[1])

    def elements(self, window: dict, area, timeout: float, keep_unnamed: bool) -> list[dict]:
        return self._elements(window.get("hwnd"))

    def clickable_at(self, px: float, py: float) -> dict | None:
        return _smallest_at(self.snap, px, py)

    def value_at(self, px: float, py: float):
        return None

    def set_value_at(self, px: float, py: float, value: str) -> bool:
        return _smallest_at(self.snap, px, py) is not None

    def grab(self, monitor: Monitor) -> Shot | None:
        """A Retina capture: the image is monitor size x scale in pixels, then scaled for the model."""
        self.captures += 1
        sh = self.snap.get("shot") or {}
        if sh.get("w") and sh.get("h"):
            w, h = sh["w"], sh["h"]
        else:
            w, h = scaled_size(round(monitor.w * monitor.scale), round(monitor.h * monitor.scale))
        return Shot(b64=self.shot_b64, w=w, h=h, monitor=monitor)

    def set_clipboard(self, text: str) -> bool:
        self.clipboard.append(text)
        return True

    def permissions(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    def open_url(self, url: str) -> None:
        self.opened.append(url)

    def warm_up(self) -> None:
        pass
