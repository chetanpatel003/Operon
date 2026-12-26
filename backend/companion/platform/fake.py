"""A platform that serves a recorded snapshot (tests/fixtures/snapshots/*.json,
written by backend/companion/snapshot.py). Nothing touches the OS.

`scale` simulates a display with that many device pixels per point: the
snapshot's logical rectangles are stored as device pixels (x scale) and
converted back at the interface, exactly as a real backend converts, so the
conformance suite checks the conversion at 1x, 2x and 1.5x.
"""

from __future__ import annotations

from .recorded import detail_of
from .base import EMPTY_WINDOW, Held, Monitor, Shot, Windows, display_of, scaled_size, to_device, to_logical, NoShell, NotAttempted


class FakePlatform:
    name = "fake"

    def __init__(self, snap: dict, scale: float = 1.0, shot_b64: str = "") -> None:
        self.snap = snap
        self.scale = float(scale or 1.0)
        self.shot_b64 = shot_b64
        self.captures = 0
        self.inputs: list[dict] = []
        self.performed: list[dict] = []
        self.values: dict[tuple[int, int], str] = {}  # what set_value typed, by the field's centre (undo)
        self.clipboard_before = ""                     # the clipboard before any copy (a test sets it)
        self.front_folder_path: str | None = None       # Finder's front folder (Files, phase 7; a test sets it)
        self.accept_input = None       # None: no shell socket (NoShell); True/False: the shell's answer
        self.supports: set[str] = set()  # perform() actions beyond set_value it carries out (phase 5)
        self.on_action = None           # a test's world: on_action(kind, element_or_args, value) after each action
        self.watchers: list = []
        self._calls: dict[str, int] = {}
        mons = snap.get("monitors") or [snap.get("monitor") or {"x": 0, "y": 0, "w": 1920, "h": 1080}]
        self._logical = [Monitor.from_dict({**m, "index": i}) for i, m in enumerate(mons)]
        # Device-space copies of everything the snapshot holds (what an OS would report).
        self._dev = lambda r: to_device(r, self.scale)

    # -- conversion back to logical points (what a real backend does inside) --
    def _log(self, r):
        return to_logical(r, self.scale)

    def _win(self, w: dict | None) -> dict:
        if not w:
            return dict(EMPTY_WINDOW)
        out = dict(w)
        if out.get("rect"):
            out["rect"] = self._log(self._dev(out["rect"]))
        out["display"] = display_of(out.get("rect"), self._logical)
        return out

    # -- the interface ------------------------------------------------------
    def displays(self) -> list[Monitor]:
        return [Monitor(m.index, m.x, m.y, m.w, m.h, self.scale, m.primary or m.index == 0) for m in self._logical]

    def cursor(self) -> tuple[int, int]:
        c = self.snap.get("cursor") or (0, 0)
        return int(c[0]), int(c[1])

    def windows(self, area=None, point=None) -> Windows:
        """As recorded: `app_windows` and `popup_windows` were read for the
        user's display, `under` at the cursor."""
        stack = [self._win(w) for w in self.snap.get("app_windows") or []]
        popups = [dict(self._win(w), popup=True) for w in self.snap.get("popup_windows") or []]
        under = self.snap.get("under") if point is not None else None
        return Windows(front=self._win(self.snap.get("window")), stack=stack, popups=popups, displays=self.displays(),
                       under=self._win(under) if under else dict(EMPTY_WINDOW))

    def snapshot(self, window: dict, area, timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]:
        key = str((window or {}).get("hwnd") or 0)
        answers = (self.snap.get("elements") or {}).get(key) or [[]]
        i = self._calls.get(key, 0)
        self._calls[key] = i + 1
        out = []
        for c in answers[min(i, len(answers) - 1)]:
            e = dict(c)
            e["rect"] = self._log(self._dev(c["rect"]))
            out.append(e)
        return out

    def element_at(self, px: float, py: float, full: bool = False) -> dict | None:
        """The smallest recorded control containing the point (what the OS would hit-test)."""
        best = None
        for answers in (self.snap.get("elements") or {}).values():
            for c in (answers[-1] if answers else []):
                x, y, w, h = self._log(self._dev(c["rect"]))
                if x <= px < x + w and y <= py < y + h and (best is None or w * h < best[1][2] * best[1][3]):
                    best = (c, [x, y, w, h])
        if best is None:
            return None
        c, rect = best
        out = {"rect": rect, "kind": c.get("kind", ""), "name": c.get("name", "")}
        return {**out, **detail_of(c)} if full else out

    def hold_focused(self) -> Held | None:
        f = self.focused()
        return Held(dict(f, value=self.value_of(f) if f.get("rect") else None)) if f else None

    def value_on(self, held: Held) -> str | None:
        return self.value_of(held.info) if held.info.get("rect") else None

    def set_on(self, held: Held, text: str) -> bool:
        return self.perform(held.info, "set_value", text)

    def hold_at(self, px: float, py: float) -> Held | None:
        info = self.element_at(px, py, True)
        return Held(info) if info else None

    def act_on(self, held: Held, focus_only: bool = False, menu: bool = False) -> str:
        if menu:
            return ""
        want = "focus" if focus_only or held.info.get("editable") else "press"
        return want if want in self.supports and self.perform(held.info, want) else ""

    def perform(self, element: dict, action: str, value: str | None = None) -> bool:
        """set_value always works; press and focus as `self.supports` says
        (NotAttempted when not). `self.on_action(kind, element, value)`, a
        test's world, may change what the next snapshot shows."""
        if action != "set_value" and action not in self.supports:
            raise NotAttempted(f"{action}: not supported")
        self.performed.append({"element": element, "action": action, "value": value})
        if action == "set_value":
            self.values[self._centre(element)] = value or ""
        if action == "focus":
            self.snap["focused"] = {k: element.get(k) for k in ("kind", "name", "rect")}
        if self.on_action is not None:
            self.on_action(action, element, value)
        return True

    def focused(self) -> dict | None:
        f = self.snap.get("focused")
        return dict(f) if f else None

    @staticmethod
    def _centre(element: dict) -> tuple[int, int]:
        x, y, w, h = element["rect"]
        return round(x + w / 2), round(y + h / 2)

    def value_of(self, element: dict) -> str | None:
        """What the field holds: what set_value last typed there, else its recorded value."""
        key = self._centre(element)
        if key in self.values:
            return self.values[key]
        px, py = key
        best = None
        for answers in (self.snap.get("elements") or {}).values():
            for c in (answers[-1] if answers else []):
                x, y, w, h = self._log(self._dev(c["rect"]))
                if x <= px < x + w and y <= py < y + h and (best is None or w * h < best[1]):
                    best = (c, w * h)
        return None if best is None else str(best[0].get("value") or "")

    def read_clipboard(self) -> str | None:
        copied = [i["text"] for i in self.inputs if i.get("kind") == "clipboard"]
        return copied[-1] if copied else self.clipboard_before

    def covering(self, window: dict, point=None) -> dict | None:
        from .shared import cover_of

        return cover_of(list(self.snap.get("above") or []), self.windows().front, window, point)

    def window_exists(self, window: dict) -> bool | None:
        return None  # a recording can't tell

    def confirm_focused(self, pid: int, cancel: bool = False) -> str:
        return "unsupported"

    def show_window(self, window: dict) -> bool:
        """F2: recorded, never done."""
        self.inputs.append({"kind": "show_window", "hwnd": (window or {}).get("hwnd")})
        return True

    def document_text(self, window: dict, cap: int = 12000) -> str:
        """As recorded (the snapshot's "document_text"), or ""."""
        return str(self.snap.get("document_text") or "")[:cap]

    def browser_page(self, window: dict, enable: bool = False) -> dict | None:
        """PR B: as recorded (the snapshot's "browser" dict: url, web_rect, focus_in_page, back, address), or None."""
        b = self.snap.get("browser")
        return dict(b) if isinstance(b, dict) else None

    def browser_focus(self, window: dict) -> dict | None:
        """Bug 12: as recorded (the snapshot's "browser_focus" dict), or None: the caller then reads the whole page."""
        b = self.snap.get("browser_focus")
        return dict(b) if isinstance(b, dict) else None

    def front_app(self) -> dict | None:
        """Part B: as recorded (the snapshot's front window and focused control); a test may set `front_override`."""
        if getattr(self, "front_override", None) is not None:
            return dict(self.front_override) or None
        from . import front

        return front.read(self)

    def front_folder(self) -> str | None:
        return self.front_folder_path

    def front_selection(self) -> list[str]:
        return list(getattr(self, "front_selection_paths", []) or [])

    def from_overlay(self, monitor, cursor, clicked=None):
        return monitor, cursor, clicked  # the overlay already speaks logical points here

    def to_overlay(self, ev: dict) -> dict:
        return ev

    def click_receipt(self) -> dict | None:
        return None

    def windows_of(self, pid: int) -> dict | None:
        return None

    def input(self, kind: str, **args) -> bool:
        if self.accept_input is None and kind != "clipboard":
            raise NoShell("fake: no shell")
        self.inputs.append({"kind": kind, **args})
        if self.accept_input and kind != "clipboard" and self.on_action is not None:
            self.on_action(kind, args, args.get("text"))
        return bool(self.accept_input)

    def watch(self, kinds, callback):
        entry = (set(kinds), callback)
        self.watchers.append(entry)
        return lambda: self.watchers.remove(entry) if entry in self.watchers else None

    def emit(self, event: dict) -> None:
        """Test helper: deliver a watch event."""
        for kinds, cb in list(self.watchers):
            if event.get("kind") in kinds:
                cb(event)

    def open_url(self, url: str) -> None:
        self.inputs.append({"kind": "open_url", "url": url})

    def warm_up(self) -> None:
        pass

    def capture_area(self, rect):
        return None

    def capture(self, display: Monitor) -> Shot | None:
        self.captures += 1
        sh = self.snap.get("shot") or {}
        w, h = (sh.get("w"), sh.get("h")) if sh.get("w") and sh.get("h") else scaled_size(display.w, display.h)
        return Shot(b64=self.shot_b64, w=w, h=h, monitor=display)

    def health(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    def os_name(self) -> str:
        return "macOS" if str(self.snap.get("platform", "")).startswith("darwin") else "Windows"
