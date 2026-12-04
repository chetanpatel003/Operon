"""Ollama — a local model runtime. Not an API provider: no key, no account,
no network call ever leaves this machine. If the user has Ollama installed
and running (https://ollama.com, free), Oculiz can route to whatever
models they've pulled locally (Mistral, DeepSeek-R1, Llama, Qwen, Phi,
Gemma, ...). This is the genuinely-zero-setup "connect any AI tool without
an API key" option: it can't be an OAuth/API-key connect because there is
no remote account at all.
"""

from __future__ import annotations

import json
from typing import AsyncIterator

from .base import ModelClient, ModelClientError, normalize_images

BASE_URL = "http://127.0.0.1:11434"


async def is_running() -> bool:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=0.6) as client:
            r = await client.get(f"{BASE_URL}/api/tags")
            return r.status_code == 200
    except httpx.HTTPError:
        return False


async def list_models() -> list[str]:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            r = await client.get(f"{BASE_URL}/api/tags")
            r.raise_for_status()
            data = r.json()
            return [m["name"] for m in data.get("models", [])]
    except httpx.HTTPError:
        return []


class OllamaClient(ModelClient):
    provider_name = "ollama"
    # Whether this actually works depends on which model is pulled (llava,
    # qwen2-vl, etc. support it; most text models will just ignore the
    # field or reply as if no image was sent — there's no local way to know
    # which without inspecting model metadata Ollama doesn't expose here).
    supports_vision = True

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None, options: dict | None = None,
    ) -> AsyncIterator[str]:
        """`options`: Ollama model options for this call (the companion's Query
        turns ask for a larger num_ctx); the app's other callers send none."""
        import httpx

        images = normalize_images(image_b64, images_b64)
        full_messages = ([{"role": "system", "content": system}] if system else []) + messages
        if images and full_messages:
            full_messages = [*full_messages[:-1], {**full_messages[-1], "images": images}]
        payload = {"model": model, "messages": full_messages, "stream": True}
        if options:
            payload["options"] = dict(options)

        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", f"{BASE_URL}/api/chat", json=payload) as response:
                    if response.status_code == 404:
                        raise ModelClientError(
                            "ollama",
                            f"Model '{model}' isn't pulled locally. Run: ollama pull {model}",
                        )
                    if response.status_code == 400 and images:
                        raise ModelClientError(
                            "ollama",
                            f"'{model}' doesn't support images — pull a vision model (e.g. \"ollama pull llava\") "
                            "to let Ollama see your screen.",
                            is_vision_unsupported=True,
                        )
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        chunk = json.loads(line)
                        content = chunk.get("message", {}).get("content")
                        if content:
                            yield content
                        if chunk.get("done"):
                            break
        except httpx.ConnectError as e:
            raise ModelClientError("ollama", f"Ollama isn't reachable at {BASE_URL} ({e}). Is it running?") from e
        except httpx.HTTPStatusError as e:
            raise ModelClientError("ollama", f"Ollama rejected the request: {e}") from e
        except httpx.HTTPError as e:
            raise ModelClientError("ollama", str(e)) from e
