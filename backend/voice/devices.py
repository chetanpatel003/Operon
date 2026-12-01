"""Which microphone Oculiz listens with.

Opening a Bluetooth headset's microphone makes Windows switch the headset
from its high-quality music mode (A2DP) to "hands-free" call mode: music and
videos suddenly sound like a phone call. So, like Windows' own Copilot:

  * "Hey Oculiz" (always listening) never uses a Bluetooth microphone. It
    listens with the PC's built-in mic instead; if there is none, it pauses
    (hold Ctrl+O still works) rather than degrade the user's audio.
  * Talking to Oculiz (Ctrl+O, the orb, voice chat) also prefers the
    built-in mic while Bluetooth earphones are in use, and only falls back to
    the headset mic when there's no other.

Settings → Companion → Microphone can pin a specific mic instead ("auto" is
the default).
"""

from __future__ import annotations

import re
import sys
import threading
import time

from .. import settings as app_settings

_cache: dict = {"at": 0.0, "bt": set()}
_lock = threading.Lock()

# Is a microphone actually hearing anything? A muted mic (the laptop's
# mic-mute key, or 0% in Windows) delivers near-perfect silence. The wake
# listener reports what it hears; otherwise a short probe decides.
LIVE_PEAK = 0.002
_heard: dict[int, float] = {}       # index -> last time it picked up any sound
_watched: dict[int, float] = {}     # index -> since when it has been listened to
_probe: dict[int, tuple[float, bool]] = {}


def report_level(index: int | None, peak: float) -> None:
    if index is None:
        return
    now = time.time()
    _watched.setdefault(index, now)
    if peak >= LIVE_PEAK:
        _heard[index] = now


def stop_watching(index: int | None) -> None:
    _watched.pop(index, None)


def seems_muted(index: int | None) -> bool | None:
    """True if a mic we've been listening to has been dead silent for 4+ s;
    None if we don't know."""
    if index is None or index not in _watched:
        return None
    now = time.time()
    if now - _watched[index] < 4:
        return None
    return now - _heard.get(index, 0.0) > 4


def is_live(index: int | None) -> bool:
    """Whether the mic hears anything: from the wake listener if it's on it,
    otherwise a 0.3 s probe (remembered for a minute)."""
    if index is None:
        return True
    m = seems_muted(index)
    if m is not None:
        return not m
    hit = _probe.get(index)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    live = True
    try:
        import numpy as np
        import sounddevice as sd

        rec = sd.rec(int(0.3 * 16000), samplerate=16000, channels=1, dtype="float32", device=index)
        sd.wait()
        live = bool(rec.size) and float(np.max(np.abs(rec))) >= LIVE_PEAK
    except Exception:
        live = False
    _probe[index] = (time.time(), live)
    return live

_NOT_MICS = ("stereo mix", "sound mapper", "primary sound capture", "what u hear", "loopback", "wave out")
_BT_WORDS = ("hands-free", "handsfree", "bluetooth", "bthhfenum", "bthenum", "airpods", " buds", "headset (")


def _clean(name: str) -> str:
    return re.sub(r"\s+", " ", name or "").strip()


def _bt_names(devs) -> set[str]:
    """Bluetooth device names, from the hands-free driver entries Windows lists
    (e.g. 'Headset (...bthhfenum.sys...;(OnePlus Buds 3))' -> 'oneplus buds 3')."""
    names = set()
    for d in devs:
        n = d["name"]
        if "bthhfenum" in n.lower() or "bthenum" in n.lower():
            m = re.findall(r"\(([^()]+)\)\)?\s*$", n.replace("\r", "").replace("\n", " "))
            if m:
                names.add(_clean(m[-1]).lower())
    return names


def is_bluetooth(name: str, bt: set[str] | None = None) -> bool:
    low = _clean(name).lower()
    if any(w in low for w in _BT_WORDS):
        return True
    for b in bt if bt is not None else _cache["bt"]:
        if b and b[: min(len(b), 14)] in low:
            return True
    return False


