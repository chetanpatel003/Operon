"""F1: what the speech-to-text step is told before it listens: the language, a locale style line, and a vocabulary of
names the user is likely to say.

Speech-to-text is local on both macOS and Windows (voice/stt.py: faster-whisper "base", on this computer). The hints
go only there, as Whisper's `language` and `initial_prompt`. Nothing new leaves the computer, and "What leaves your
computer" stays true.

    language     the Settings choice (companion_language: a Whisper code, "auto" to detect); default "en"
    style        when the OS locale is Indian (xx_IN / xx-IN) or Hindi is chosen: "Indian English; Hindi words may be
                 spoken in Latin letters (Hinglish)". Whisper has no en-IN, so this line is its nearest equivalent.
    vocabulary   names on screen (the front window's and the window under the pointer's title and app, and the visible
                 control names of the front window, read with a short time limit), the user's app names (the windows
                 open), and the current task's words. Deduplicated, at most MAX_TERMS and MAX_CHARS.
"""

from __future__ import annotations

import locale as _locale
import re
import sys
from typing import Callable, Iterable, Optional

MAX_TERMS = 40
MAX_CHARS = 600
MAX_TERM = 40
SNAPSHOT_TIMEOUT_S = 0.35
STYLE_IN = "Indian English; Hindi words may be spoken in Latin letters (Hinglish)."
_WORD = re.compile(r"[A-Za-z][\w'&.+-]*")
_SKIP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "my", "this", "that", "it", "is",
         "button", "window", "untitled", "new", "close", "minimize", "zoom", "ok", "cancel"}


def os_locale() -> str:
    """The OS's locale id (en_IN, en-GB …), or ""."""
    try:
        if sys.platform == "darwin":
            from Foundation import NSLocale

            return str(NSLocale.currentLocale().localeIdentifier() or "")
        if sys.platform == "win32":
            import ctypes

            buf = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85):
                return buf.value
    except Exception:
        pass
    try:
        return str(_locale.getlocale()[0] or "")
    except Exception:
        return ""


def indian(locale_id: str) -> bool:
    return bool(re.search(r"[_-]IN\b", str(locale_id or ""), re.IGNORECASE))


def language(settings_value: Optional[str]) -> Optional[str]:
    v = (settings_value or "en").strip() or "en"
    return None if v == "auto" else v


def style(locale_id: str, settings_value: Optional[str]) -> str:
    return STYLE_IN if indian(locale_id) or (settings_value or "").strip() == "hi" else ""


def _clean(term: str) -> str:
    t = " ".join(str(term or "").split())
    t = re.sub(r"\s+[—–-]\s+.*$", "", t)  # "Report.docx — Edited" -> "Report.docx"
    return t[:MAX_TERM].strip(" .,:;")


def screen_names(prep, snapshot: Optional[Callable] = None) -> list[str]:
    """Titles and apps of the front window and the one under the pointer, then the front window's control names."""
    out: list[str] = []
    for w in (getattr(prep, "window", None) or {}, getattr(prep, "under", None) or {}):
        for k in ("title", "app", "process"):
            if w.get(k):
                out.append(str(w[k]))
    if snapshot is not None:
        try:
            for c in snapshot() or []:
                name = (c or {}).get("name") if isinstance(c, dict) else getattr(c, "name", "")
                if name and not (c.get("secure") if isinstance(c, dict) else getattr(c, "secure", False)):
                    out.append(str(name))
        except Exception:
            pass
    return out


def task_words(text: str) -> list[str]:
    """Capitalised or unusual words from the current task's own words (names the user already said)."""
    return [w for w in _WORD.findall(str(text or "")) if len(w) > 2 and w.lower() not in _SKIP
            and (w[0].isupper() or any(ch.isdigit() for ch in w))]


def vocabulary(*groups: Iterable[str]) -> list[str]:
    seen, out, size = set(), [], 0
    for g in groups:
        for t in g:
            t = _clean(t)
            k = t.lower()
            if len(t) < 2 or k in seen or k in _SKIP:
                continue
            if size + len(t) + 2 > MAX_CHARS or len(out) >= MAX_TERMS:
                return out
            seen.add(k)
            out.append(t)
            size += len(t) + 2
    return out


# Names people say to Oculiz that Whisper's small models mishear without being told ("Oculiz" as "Oculus", "mail" as
# "male", "Spotify" as "spot a fly"). Always sent, after the turn's own words; local only, like every hint.
# Benchmarked 20 Dec 2026 on spoken test phrases: this line alone took base's word errors from about 11% to about 5%.
CORE_WORDS = ("Oculiz", "Gmail", "YouTube", "Spotify", "Chrome", "Safari", "WhatsApp", "Slack", "Finder", "Excel",
              "Word", "PDF", "Downloads", "Desktop", "Wi-Fi", "Bluetooth", "Google Drive", "Instagram", "Netflix",
              "Zoom", "Notion", "Docs", "Sheets", "email", "inbox", "tab", "folder", "autopilot")
MAX_PROMPT_CHARS = 760


def prompt(words: list[str], style_line: str = "") -> str:
    """Whisper's initial_prompt: the vocabulary (this turn's words first, then the everyday names), then the style
    line."""
    seen, out, size = set(), [], 0
    for w in ["Oculiz"] + [w for w in words if w.lower() != "oculiz"] + list(CORE_WORDS):
        k = str(w).lower()
        if k in seen:
            continue
        if size + len(w) + 2 > MAX_PROMPT_CHARS:
            break
        seen.add(k)
        out.append(w)
        size += len(w) + 2
    p = "Vocabulary: " + ", ".join(out) + "."
    return f"{p} {style_line}".strip()


def for_turn(prep, task_text: str = "") -> list[str]:
    """The vocabulary for this turn: on screen first, then the apps that are open, then the task's words."""
    snap = None
    if prep is not None and getattr(prep, "window", None) and getattr(prep, "monitor", None) is not None:
        def snap():
            from . import platform

            m = prep.monitor
            return platform.get().snapshot(prep.window, (m.x, m.y, m.w, m.h), timeout=SNAPSHOT_TIMEOUT_S)
    apps: list[str] = []
    try:
        from . import platform

        apps = [str(w.get("app") or "") for w in (platform.get().windows().stack or [])[:12]]
    except Exception:
        pass
    return vocabulary(screen_names(prep, snap), apps, task_words(task_text))
