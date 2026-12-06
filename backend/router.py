"""The Router Engine — Oculiz's brain.

Given a user query (+ optional screen/app context), decides which connected
AI tool and model should handle it, with a human-readable reason.

Two tiers, per Engineering Spec Section 04 and PRD Section 10.7-10.9:
  1. LLM router — a cheap model (Haiku / GPT-4o-mini) classifies the request
     and returns structured JSON. Used whenever at least one of those
     "router-capable" providers has a key configured. This is the accurate,
     production path.
  2. Rule-based router — deterministic keyword/heuristic classification.
     Always available, zero cost, zero dependency on any API key. Used as
     the fallback, and lets the whole routing pipeline be demonstrated and
     tested before any key is ever entered.

In both tiers, the router only ever selects a tool that is actually
connected (has a valid API key) — see PRD 8.3 "capability before provider"
and Decision 06 in the Engineering Spec.
"""

from __future__ import annotations

import json
import re

from . import capability_registry as registry
from . import config
from .models import AppContext, QueryRequest, RouteDecision, ToolName

ROUTER_SYSTEM_PROMPT = """You are Oculiz's router. Given a user query and its context, decide which \
connected AI tool and model should handle it. Output JSON only, no preamble, no markdown fences.

Connected tools and their strengths:
{capabilities}

Output format:
{{"tool": "<one of the connected tools above>", "model": "<a model from that tool>", \
"reason": "<one short sentence>", "chain": null}}

Rules:
- Only choose a tool listed as connected above. Never choose a tool marked NOT connected.
- Prefer the cheapest model that can adequately do the job; escalate to a stronger model only \
for deep reasoning, long context, or complex analysis.
- If the task needs two tools (e.g. draft a prompt, then execute it), set "chain" to an ordered \
list of tool names instead of null.
Output JSON only."""


# (regex pattern, tool, model-picker) — checked in order, first match wins.
# model-picker takes (registry profile) -> model name so it still degrades
# gracefully if the tool's model lineup ever changes.
_RULES: list[tuple[re.Pattern, ToolName, str]] = [
    # Explicit tool mentions ("use Mistral", "run this locally") win over
    # everything else — if the user named a tool, honor it same as a
    # manual override, provided it's connected (checked by the caller).
    (re.compile(r"\b(use mistral|via mistral|with mistral|on mistral)\b", re.I), "mistral", "best"),
    (re.compile(r"\b(use deepseek|via deepseek|with deepseek|on deepseek)\b", re.I), "deepseek", "best"),
    (re.compile(r"\b(run (this |it )?(locally|offline)|use ollama|via ollama|local model|on-device|"
                r"without (the )?internet)\b", re.I), "ollama", "mid"),
    (re.compile(r"\b(research|competitor|latest|news|current events|market trend|sources?)\b", re.I),
     "perplexity", "best"),
    (re.compile(r"\b(debug|fix this code|stack trace|traceback|exception|error in my code|write (a |the )?script|"
                r"function|regex|compile error)\b", re.I),
     "gpt4o", "best"),
    (re.compile(r"\b(very long|entire (document|report|book|doc)|\d+[\s-]?page|100k|whole book|"
                r"google (doc|sheet|drive|workspace))\b", re.I),
     "gemini", "best"),
    (re.compile(r"\b(deep reasoning|strategy|strategic|think through|pros and cons|trade-?offs?|board.ready)\b", re.I),
     "claude", "best"),
    (re.compile(r"\b(solve for|equation|derivative|integral|calculate|computation|prove that|proof|"
                r"algebra|calculus|probability|statistics|percent(age)?)\b|\d+\s*[+\-*/^]\s*\d+", re.I),
     "claude", "best"),
    (re.compile(r"\b(write|rewrite|draft|email|memo|summari[sz]e|proofread|edit this|linkedin post|blog post)\b", re.I),
     "claude", "mid"),
    (re.compile(r"\b(what is|who is|when did|quick question|how many|define)\b", re.I),
     "perplexity", "cheap"),
]

_VISUAL_HINT = re.compile(
    r"\b(chart|dashboard|screenshot|diagram|design|image|graph|figure|this screen|my screen|the screen|"
    r"see my screen|look at my screen|what'?s on (my |the )?screen|on my screen|on-screen|see this|look at this|"
    r"can you see)\b",
    re.I,
)


