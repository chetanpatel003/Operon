"""Oculiz AI: the free built-in AI, served by the Oculiz server.

Works out of the box (guest pass) or with an Oculiz account, no key needed.
OpenAI-compatible: the server relays to a free vision model and enforces the
daily allowance (an "ask" counts 1, dictation 0.25, background jobs 0.2).
"""

from __future__ import annotations

from typing import AsyncIterator

from .. import oculiz_account
from .base import ModelClient, ModelClientError, ended_from, normalize_images, provider_of, usage_from
from .openai_client import _retry_after_seconds
from .base import image_mime


class OculizAIClient(ModelClient):
    provider_name = "oculiz_ai"
    supports_vision = True
    kind = "ask"
    answered_by = ""      # the model key the server reports (empty on older servers)
    files_pin = ""         # step 11: x-oculiz-files-pin ("applied: <model>" / "ignored: <reason>")
    answered_provider = ""  # 22 Dec: where OpenRouter sent the call (its prompt cache is per provider)
    answered_version = ""  # F82: the model the provider says answered (a dated id, where an alias was asked for)
    # Phase 8 step 11: the Files bake-off's x-oculiz-files-model / x-oculiz-files-thinking. Set only by
    # tests/files_terminal_eval.py, never by the app; the worker honours them only for AI_EVAL_ACCOUNTS.
    eval_headers: dict = {}
    credits_used = 0.0
    http_status: int | None = None  # F102: the last call's HTTP status (for the Files trace)
    busy_reason = ""  # UIX-R R5.4: a pinned eval call's x-oculiz-busy-reason (the worker sends it to eval accounts only)
    error_code = ""  # UIX-R R6.2: the worker's error code on a failed call (busy, daily_cap, credit_limit, daily_limit)

    def _note_failure(self, e) -> None:
        """The worker's busy reason header and error code, as short codes only (never the message)."""
        eh = getattr(getattr(e, "response", None), "headers", None)
        self.busy_reason = _code(eh.get("x-oculiz-busy-reason") if eh is not None else "")
        self.error_code = _code(getattr(e, "code", "") or "")

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None, max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        self.http_status, self.busy_reason, self.error_code, self.ended = None, "", "", ""
        token = oculiz_account.get_token() if oculiz_account.signed_in() else None
        if not token:
            raise ModelClientError(self.provider_name, "Sign in to Oculiz to use Oculiz AI.")
        from openai import APIError, AsyncOpenAI, RateLimitError

        images = normalize_images(image_b64, images_b64)
        headers = {"x-oculiz-kind": self.kind}
        from .. import ai_models

        if ai_models.is_model(model):
            headers["x-oculiz-picked"] = "1"  # the user's choice: it goes before the server's own first choice
        if self.kind in ("files", "autopilot_decide") and self.eval_headers:  # eval tools only (UIX-T T2: Decide's pin)
            headers.update(self.eval_headers)
        if images:
            from .thinking import screen_level

            level = screen_level()
            if level:
                headers["x-oculiz-screen-thinking"] = level  # F49: the worker passes it to Gemini, screen turns only
        from .oculiz_conn import http_client

        # F59: one kept-alive connection across turns (opened early by warm()).
        client = AsyncOpenAI(api_key=token, base_url=oculiz_account.server_url() + "/ai/v1",
                             default_headers=headers, http_client=http_client())
        full = ([{"role": "system", "content": system}] if system else []) + messages
        if images and full:
            last = full[-1]
            full = [*full[:-1], {**last, "content": [
                {"type": "text", "text": last.get("content", "")},
                *[{"type": "image_url", "image_url": {"url": f"data:{image_mime(i)};base64,{i}"}} for i in images],
            ]}]
        try:
            # `model` is a model-picker key (see ai_models), or "oculiz-ai" for the server's own pick.
            # include_usage: the server relays OpenRouter's and Gemini's usage chunk (its Workers AI path sends none).
            raw = await client.chat.completions.with_raw_response.create(model=model or "oculiz-ai", messages=full, stream=True,
                                                                         stream_options={"include_usage": True},
                                                                         **({"max_tokens": max_tokens} if max_tokens else {}))
            # The server names the model that really answered (it may have had to fall back).
            self.answered_by = raw.headers.get("x-oculiz-model-key") or ""
            self.files_pin = raw.headers.get("x-oculiz-files-pin") or ""  # step 11: the worker's pin diagnostic
            self.http_status = getattr(raw, "status_code", None)  # F102: kept in the Files trace
            try:
                self.credits_used = float(raw.headers.get("x-oculiz-credits") or 0)
            except ValueError:
                self.credits_used = 0.0
            try:  # 22 Dec: the same call's price before the model's multiplier (absent from an older server)
                base = raw.headers.get("x-oculiz-credits-base")
                self.credits_base = float(base) if base not in (None, "") else None
            except ValueError:
                self.credits_base = None
            stream = raw.parse()
            self.usage, finish = None, None
            self.answered_version = ""
            self.answered_provider = ""
            async for chunk in stream:
                if not self.answered_provider:
                    self.answered_provider = provider_of(chunk)
                if not self.answered_version and getattr(chunk, "model", None):
                    self.answered_version = str(chunk.model)[:120]  # F82: the provider's own model field
                if getattr(chunk, "usage", None):
                    self.usage = usage_from(chunk.usage)
                finish = (getattr(chunk.choices[0], "finish_reason", None) if chunk.choices else None) or finish
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
            self.ended = ended_from(finish, self.usage)
        except RateLimitError as e:
            self.http_status = getattr(e, "status_code", None)
            self._note_failure(e)  # R6.2: a 429 (the account's credits or daily cap) says which, too
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError(self.provider_name, _detail(e), is_quota_error=True,
                                   retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            self.http_status = getattr(e, "status_code", None)
            self._note_failure(e)
            if getattr(e, "status_code", None) == 401:
                await oculiz_account.on_unauthorized("/ai/v1/chat/completions", _detail(e))
            if getattr(e, "status_code", None) == 503:
                from .. import ai_models

                ai_models._status["at"] = 0.0  # the server's line-up changed: re-check before the next pick
            raise ModelClientError(self.provider_name, _detail(e)) from e


def _detail(e: Exception) -> str:
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error") if isinstance(body.get("error"), dict) else None
        msg = (err or {}).get("message") or body.get("detail")
        if msg:
            return str(msg)
    return str(e)


def _code(v) -> str:
    """A short lower-case code (letters, digits, _), else "": nothing else from a failed reply is kept."""
    import re

    v = str(v or "").strip().lower()
    return v if re.fullmatch(r"[a-z0-9_]{1,40}", v) else ""
