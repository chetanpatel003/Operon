"""Phase 8 (step i): what code removes from command output before it goes back
to the model as data. Serial numbers, MAC addresses, the user's account name
and home path (written ~), tokens and keys never reach a model."""

from __future__ import annotations

import getpass
import os
import re

_UUID = re.compile(r"\b[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}\b|\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}\b")
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_SERIAL = re.compile(r"(?i)\b(serial(?:\s*(?:number|no\.?|#))?|hardware uuid|provisioning udid|uuid|udid|imei)\s*[:=]\s*[\w-]{4,}")
_SECRET = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}|"
    r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}|"
    r"[A-Fa-f0-9]{32,}|(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Z])(?=[A-Za-z0-9+/_-]*[a-z])[A-Za-z0-9+/_-]{40,}={0,2})\b")
_KEYWORDS = re.compile(r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|pwd|bearer)\s*[:=]\s*)\S+")


def redact(text: str, home: str = "", user: str = "") -> str:
    if not text:
        return text
    home = home or os.path.expanduser("~")
    try:
        user = user or getpass.getuser()
    except Exception:  # noqa: BLE001
        user = user or ""
    out = text
    for h in {home, home.replace("\\", "/"), os.path.realpath(home)}:
        if h and len(h) > 1:
            out = out.replace(h, "~")
    out = _KEYWORDS.sub(lambda m: m.group(1) + "<hidden>", out)
    out = _SERIAL.sub(lambda m: m.group(1) + ": <hidden>", out)
    out = _UUID.sub("<hidden>", out)
    out = _MAC.sub("<mac address>", out)
    out = _SECRET.sub("<hidden>", out)
    if user and len(user) >= 3:
        out = re.sub(r"(?<![\w.])" + re.escape(user) + r"(?![\w])", "<user>", out)
    return out
