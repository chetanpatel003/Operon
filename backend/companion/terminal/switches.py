"""Phase 8 (step i): Settings → What Oculiz can do. One switch per pack (P1-P4
in this phase). P1 and P2 are on; P3 and P4 are on but always ask first.
A turned-off pack refuses with "That's turned off in Settings → What Oculiz
can do" and a button to open it. Only a click in Settings changes a switch
(the route takes the Settings window's key: security.settings_only); no
voice, typed text or model line can."""

from __future__ import annotations

SETTING = "files_packs_off"
SETTING_ON = "files_packs_on"  # packs that start off (default_on=False) and the user turned on
OFF_LINE = "That's turned off in Settings → What Oculiz can do."


def _store():
    from ... import settings

    return settings


def _ids(key: str) -> set[str]:
    v = _store().load().get(key) or []
    return {str(x) for x in v} if isinstance(v, list) else set()


def off() -> set[str]:
    """Packs turned off: by the user, or off by default and never turned on (F112: P11)."""
    from .pack import packs

    default_off = {p.id for p in packs().values() if not p.default_on} - _ids(SETTING_ON)
    return _ids(SETTING) | default_off


def locked(pack_id: str) -> bool:
    """A pack its switch can't turn on yet (F112: P11 until a sandbox design is approved)."""
    if pack_id != "P11":
        return False
    from .packs import p11_scripts

    return not p11_scripts.APPROVED


def listing() -> list[dict]:
    from .pack import packs

    out = []
    for p in packs().values():
        out.append({"id": p.id, "title": p.title, "line": p.line, "on": p.id not in off(), "asks": p.always_ask,
                    **({"locked": True} if locked(p.id) else {})})
    return out


def set_pack(pack_id: str, on: bool) -> bool:
    from .pack import packs

    if pack_id not in packs() or (on and locked(pack_id)):
        return False
    cur, ons = _ids(SETTING), _ids(SETTING_ON)
    cur = (cur - {pack_id}) if on else (cur | {pack_id})
    ons = (ons | {pack_id}) if on else (ons - {pack_id})
    _store().save_raw({SETTING: sorted(cur), SETTING_ON: sorted(ons)})
    return True


def pack_of(verb: str) -> str:
    from .pack import packs

    packs()
    from .pack import VERBS

    v = VERBS.get(verb)
    return v.pack if v is not None else ""
