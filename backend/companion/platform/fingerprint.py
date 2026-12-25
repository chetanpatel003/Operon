"""Fingerprints (C2): how a control is found again on a later look, by role,
name and place in the tree, never by a saved pixel position.

    fp = fingerprint(control)            {"role", "name", "path"}
    hit = find(fp, fresh_controls)       (control, score) or None below THRESHOLD

A path is a list of segments "role:index" (index among siblings with the same
role) from the window down, with the app's name first. Backends that walk a
tree give each control its real path; for a flat list (recorded fixtures,
older snapshots) `tag_paths` gives the order among same-role controls of that
window. Boxes are never compared.
"""

from __future__ import annotations

from difflib import SequenceMatcher

from ...same_name import words as name_words

THRESHOLD = 0.6
NAME_WEIGHT = 0.65
PATH_WEIGHT = 0.35


def tag_paths(elements: list[dict], window: dict | None) -> list[dict]:
    """Give each control without a tree path one from its order in the
    window's list ("Finder", "button:3"). Changes the dicts in place."""
    app = str((window or {}).get("app") or (window or {}).get("process") or "")
    seen: dict[str, int] = {}
    for e in elements:
        kind = str(e.get("kind") or "")
        i = seen.get(kind, 0)
        seen[kind] = i + 1
        if not e.get("path"):
            e["path"] = [app, f"{kind}:{i}"]
    return elements


def fingerprint(control: dict) -> dict:
    return {"role": str(control.get("kind") or control.get("role") or ""),
            "name": str(control.get("name") or ""),
            "path": list(control.get("path") or [])}


def _norm(name: str) -> str:
    return " ".join(name_words(name))


def name_score(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a and not b:
        return 0.5  # two unnamed fields: the path decides
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    wa, wb = set(a.split()), set(b.split())
    overlap = len(wa & wb) / max(len(wa), len(wb))
    contained = 0.85 if (a in b or b in a) else 0.0
    return max(ratio, overlap, contained)


def _segment(a: str, b: str) -> float:
    if a == b:
        return 1.0
    ka, _, ia = a.rpartition(":")
    kb, _, ib = b.rpartition(":")
    if not ka or ka != kb:
        return 0.0
    try:
        d = abs(int(ia) - int(ib))
    except ValueError:
        return 0.5
    return 0.75 if d == 1 else 0.5  # a sibling was inserted or removed nearby


def path_score(a: list, b: list) -> float:
    if not a or not b:
        return 0.5
    n = max(len(a), len(b))
    return sum(_segment(str(x), str(y)) for x, y in zip(a, b)) / n


def score(fp: dict, control: dict) -> float:
    if str(control.get("kind") or control.get("role") or "") != fp.get("role"):
        return 0.0  # a different kind of control is never the same one
    return round(NAME_WEIGHT * name_score(fp.get("name", ""), str(control.get("name") or ""))
                 + PATH_WEIGHT * path_score(fp.get("path") or [], list(control.get("path") or [])), 3)


def best(fp: dict | None, controls: list[dict]) -> tuple[dict | None, float]:
    """The best-matching control and its score, whatever the score (0.0 and
    None when nothing shares the role)."""
    if not fp or not fp.get("role"):
        return None, 0.0
    top, top_s = None, 0.0
    for c in controls:
        s = score(fp, c)
        if s > top_s:
            top, top_s = c, s
    return top, top_s


def find(fp: dict | None, controls: list[dict], threshold: float = THRESHOLD) -> tuple[dict, float] | None:
    """The control that best matches the fingerprint, with its score; None
    when nothing scores at least `threshold`."""
    top, top_s = best(fp, controls)
    return (top, top_s) if top is not None and top_s >= threshold else None