def inputs() -> list[dict]:
    """Microphones on the default host API (the one Oculiz records with),
    with whether each is Bluetooth."""
    import sounddevice as sd

    devs = sd.query_devices()
    with _lock:
        _cache["bt"] = _bt_names(devs)
        _cache["at"] = time.time()
    try:
        default_in = sd.default.device[0]
        api = devs[default_in]["hostapi"] if default_in is not None and default_in >= 0 else sd.default.hostapi
    except Exception:
        default_in, api = None, 0
    out = []
    full_names = [_clean(d["name"]) for d in devs if d["max_input_channels"] > 0]
    for i, d in enumerate(devs):
        if d["max_input_channels"] <= 0 or d["hostapi"] != api:
            continue
        name = _clean(d["name"])
        if any(w in name.lower() for w in _NOT_MICS):
            continue
        # "Microphone Array (Realtek(R) Au" → "Microphone Array (Realtek(R) Audio)"
        label = name
        if len(name) >= 30:
            longer = [n for n in full_names if n.startswith(name) and len(n) > len(name)]
            if longer:
                label = min(longer, key=len)
        out.append({"index": i, "name": name, "label": label, "bluetooth": is_bluetooth(name), "default": i == default_in})
    return out


def _builtin_first(mics: list[dict]) -> dict | None:
    others = [m for m in mics if not m["bluetooth"]]
    if not others:
        return None
    rank = lambda m: (0 if "array" in m["name"].lower() else 1 if "microphone" in m["name"].lower() or "mic" in m["name"].lower() else 2)
    return sorted(others, key=rank)[0]


def pick_input(purpose: str) -> tuple[int | None, str]:
    """(device index or None for the system default, reason).

    purpose: "wake" (always listening) or "talk" (the user is speaking now).
    reason: "default" | "chosen" | "avoid-bluetooth" | "bluetooth-only" | "no-mic".
    For "wake", "bluetooth-only" means: don't listen (it would ruin their audio).
    """
    try:
        mics = inputs()
    except Exception:
        return None, "default"
    if not mics:
        return None, "no-mic"
    want = (app_settings.load().get("mic_device") or "auto").strip()
    if want and want != "auto":
        chosen = next((m for m in mics if m["name"] == want), None) or next((m for m in mics if m["name"].startswith(want[:24])), None)
        if chosen:
            return chosen["index"], "chosen"
    default = next((m for m in mics if m["default"]), None)
    # Talking to Oculiz: Windows' default mic, i.e. your earphones when they're
    # connected, otherwise the PC's own. Best voice pick-up.
    if purpose == "talk" or default is None or not default["bluetooth"]:
        return (default["index"] if default else None), "default"
    # Background listening ("Hey Oculiz"), like Windows' own Copilot: never
    # the Bluetooth earphones' mic (that would keep them in call mode).
    other = _builtin_first(mics)
    if other:
        return other["index"], "avoid-bluetooth"
    return None, "bluetooth-only"


def default_input_name() -> str:
    """The Windows default microphone's name, read live (without restarting
    the audio library), so a listener can tell when it changed."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    class WAVEINCAPSW(ctypes.Structure):
        _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                    ("szPname", wintypes.WCHAR * 32), ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
                    ("wReserved1", wintypes.WORD)]

    try:
        winmm = ctypes.windll.winmm
        dev, flags = wintypes.DWORD(0), wintypes.DWORD(0)
        WAVE_MAPPER, DRVM_MAPPER_PREFERRED_GET = 0xFFFFFFFF, 0x2015
        winmm.waveInMessage(wintypes.HANDLE(WAVE_MAPPER), DRVM_MAPPER_PREFERRED_GET, ctypes.byref(dev), ctypes.byref(flags))
        caps = WAVEINCAPSW()
        if winmm.waveInGetDevCapsW(dev.value, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            return caps.szPname
    except Exception:
        pass
    return ""


def refresh() -> None:
    """Re-read the device list (a headset that connected after start-up isn't
    known to PortAudio until it re-initialises). Only call with no stream open."""
    try:
        import sounddevice as sd

        sd._terminate()
        sd._initialize()
    except Exception:
        pass
