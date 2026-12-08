"""Phase 8 (step i): Settings → What Oculiz can do. One switch per pack (P1-P4
in this phase). P1 and P2 are on; P3 and P4 are on but always ask first.
A turned-off pack refuses with "That's turned off in Settings → What Oculiz
can do" and a button to open it. Only a click in Settings changes a switch
(the route takes the Settings window's key: security.settings_only); no
voice, typed text or model line can."""

from __future__ import annotations

SETTING = "files_packs_off"
OFF_LINE = "That's turned off in Settings → What Oculiz can do."


def _store():
    from ... import settings

    return settings


def off() -> set[str]:
    v = _store().load().get(SETTING) or []
    return {str(x) for x in v} if isinstance(v, list) else set()


def listing() -> list[dict]:
    from .pack import packs

    out = []
    for p in packs().values():
        out.append({"id": p.id, "title": p.title, "line": p.line, "on": p.id not in off(), "asks": p.always_ask})
    return out


def set_pack(pack_id: str, on: bool) -> bool:
    from .pack import packs

    if pack_id not in packs():
        return False
    cur = off()
    cur = (cur - {pack_id}) if on else (cur | {pack_id})
    _store().save_raw({SETTING: sorted(cur)})
    return True


def pack_of(verb: str) -> str:
    from .pack import packs

    packs()
    from .pack import VERBS

    v = VERBS.get(verb)
    return v.pack if v is not None else ""