def needs_screen_capture(transcript: str) -> bool:
    """Whether this query's own wording asks Oculiz to look at the screen —
    the only trigger for actually attaching a screenshot to the outgoing
    request (PRD 8.2: explicit context, never hidden capture)."""
    return bool(_VISUAL_HINT.search(transcript))


def _pick_model(tool: ToolName, tier: str) -> str:
    profile = registry.TOOL_REGISTRY[tool]
    if tier == "cheap":
        return profile["cheapest_model"]
    if tier == "best":
        return profile["best_model"]
    # "mid" — middle of the lineup if there is one, else cheapest.
    # Ollama's "models" list is whatever the user has pulled locally, which
    # can legitimately be empty (server running, nothing pulled yet).
    models = profile["models"]
    return models[len(models) // 2] if models else ""


def _best_available(connected: list[str], preferred_order: list[ToolName]) -> ToolName | None:
    for tool in preferred_order:
        if tool in connected:
            return tool
    return connected[0] if connected else None  # type: ignore[return-value]


def rule_based_route(transcript: str, context: AppContext, connected: list[str]) -> RouteDecision:
    text = transcript.strip()
    has_visual_context = bool(_VISUAL_HINT.search(text)) or bool(context.file_name and context.app)

    desired_tool: ToolName | None = None
    tier = "mid"

    for pattern, tool, model_tier in _RULES:
        if pattern.search(text):
            desired_tool, tier = tool, model_tier
            break

    if desired_tool is None:
        # Visual context but no other strong signal -> favor a multimodal-capable tool.
        desired_tool = "claude" if has_visual_context else "claude"
        tier = "mid"

    requested_unavailable = None
    if desired_tool not in connected:
        requested_unavailable = desired_tool
        fallback = _best_available(connected, registry.FALLBACK_ORDER)
        if fallback is None:
            return RouteDecision(
                tool=desired_tool,
                model=_pick_model(desired_tool, tier),
                reason=_none_connected(),
                source="rule_based",
                connected_tools=connected,
                requested_tool_unavailable=requested_unavailable,
            )
        desired_tool = fallback

    model = _pick_model(desired_tool, tier)
    reason = _explain(text, desired_tool, has_visual_context, requested_unavailable)

    return RouteDecision(
        tool=desired_tool,
        model=model,
        reason=reason,
        source="rule_based",
        connected_tools=connected,
        requested_tool_unavailable=requested_unavailable,
    )


def _own_keys() -> bool:
    from . import edition

    return edition.own_keys()


def edition_v1_switch() -> str:
    from . import edition

    return edition.V1_SWITCH


def _none_connected() -> str:
    """F57: nothing can answer. v1 (Oculiz AI only): sign in, or it's busy."""
    if _own_keys():
        return "No AI tools are connected yet. Add an API key in Setup to run this for real."
    from . import edition, oculiz_account

    return "Sign in to Oculiz to use Oculiz AI." if not oculiz_account.signed_in() else edition.BUSY


def _explain(text: str, tool: ToolName, has_visual_context: bool, unavailable: str | None) -> str:
    base = {
        "perplexity": "This looks like a research / current-information question — routed to Perplexity for cited, up-to-date results.",
        "gpt4o": "This looks like a coding task — routed to GPT-4o.",
        "claude": "This looks like writing, analysis, or reasoning — routed to Claude.",
        "gemini": "This needs very long context or Workspace access — routed to Gemini.",
        "mistral": "Routed to Mistral.",
        "deepseek": "This looks like coding or step-by-step reasoning — routed to DeepSeek.",
        "ollama": "Routed to your local Ollama model — free and private, runs on this PC.",
    }.get(tool, f"Routed to {registry.TOOL_REGISTRY[tool]['label']}.")
    if has_visual_context:
        base += " Screen/app context will be included."
    if unavailable and _own_keys():  # F57: v1 has nothing else to connect
        base = f"Would normally route to {unavailable}, but it isn't connected yet. " + base
    return base


async def llm_route(transcript: str, context: AppContext, connected: list[str]) -> RouteDecision | None:
    """Try the LLM-based router. Returns None (caller should fall back to
    rule_based_route) if no router-capable key is configured or the call
    fails for any reason.
    """
    router_tool, router_model = _pick_router_backend(connected)
    if router_tool is None:
        return None

    context_lines = []
    if context.app:
        context_lines.append(f"Active app: {context.app}")
    if context.window_title:
        context_lines.append(f"Window title: {context.window_title}")
    if context.file_name:
        context_lines.append(f"Attached file: {context.file_name}")
    if context.url:
        context_lines.append(f"Browser URL: {context.url}")
    if context.pasted_text:
        snippet = context.pasted_text[:500]
        context_lines.append(f"Pasted text: {snippet}")

    user_payload = {
        "transcript": transcript,
        "app_context": context_lines or None,
        "connected_tools": connected,
    }

    system = ROUTER_SYSTEM_PROMPT.format(capabilities=await registry.capability_summary_for_prompt())
    messages = [{"role": "user", "content": json.dumps(user_payload)}]

    from .clients import ModelClientError, get_client

    try:
        client = get_client(router_tool)
        raw = ""
        async for chunk in client.complete(model=router_model, messages=messages, system=system):
            raw += chunk
        parsed = _parse_router_json(raw)
        if parsed is None:
            return None

        tool = parsed.get("tool")
        model = parsed.get("model")
        reason = parsed.get("reason", "")
        chain = parsed.get("chain")

        if tool not in connected or tool not in registry.TOOL_REGISTRY:
            # Router hallucinated a disconnected (or nonexistent) tool — fall back safely.
            return None

        # Small/local router models in particular can hallucinate a model
        # name that isn't real for the chosen tool (e.g. echoing the tool
        # name itself back as the model) — never trust it blindly.
        valid_models = registry.TOOL_REGISTRY[tool]["models"]
        if model not in valid_models:
            model = registry.TOOL_REGISTRY[tool]["best_model"]

        return RouteDecision(
            tool=tool,
            model=model or registry.TOOL_REGISTRY[tool]["best_model"],
            reason=reason or "Selected by the LLM router.",
            chain=chain,
            source="llm_router",
            connected_tools=connected,
        )
    except ModelClientError:
        return None


def _pick_router_backend(connected: list[str]) -> tuple[ToolName | None, str]:
    """Prefer the cheapest configured cloud provider to act as the router
    model itself — any real cloud model classifies a request far more
    reliably than a small local one. Only fall back to a local Ollama model
    as Oculiz's built-in router brain if no cloud key at all is configured —
    this is what makes automatic routing work with zero API keys and zero
    cost, not just zero-key *execution* (which Ollama already covered)."""
    if config.get_key("anthropic"):
        return "claude", "claude-haiku-4-5-20251001"
    if config.get_key("openai"):
        return "gpt4o", "gpt-4o-mini"
    if config.get_key("google"):
        return "gemini", "gemini-flash-latest"
    if config.get_key("mistral"):
        return "mistral", "mistral-small-latest"
    if config.get_key("deepseek"):
        return "deepseek", "deepseek-chat"
    if config.get_key("openrouter"):
        # Its free models classify for nothing, which beats spending a
        # local model's CPU (and accuracy) on the routing decision.
        return "openrouter", registry.TOOL_REGISTRY["openrouter"]["cheapest_model"]
    if "ollama" in connected:
        return "ollama", registry.TOOL_REGISTRY["ollama"]["cheapest_model"]
    return None, ""


def _parse_router_json(raw: str) -> dict | None:
    raw = raw.strip()
    # Strip accidental markdown fences.
    raw = re.sub(r"^```(json)?|```$", "", raw.strip(), flags=re.I | re.M).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    return None


def _skip_dead(decision: RouteDecision, connected: list[str]) -> RouteDecision:
    """Don't start with a model we already know is out of quota or hanging
    (remembered across the app, see companion.brain): its fast sibling, or
    the next connected AI."""
    try:
        from .companion import brain
    except Exception:
        return decision
    if not decision.tool or brain._usable(decision.tool, decision.model or ""):
        return decision
    if decision.tool == "gemini":
        # Flash busy: Flash-Lite is fast and usually has room.
        for g in brain.GEMINI_LADDER:
            if g != decision.model and brain._usable("gemini", g):
                return decision.model_copy(update={"model": g})
    profile = registry.TOOL_REGISTRY.get(decision.tool, {})
    cheap = profile.get("cheapest_model")
    if cheap and cheap != decision.model and brain._usable(decision.tool, cheap):
        return decision.model_copy(update={"model": cheap})
    for tool in registry.FALLBACK_ORDER:
        if tool in connected and tool != decision.tool:
            model = registry.TOOL_REGISTRY[tool]["best_model"]
            if model and brain._usable(tool, model):
                label = profile.get("label", decision.tool)
                return decision.model_copy(update={
                    "tool": tool, "model": model,
                    "reason": f"{label} is out of capacity right now, so {registry.TOOL_REGISTRY[tool]['label']} answers."})
    return decision


async def route(request: QueryRequest, fast: bool = False) -> RouteDecision:
    connected = await registry.connected_tools()
    if "openrouter" in connected:
        # Warm the live catalogue so the profile's cheapest/best/shortlist
        # models exist before anything reads them (routing prompt, router
        # brain, manual override). Cached after the first call.
        await registry.openrouter_catalogue()
    # An explicitly attached image (the composer's "+" picker) or live
    # screen-share frames are an even stronger signal than a "see my screen"
    # phrase — always route to a vision-capable tool for them, regardless of
    # wording.
    needs_image = (
        bool(request.attached_image_b64)
        or bool(request.attached_images_b64)
        or needs_screen_capture(request.transcript)
    )

    if request.user_override_tool:
        tool = request.user_override_tool
        if tool not in connected:
            profile = registry.TOOL_REGISTRY[tool]
            not_connected_reason = (
                f"You selected {profile['label']} manually, but Ollama isn't running — start it and pull a model."
                if not profile["requires_key"]
                else f"You selected {profile['label']} manually, but it isn't connected yet — add its API key in Setup."
            ) if _own_keys() else edition_v1_switch()
            return RouteDecision(
                tool=tool,
                model=request.user_override_model or profile["best_model"] or "",
                reason=not_connected_reason,
                source="manual_override",
                connected_tools=connected,
                requested_tool_unavailable=tool,
            )
        return RouteDecision(
            tool=tool,
            model=request.user_override_model or registry.TOOL_REGISTRY[tool]["best_model"],
            reason="Manually selected by you.",
            source="manual_override",
            connected_tools=connected,
            needs_image=needs_image and tool in registry.VISION_CAPABLE_ORDER,
        )

    decision = None
    # The rule-based choice is instant; an extra AI call just to pick the AI
    # cost 2-8 s before every answer. It only runs when the user asks for it
    # (settings: router_mode = "smart").
    from . import settings as _settings

    smart = (_settings.load_all().get("router_mode") or "instant") == "smart"
    if smart and len(connected) > 1 and not fast:
        # With only one connected tool there's nothing to actually choose
        # between — skip the extra LLM-router inference call entirely
        # (meaningful latency on a local Ollama-only setup, where the
        # router call and the real answer both compete for the same CPU).
        # `fast` (voice turns) skips this tier unconditionally too: it's a
        # whole extra network round-trip before the real answer even starts,
        # and the deterministic rule-based tier already picks a sensible
        # connected tool via FALLBACK_ORDER — worth the small accuracy
        # trade-off for a voice conversation that needs to feel instant.
        decision = await llm_route(request.transcript, request.context, connected)
    if decision is None:
        decision = rule_based_route(request.transcript, request.context, connected)
    decision = _skip_dead(decision, connected)

    if needs_image and decision.tool not in registry.VISION_CAPABLE_ORDER:
        vision_tool = _best_available(connected, registry.VISION_CAPABLE_ORDER)
        if vision_tool:
            vision_model = await registry.vision_model_for(vision_tool)
            decision = RouteDecision(
                tool=vision_tool,
                model=vision_model,
                reason=f"This needs to see your screen — routed to {registry.TOOL_REGISTRY[vision_tool]['label']}, "
                       "which can view images.",
                source=decision.source,
                connected_tools=connected,
            )
        # else: no vision-capable tool connected — decision stands as-is,
        # main.py's screen-capture step will just skip attaching an image
        # since decision.needs_image stays False below.

    if needs_image and decision.tool in registry.VISION_CAPABLE_ORDER:
        # The tool can see, but the model it picked may not: Ollama,
        # OpenRouter and Oculiz Pro all expose a mix of text-only and
        # image-capable models, and the correction above only ever swaps
        # the *tool*. Without this a screenshot reaches a text-only model.
        if not await registry.model_can_see(decision.tool, decision.model):
            better = await registry.vision_model_for(decision.tool)
            if better:
                decision.model = better

    decision.needs_image = needs_image and decision.tool in registry.VISION_CAPABLE_ORDER
    return decision
