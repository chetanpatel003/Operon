"""Windows' media sessions, called directly: the controls behind the volume flyout, for every player that has them
(Spotify, a YouTube tab in Edge or Chrome, the Media Player, Films & TV). In the background: no window moves, no key
is sent, nothing is clicked.

Called directly (winrt.py): no package to add and no program to start. Everything runs on one thread of its own.

Only what Windows says about a player leaves this module: its app id, state, title, artist, place and length."""

from __future__ import annotations

import concurrent.futures
import time
from ctypes import c_bool, c_int32, c_int64, c_uint32

from .winrt import Obj, WinRTError, statics

CLASS = "Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager"
IID_STATICS = "{2050C4EE-11A0-57DE-AED7-C97C70338245}"
SETTLE_S = 2.5      # how long a player gets to really change (Spotify relaying to a phone takes a second or two)
TICKS = 10_000_000  # WinRT times are in 100 ns
EPOCH = 11_644_473_600  # 1601 to 1970, in seconds
STATES = {0: "Closed", 1: "Opened", 2: "Changing", 3: "Stopped", 4: "Playing", 5: "Paused"}
# Methods by their place in the interface (IUnknown and IInspectable take the first six)
M_APP, M_PROPS, M_TIMELINE, M_INFO = 6, 7, 8, 9
DO = {"play": 10, "pause": 11, "stop": 12, "next": 16, "previous": 17}
DO_REPEAT, DO_SHUFFLE, DO_POSITION = 21, 23, 24
CAN = {"play": 6, "pause": 7, "stop": 8, "next": 12, "previous": 13, "shuffle": 17, "repeat": 18, "seek": 20}
REPEAT = {"off": 0, "track": 1, "on": 2}


def _manager() -> Obj:
    got = statics(CLASS, IID_STATICS).obj(6).wait().obj(8)
    if got is None:
        raise WinRTError("no media controls")
    return got


class Player:
    """One player's session."""

    def __init__(self, obj: Obj) -> None:
        self._o = obj
        self.id = obj.text(M_APP)

    @property
    def status(self) -> str:
        return STATES.get(self._o.obj(M_INFO).num(7, c_int32), "")

    def can(self, what: str) -> bool:
        controls = self._o.obj(M_INFO).obj(6)
        return bool(controls and controls.num(CAN[what], c_bool))

    def what(self) -> tuple[str, str]:
        """(title, artist); empty when the player doesn't say."""
        try:
            p = self._o.obj(M_PROPS).wait().obj(8)
            return (p.text(6).strip(), p.text(9).strip()) if p else ("", "")
        except WinRTError:
            return "", ""

    def place(self) -> tuple[float, float]:
        """(seconds in, seconds long). A playing session reports where it was at its last update: add the time since."""
        t = self._o.obj(M_TIMELINE)
        if t is None:
            return 0.0, 0.0
        start, end, at, when = (t.num(i, c_int64) for i in (6, 7, 10, 11))
        pos, length = (at - start) / TICKS, max(0, end - start) / TICKS
        since = time.time() + EPOCH - when / TICKS
        if self.status == "Playing" and when and 0 < since < 86_400:
            pos += since
        return max(0.0, min(pos, length) if length else pos), length

    def _ask(self, index: int, *given) -> bool:
        op = self._o.obj(index, *given)
        return bool(op and op.wait().num(8, c_bool))

    def do(self, what: str) -> bool:
        return self._ask(DO[what])

    def shuffle(self, on: bool) -> bool:
        return self._ask(DO_SHUFFLE, (c_bool, on))

    def repeat(self, how: str) -> bool:
        return self._ask(DO_REPEAT, (c_int32, REPEAT[how]))

    def seek(self, seconds: float) -> bool:
        t = self._o.obj(M_TIMELINE)
        base = t.num(6, c_int64) if t else 0
        return self._ask(DO_POSITION, (c_int64, base + int(seconds * TICKS)))


def _players(m: Obj) -> tuple[list[Player], str]:
    """(every player, the app id of the one Windows shows)."""
    view = m.obj(7)
    n = view.num(7, c_uint32) if view else 0
    out = [Player(view.obj(6, (c_uint32, i))) for i in range(n)]
    cur = m.obj(6)
    return out, Player(cur).id if cur else ""


_thread = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="media")


def on_thread(fn, timeout: float = 12.0):
    """fn(players, current app id) on the media thread. Raises WinRTError (also when Windows doesn't answer)."""
    def go():
        try:
            return fn(*_players(_manager()))
        except OSError as e:
            raise WinRTError(type(e).__name__) from e

    try:
        return _thread.submit(go).result(timeout=timeout)
    except concurrent.futures.TimeoutError as e:
        raise WinRTError("no answer") from e
