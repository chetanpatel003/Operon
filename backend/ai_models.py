"""Oculiz AI's model line-up: ten real models from six makers, all served by
the Oculiz server, open to every plan (usage is capped by credits).

Every label here is the model that actually answers: the server reports the
model it really used, and the app shows that, including when it had to fall
back to another one.

Auto (the default) picks per question: screens and images to a model that can
see, code to the coder, hard reasoning to the big thinker, everything else to
the fastest strong model.
"""

from __future__ import annotations

import re

# key -> details. `credits` is the per-message multiplier (1 = a normal ask).
# `level`: lite < fast < balanced < strong < strongest.
MODELS: dict[str, dict] = {
    "claude-haiku-5.5": {
        "name": "Claude Haiku 5.5", "maker": "Anthropic", "logo": "claude-color.svg", "level": "strong",
        "speed": "fast", "credits": 1, "vision": True,
        "tags": ["Auto's first choice", "Sees screens"],
        "best": "Everything: quick answers, screens, files and doing things",
        "note": "What Auto uses first.",
    },
    "llama-3.3-70b": {
        "name": "Llama 3.3 70B", "maker": "Meta", "logo": "meta-color.svg", "level": "strong",
        "speed": "fastest", "credits": 1, "vision": False,
        "tags": ["Strong", "Fastest"],
        "best": "Writing, explanations, emails and everyday chat",
        "note": "The quickest strong model. Can't see images.",
    },
    "llama-4-scout": {
        "name": "Llama 4 Scout", "maker": "Meta", "logo": "meta-color.svg", "level": "balanced",
        "speed": "fast", "credits": 1, "vision": True,
        "tags": ["Sees screens", "Fast"],
        "best": "Questions about your screen, images and quick answers",
        "note": "Fast and sees images. Good all-rounder, lighter on deep reasoning.",
    },
    "gpt-oss-120b": {
        "name": "GPT-OSS 120B", "maker": "OpenAI", "logo": "openai.svg", "level": "strongest",
        "speed": "slower", "credits": 3, "vision": False,
        "tags": ["Strongest", "Deep thinker"],
        "best": "Hard problems: analysis, maths, planning, tricky decisions",
        "note": "OpenAI's open model. Thinks before answering, so it's slower and uses 3x credits.",
    },
    "gpt-oss-20b": {
        "name": "GPT-OSS 20B", "maker": "OpenAI", "logo": "openai.svg", "level": "balanced",
        "speed": "fast", "credits": 1, "vision": False,
        "tags": ["Balanced", "Reasons"],
        "best": "Quick reasoning, summaries and step-by-step answers",
        "note": "A lighter thinker from OpenAI: good reasoning at normal cost.",
    },
    "qwen-3.8-27b": {
        "name": "Qwen 3.8 27B", "maker": "Qwen (Alibaba)", "logo": "qwen-color.svg", "level": "strong",
        "speed": "medium", "credits": 2, "vision": True,
        "tags": ["Strong", "Sees screens", "Detailed"],
        "best": "Detailed screen help, documents and many languages",
        "note": "Very thorough and sees images, a little slower. 2x credits.",
    },
    "qwen-coder-32b": {
        "name": "Qwen 2.5 Coder 32B", "maker": "Qwen (Alibaba)", "logo": "qwen-color.svg", "level": "strong",
        "speed": "medium", "credits": 2, "vision": False,
        "tags": ["Code specialist"],
        "best": "Code, formulas, SQL, scripts and debugging",
        "note": "Built for code. Not the best pick for general chat. 2x credits.",
    },
    "mistral-small-3.1": {
        "name": "Mistral Small 3.1", "maker": "Mistral AI", "logo": "mistral-color.svg", "level": "balanced",
        "speed": "medium", "credits": 1, "vision": True,
        "tags": ["Balanced", "Polished writing"],
        "best": "Polished writing and European languages",
        "note": "Elegant writer. Sees images, but slow on screenshots.",
    },
    "gemini-flash-lite": {
        "name": "Gemini Flash-Lite", "maker": "Google", "logo": "gemini-color.svg", "level": "fast",
        "speed": "fast", "credits": 1, "vision": True,
        "tags": ["Sees screens", "Fast"],
        "best": "Screen questions, quick facts and short answers",
        "note": "Google's quick model. Great at reading screens, light on long writing.",
    },
    "gemini-flash": {
        "name": "Gemini Flash", "maker": "Google", "logo": "gemini-color.svg", "level": "strong",
        "speed": "fast", "credits": 2, "vision": True,
        "tags": ["Strong", "Sees screens"],
        "best": "Guiding you through apps, detailed screen help, research",
        "note": "Google's strong all-rounder with excellent vision. 2x credits.",
    },
    "granite-micro": {
        "name": "Granite 4.0 Micro", "maker": "IBM", "logo": "", "level": "lite",
        "speed": "fastest", "credits": 1, "vision": False,
        "tags": ["Lite", "Very fast"],
        "best": "Tiny tasks: quick rewrites, short replies, simple lists",
        "note": "A small, very fast model. Weak for anything heavy: use a stronger one for real work.",
    },
}

