"""F120: what a Guide plan knows about each step, so the next step can be drawn without a model call.

A plan step is the sentence the user sees. It may also carry (all optional, so an old plan of plain strings runs as
it always did):

    {"step": "Click PivotTable",        the sentence (also accepted as "text")
     "name": "PivotTable",              the name of the control to click, as the app shows it
     "expected_change": "window_opened",  what the click should do to the screen (EXPECTED_CHANGES)
     "match": "Create PivotTable",      a window title or control name that shows the change happened
     "say": "Pick where it goes."}      the short line to say when this step comes up

Only the sentence is required. `normalize` turns whatever the model wrote into (sentences, meta): the sentences are
the plan as it has always been (g.plan); meta is a parallel list of dicts (or None for a plain step) that nothing
but the instant-advance path reads."""

from __future__ import annotations

# What the user's click should do to the screen. "none" and "value_changed" stay in the same window; the rest
# change what is on screen, so the next control can't be drawn until the screen has changed.
EXPECTED_CHANGES = ("window_opened", "focus_changed", "value_changed", "control_appeared", "control_disappeared",
                    "page_changed", "none")
SAME_WINDOW = frozenset({"none", "value_changed"})
MAX_STEPS = 12
STEP_CHARS = 90


def _text(v, limit: int) -> str:
    return "" if v is None else " ".join(str(v).split())[:limit]


def expected_change(v) -> str:
    """One of EXPECTED_CHANGES, or "" when the model gave nothing usable (then nothing is assumed)."""
    s = _text(v, 40).lower().replace("-", "_").replace(" ", "_")
    return s if s in EXPECTED_CHANGES else ""


def normalize(steps) -> tuple[list[str], list[dict | None]]:
    """The plan's steps as the model wrote them (strings and/or objects) -> (sentences, meta), same length."""
    if isinstance(steps, (str, dict)):
        steps = [steps]
    if not isinstance(steps, (list, tuple)):
        return [], []
    texts: list[str] = []
    metas: list[dict | None] = []
    for raw in steps:
        meta: dict | None = None
        if isinstance(raw, dict):
            text = _text(raw.get("step") or raw.get("text"), STEP_CHARS)
            m = {"name": _text(raw.get("name"), 80), "expected_change": expected_change(raw.get("expected_change")),
                 "match": _text(raw.get("match"), 80), "say": _text(raw.get("say"), 140)}
            m = {k: v for k, v in m.items() if v}
            meta = m or None
        else:
            text = _text(raw, STEP_CHARS)
        if not text:
            continue
        texts.append(text)
        metas.append(meta)
        if len(texts) >= MAX_STEPS:
            break
    return texts, metas


def meta_for(g, n: int) -> dict | None:
    """What the plan says about step n (1-based), or None."""
    metas = getattr(g, "plan_meta", None) or []
    return metas[n - 1] if 0 < n <= len(metas) else None


def stays_in_window(meta: dict | None) -> bool:
    """True when the step's click leaves the screen where it is (so the next ring can be drawn at once)."""
    return bool(meta) and meta.get("expected_change", "") in SAME_WINDOW


def remember_target(g, n: int, fp: dict | None, name: str, screen) -> None:
    """When step n's ring is drawn: keep its fingerprint, name and last known box with the step, so the same step
    can be found again later by fingerprint (never by the box alone). Makes the step's meta if the plan had none."""
    if not (0 < n <= len(getattr(g, "plan", None) or [])) or fp is None:
        return
    metas = g.plan_meta
    while len(metas) < n:
        metas.append(None)
    meta = dict(metas[n - 1] or {})
    box = [float(v) for v in screen] if isinstance(screen, (list, tuple)) and len(screen) == 4 else None
    meta["target"] = {"fingerprint": fp, "name": _text(name, 80), "box": box}  # box: last known, screen points
    metas[n - 1] = meta
