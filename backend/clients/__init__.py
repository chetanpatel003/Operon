from .base import ModelClient, ModelClientError
from .claude_client import ClaudeClient
from .deepseek_client import DeepSeekClient
from .gemini_client import GeminiClient
from .mistral_client import MistralClient
from .oculiz_ai_client import OculizAIClient
from .oculiz_pro_client import OculizProClient
from .ollama_client import OllamaClient
from .openai_client import OpenAIClient
from .openai_compat_client import GroqClient, XAIClient
from .openrouter_client import OpenRouterClient
from .perplexity_client import PerplexityClient

CLIENT_REGISTRY: dict[str, type[ModelClient]] = {
    "claude": ClaudeClient,
    "gpt4o": OpenAIClient,
    "perplexity": PerplexityClient,
    "gemini": GeminiClient,
    "mistral": MistralClient,
    "deepseek": DeepSeekClient,
    "ollama": OllamaClient,
    "openrouter": OpenRouterClient,
    "oculiz_pro": OculizProClient,
    "groq": GroqClient,
    "grok": XAIClient,
    "oculiz_ai": OculizAIClient,
}


def get_client(tool: str) -> ModelClient:
    cls = CLIENT_REGISTRY.get(tool)
    if not cls:
        raise ModelClientError(tool, "no client registered for this tool")
    return cls()


__all__ = [
    "ModelClient",
    "ModelClientError",
    "ClaudeClient",
    "OpenAIClient",
    "PerplexityClient",
    "GeminiClient",
    "MistralClient",
    "DeepSeekClient",
    "OllamaClient",
    "OpenRouterClient",
    "OculizProClient",
    "CLIENT_REGISTRY",
    "get_client",
]
