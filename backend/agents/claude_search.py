"""A web search on the user's own Anthropic key: Claude's server-side web search tool.

Used by jobs.search() when the user has added an Anthropic key (Settings → AI keys). The search runs on
Anthropic's servers; Oculiz gets the answer and the source URLs. Never called without the user's key.
"""

from __future__ import annotations

from .. import model_config

PROMPT = ("Search the web and answer concisely with the key facts, numbers and dates (today's, if the question is "
          "about now). List every source URL you used at the end.\n\nQuery: {query}")
MAX_RESUMES = 4  # a server-side search loop that pauses (pause_turn) is resumed at most this often


async def search(key: str, query: str) -> str:
    """The answer with its sources, or "search failed: ..." (never raises)."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=key, max_retries=1, timeout=60.0)
    model = model_config.get("jobs_web_search_anthropic")
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 3}]
    messages: list = [{"role": "user", "content": PROMPT.format(query=query)}]
    container = None
    try:
        for _ in range(MAX_RESUMES + 1):
            extra = {"container": container} if container else {}
            r = await client.beta.messages.create(
                model=model, max_tokens=4000, messages=messages, tools=tools,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **extra)
            if getattr(r, "container", None) is not None and getattr(r.container, "id", None):
                container = r.container.id
            if r.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": r.content})
    except anthropic.AuthenticationError:
        return "search failed: the Anthropic key was refused"
    except anthropic.RateLimitError:
        return "search failed: the Anthropic key is over its rate limit"
    except anthropic.APIStatusError as e:
        return f"search failed: Anthropic said {e.status_code}"
    except anthropic.APIConnectionError:
        return "search failed: couldn't reach Anthropic"
    if r.stop_reason == "refusal":
        return "search failed: the model declined this search"
    return answer_of(r.content)


def answer_of(content) -> str:
    """The text blocks, then the URLs the search returned and the text cited (deduplicated, in order)."""
    texts, urls = [], []
    for b in content or []:
        kind = getattr(b, "type", "")
        if kind == "text":
            texts.append(getattr(b, "text", "") or "")
            for c in getattr(b, "citations", None) or []:
                u = getattr(c, "url", None)
                if u:
                    urls.append(u)
        elif kind == "web_search_tool_result":
            results = getattr(b, "content", None)
            if isinstance(results, list):  # a list is results; an object is an error
                urls.extend(getattr(x, "url", "") for x in results if getattr(x, "url", ""))
    text = "".join(texts).strip()
    seen = list(dict.fromkeys(u for u in urls if u))
    if seen and not all(u in text for u in seen[:3]):
        text += "\n\nSources:\n" + "\n".join(f"- {u}" for u in seen[:6])
    return text or "search failed: no answer"
