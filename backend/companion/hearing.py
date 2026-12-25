"""F1: what the speech-to-text step is told before it listens: the language, a locale style line, and a vocabulary of
names the user is likely to say.

Speech-to-text is local on both macOS and Windows (voice/stt.py: faster-whisper "base", on this computer). The hints
go only there, as Whisper's `language` and `initial_prompt`. Nothing new leaves the computer, and "What leaves your
computer" stays true.

    language     the Settings choice (companion_language: a Whisper code, "auto" to detect); default "en". It alone
                 decides the language, for Deepgram too (listen_as): the OS locale only picks the accent of English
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
import unicodedata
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


def whisper_language(settings_value: Optional[str]) -> Optional[str]:
    """Whisper's `language` for the Settings choice: the code when Whisper knows it, else its language alone ("en-IN" is
    en), else None: it detects. It raises on any other code, and then nothing at all was heard (bug 47)."""
    lang, codes = language(settings_value), _whisper_codes()
    if lang is None or not codes:
        return lang
    return next((c for c in (lang, lang.lower(), re.split(r"[-_.]", lang)[0].lower()) if c in codes), None)


ENGLISH_ACCENTS = frozenset({"AU", "GB", "IN", "NZ"})  # Deepgram nova-3's own English variants (plain "en" is US)
MIXED = {"hi": "Hindi / Hinglish"}  # a choice that means two languages at once, and its name in Settings


def listen_as(locale_id: str, settings_value: Optional[str]) -> str:
    """Deepgram's language for the Settings choice. "multi" (it detects the language, sentence by sentence) only when
    the user chose "auto" or a mixed choice. Live, 24 Dec: an Indian locale sent "multi" over an explicit English, and
    English speech came back written in Telugu."""
    lang = language(settings_value)
    if lang is None or lang in MIXED:
        return "multi"
    region = re.search(r"[_-]([A-Z]{2})\b", str(locale_id or ""))
    return f"en-{region.group(1)}" if lang == "en" and region and region.group(1) in ENGLISH_ACCENTS else lang


# The scripts a language is written in, for every language not written in Latin letters, by the first word of its
# letters' Unicode names. Latin is always fine: names and apps are said in every language.
_SCRIPTS = {
    "CYRILLIC": "ab ady av ba be bg ce cv kk ky mhr mk mn os ru sah sr tg tt udm uk",
    "ARABIC": "ar ckb fa ks pa ps sd ug ur", "DEVANAGARI": "bho brx doi hi kok ks mai mr ne sa sd",
    "BENGALI": "as bn mni", "GURMUKHI": "pa", "GUJARATI": "gu", "ORIYA": "or", "TAMIL": "ta", "TELUGU": "te",
    "KANNADA": "kn", "MALAYALAM": "ml", "SINHALA": "si", "THAI": "th", "LAO": "lo", "TIBETAN": "bo dz",
    "MYANMAR": "my", "KHMER": "km", "GEORGIAN": "ka", "ARMENIAN": "hy", "HEBREW": "he iw yi", "GREEK": "el",
    "ETHIOPIC": "am ti", "HANGUL": "ko", "HIRAGANA": "ja", "KATAKANA": "ja", "CJK": "ja ko yue zh", "THAANA": "dv",
    "OL": "sat", "MEETEI": "mni", "TIFINAGH": "ber zgh",
}


def _whisper_codes() -> frozenset[str]:
    """The languages Whisper knows (it raises on any other code); none when it can't be loaded."""
    try:
        from faster_whisper.tokenizer import _LANGUAGE_CODES

        return frozenset(_LANGUAGE_CODES)
    except Exception:
        return frozenset()


def choices(saved: Optional[str]) -> list[dict]:
    """Settings' language list: detect, English, the mixed choices, then every other language in Whisper's own
    list that the server's listening route takes (two-letter codes: Deepgram's list, cloud_stt.LANGUAGES, and _SCRIPTS).
    A saved value outside the list is one more item, as itself. The page names a language whose label is
    empty, and fills {name} in a hint."""
    from ..voice import cloud_stt

    listed = cloud_stt.LANGUAGES.union(*(codes.split() for codes in _SCRIPTS.values()))
    both = {c for c in _whisper_codes() & listed if len(c) == 2} - {"en"}
    items = [{"value": "auto", "label": "Auto", "hint": "Listens for any language"},
             {"value": "en", "label": "English", "hint": "Listens as {name} only"}]
    items += [{"value": c, "label": name, "hint": "Follows mixed {name} and English"} for c, name in MIXED.items()]
    items += [{"value": c, "label": "", "hint": "Listens as {name} only"} for c in sorted(both - set(MIXED))]
    if saved and saved not in {i["value"] for i in items}:
        items.append({"value": saved, "label": saved, "hint": "Saved earlier; not one of the listed languages"})
    return items


def os_languages() -> list[str]:
    """The languages the user listed in the OS, best first ("en-IN", "hi-IN"); the locale when they can't be read."""
    try:
        if sys.platform == "darwin":
            from Foundation import NSLocale

            return [str(x) for x in NSLocale.preferredLanguages() or ()]
        if sys.platform == "win32":
            import ctypes

            n, size = ctypes.c_ulong(0), ctypes.c_ulong(0)
            get = ctypes.windll.kernel32.GetUserPreferredUILanguages
            if get(8, ctypes.byref(n), None, ctypes.byref(size)) and size.value:  # 8: names, not numbers
                buf = ctypes.create_unicode_buffer(size.value)
                if get(8, ctypes.byref(n), buf, ctypes.byref(size)):
                    return [x for x in buf[:size.value].split("\0") if x]
    except Exception:
        pass
    return [os_locale()]


def other_script(text: str, settings_value: Optional[str]) -> str:
    """The script (its Unicode name) most of these letters are in when none of the user's languages is written in it,
    else "". The user's languages: the Settings choice and the OS's list. With "auto" any language is one of them."""
    lang = language(settings_value)
    seen: dict[str, int] = {}
    for ch in str(text or ""):
        if ch.isalpha():
            script = unicodedata.name(ch, "LATIN").split()[0].split("-")[0]
            seen[script] = seen.get(script, 0) + 1
    if lang is None or not seen or set(seen) == {"LATIN"}:
        return ""
    mine = {re.split(r"[-_.]", x)[0].lower() for x in [lang, *os_languages()] if x}
    strange = {s: n for s, n in seen.items() if s in _SCRIPTS and not mine & set(_SCRIPTS[s].split())}
    return max(strange, key=strange.get) if 2 * sum(strange.values()) > sum(seen.values()) else ""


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