LEVELS = ("lite", "fast", "balanced", "strong", "strongest")
VISION_DEFAULT = "gemini-flash-lite"
VISION_BACKUP = "llama-4-scout"
TEXT_DEFAULT = "llama-3.3-70b"


# Which models the Oculiz server can serve right now (from its /ai/v1/models),
# refreshed every few minutes. Unknown = assume available (older servers).
_status: dict = {"at": 0.0, "status": {}, "resets_at": 0}
STATUS_TTL_S = 180


def refresh_status(force: bool = False) -> dict:
    import time

    if not force and time.time() - _status["at"] < STATUS_TTL_S:
        return _status
    known = bool(_status["status"])
    _status["at"] = time.time()  # even on failure: don't hammer a server that's down
    if known and not force:  # what it said a few minutes ago will do: ask again without keeping the question waiting
        import threading

        threading.Thread(target=refresh_status, args=(True,), daemon=True).start()
        return _status
    try:
        import httpx

        from . import oculiz_account

        if not oculiz_account.signed_in():
            return _status
        r = httpx.get(oculiz_account.server_url() + "/ai/v1/models", timeout=4,
                      headers={"authorization": "Bearer " + (oculiz_account.get_token() or "")})
        if r.status_code == 200:
            d = r.json()
            if isinstance(d.get("status"), dict):
                _status["status"] = d["status"]
                _status["resets_at"] = d.get("resets_at", 0)
            _status["auto"] = d.get("auto") is True
            _status["kinds"] = [k for k in d.get("kinds") or [] if isinstance(k, str)]
    except Exception:
        pass
    return _status


def has_kind(kind: str) -> bool:
    """The server has this route (it lists it in /ai/v1/models): a route it doesn't know is never asked for."""
    refresh_status()
    return kind in (_status.get("kinds") or [])


def server_auto() -> bool:
    """On Auto the server chooses the model (Haiku first, worker AI_MODELS_FIRST): send "oculiz-ai", never a name."""
    return bool(_status.get("auto"))


def available(key: str) -> bool:
    st = _status["status"].get(key)
    return st is None or bool(st.get("ok"))


def note_unavailable(key: str, why: str = "daily_limit") -> None:
    """The server just said this model can't answer (e.g. today's allowance is used up)."""
    if key in MODELS:
        _status["status"][key] = {"ok": False, "why": why}


def first_available(*keys: str) -> str:
    for k in keys:
        if available(k):
            return k
    return keys[0]


def is_model(key: str | None) -> bool:
    return bool(key) and key in MODELS


def label(key: str) -> str:
    m = MODELS.get(key or "")
    return m["name"] if m else (key or "Oculiz AI")


def public(key: str) -> dict:
    m = MODELS[key]
    return {"key": key, **m}


def catalog() -> list[dict]:
    out = []
    for k in MODELS:
        st = _status["status"].get(k) or {"ok": True}
        out.append({**public(k), "available": bool(st.get("ok")), "why": st.get("why", "")})
    return out


_CODE = re.compile(r"```|\b(code|python|javascript|typescript|java|c\+\+|c#|rust|golang|sql|regex|bug|error|traceback|"
                   r"exception|function|script|compile|api|json|html|css|react|formula|vba|macro|powershell|bash)\b", re.I)
_HARD = re.compile(r"\b(prove|derive|calculate|solve|optimi[sz]e|analy[sz]e|analysis|compare|trade-?offs?|strategy|"
                   r"plan (?:for|my|a)|step[- ]by[- ]step|reason|math|equation|probability|statistics|forecast|"
                   r"business plan|financial model|pros and cons|decide|decision)\b", re.I)


def auto_pick(text: str, has_image: bool = False) -> tuple[str, str]:
    """(model key, why) for a question, when the user left it on Auto."""
    t = text or ""
    if has_image:
        k = first_available(VISION_DEFAULT, "gemini-flash", VISION_BACKUP, "qwen-3.8-27b", "mistral-small-3.1")
        return k, "It needs to see an image or your screen, so a vision model answers."
    if _CODE.search(t):
        k, why = "qwen-coder-32b", "It's about code, so the code specialist answers."
    elif _HARD.search(t) and len(t) > 60:
        k, why = "gpt-oss-120b", "It needs careful reasoning, so the strongest thinker answers."
    elif _HARD.search(t):
        k, why = "gpt-oss-20b", "It needs a bit of reasoning, so a fast thinker answers."
    else:
        k, why = TEXT_DEFAULT, "A general question, so the fastest strong model answers."
    if not available(k):
        alt = first_available(TEXT_DEFAULT, "gemini-flash", "gemini-flash-lite", "gpt-oss-20b", "mistral-small-3.1")
        if alt != k and available(alt):
            return alt, f"{label(k)} isn't available right now, so {label(alt)} answers."
    return k, why


def for_image(key: str) -> str:
    """The model to use when there's an image: the chosen one if it can see, else a vision model."""
    if MODELS.get(key, {}).get("vision") and available(key):
        return key
    return first_available(VISION_DEFAULT, "gemini-flash", VISION_BACKUP, "qwen-3.8-27b", "mistral-small-3.1")
