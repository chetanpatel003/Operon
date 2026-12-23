"""Shared data models for the Oculiz router engine."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from . import config

ToolName = Literal[
    "claude", "gpt4o", "perplexity", "gemini", "mistral", "deepseek", "ollama", "openrouter", "oculiz_pro",
    "oculiz_ai", "grok", "groq",
]


class AppContext(BaseModel):
    app: Optional[str] = None
    window_title: Optional[str] = None
    pasted_text: Optional[str] = None
    file_name: Optional[str] = None
    url: Optional[str] = None


class QueryRequest(BaseModel):
    # Prior turns of this conversation, oldest first — the model sees the
    # thread, not just the current message.
    history: Optional[list[ConversationMessage]] = None
    transcript: str
    context: AppContext = Field(default_factory=AppContext)
    user_override_tool: Optional[ToolName] = None
    user_override_model: Optional[str] = None
    dry_run: bool = False  # route only, do not call the model
    attached_image_b64: Optional[str] = None  # user-attached image (the "+" picker), not a screen capture
    # Several images together — live screen-share keyframes (Excel then
    # PowerPoint, etc.). Takes precedence over attached_image_b64 for routing
    # (any non-empty list means "this needs a vision-capable model").
    attached_images_b64: Optional[list[str]] = None
    image_labels: Optional[list[str]] = None  # human labels for each image ("2s ago: Excel", "now: PowerPoint")
    library_ids: Optional[list[str]] = None  # files sent with this message, kept in the Library (for the Activity log)
    expert_id: Optional[str] = None  # answer as one of Oculiz's Experts (hub.EXPERTS)
    project_id: Optional[str] = None  # a chat inside a Project: its instructions and files come along
    app_slug: Optional[str] = None  # the user picked a connected app (+ menu): this is a task in that app


class VoiceSessionRequest(BaseModel):
    # Prior turns of this conversation, oldest first — the model sees the
    # thread, not just the current message.
    history: Optional[list[ConversationMessage]] = None
    context: AppContext = Field(default_factory=AppContext)
    user_override_tool: Optional[ToolName] = None
    user_override_model: Optional[str] = None
    attached_image_b64: Optional[str] = None


class LiveTurnRequest(BaseModel):
    # Prior turns of this conversation, oldest first — the model sees the
    # thread, not just the current message.
    history: Optional[list[ConversationMessage]] = None
    context: AppContext = Field(default_factory=AppContext)
    user_override_tool: Optional[ToolName] = None
    user_override_model: Optional[str] = None
    # False for plain ongoing voice conversation (no screen capture at all);
    # True for the screen-share live mode, which also grabs keyframe context.
    share_screen: bool = False


class RouteDecision(BaseModel):
    tool: ToolName
    model: str
    reason: str
    chain: Optional[list[ToolName]] = None
    source: Literal["manual_override", "llm_router", "rule_based", "fallback"]
    connected_tools: list[str] = Field(default_factory=list)
    requested_tool_unavailable: Optional[str] = None
    needs_image: bool = False


class RoutingLogEntry(BaseModel):
    id: str
    timestamp: str
    transcript: str
    task_category: Optional[str] = None
    context_types: list[str] = Field(default_factory=list)
    decision: RouteDecision
    status: Literal["routed", "executed", "error"] = "routed"
    latency_ms: Optional[float] = None
    error: Optional[str] = None
    feedback: Optional[Literal["helpful", "not_helpful"]] = None


class KeySetRequest(BaseModel):
    # Validated against config.PROVIDERS rather than repeating it as a
    # Literal here: the two silently drifted apart once already (openrouter
    # was added everywhere else, so the UI offered it, sent it, and got a
    # 422 — the key was never stored and the provider could never connect).
    provider: str
    api_key: str

    @field_validator("provider")
    @classmethod
    def _must_be_a_known_provider(cls, value: str) -> str:
        if value not in config.PROVIDERS:
            raise ValueError(f"unknown provider {value!r} — expected one of {', '.join(config.PROVIDERS)}")
        return value


class OpenExternalRequest(BaseModel):
    url: str


class AppCredentialsRequest(BaseModel):
    client_id: str
    client_secret: str | None = None
    apple_team_id: str | None = None
    apple_key_id: str | None = None
    apple_private_key: str | None = None


class AuthRegisterRequest(BaseModel):
    email: str
    password: str
    display_name: str | None = None


class AuthLoginRequest(BaseModel):
    email: str
    password: str


class StatusResponse(BaseModel):
    connected_tools: dict[str, bool]
    router_mode: Literal["llm", "rule_based", "instant", "smart"]


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    decision: Optional[dict[str, Any]] = None
    image_lib_id: Optional[str] = None  # a screenshot (Library item) shown with this message
    locked: bool = False  # Present-mode questions: shown with their screenshot, can't be edited
    # the files sent with this message (live, 23 Dec: they went to the AI but never showed in the chat): each
    # {"name", "kind": "image"|"file", "lib_id"} from the Library
    files: Optional[list[dict[str, str]]] = None


class ConversationSaveRequest(BaseModel):
    messages: list[ConversationMessage]
    title: Optional[str] = None
