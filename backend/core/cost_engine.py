"""Provider/model pricing table + upstream ID normalization.

Unifies two model namespaces:
- Registry IDs (model_registry.py): "claude-3.5-sonnet", "gpt-4o" (used by the frontend)
- Upstream/OpenRouter IDs: "anthropic/claude-3.5-sonnet", "openai/gpt-4o"

Every routed model must resolve to a price so cost attribution works.
"""
from typing import Dict, Tuple
import tiktoken

# model key -> (input_price_per_1m, output_price_per_1m)
PRICING: Dict[str, Tuple[float, float]] = {
    # --- Premium (upstream IDs, OpenRouter-style) ---
    "anthropic/claude-3.5-sonnet": (3.00, 15.00),
    "anthropic/claude-3-opus": (15.00, 75.00),
    "anthropic/claude-3-haiku": (0.25, 1.25),
    "openai/gpt-4o": (2.50, 10.00),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "openai/o1": (15.00, 60.00),
    "openai/o3-mini": (1.10, 4.40),
    "google/gemini-1.5-pro": (1.25, 5.00),
    "google/gemini-1.5-flash": (0.075, 0.30),
    "google/gemini-2.0-flash": (0.10, 0.40),
    "x-ai/grok-2": (2.00, 10.00),
    "mistralai/mistral-large-2": (2.00, 6.00),
    "cohere/command-r-plus": (2.50, 10.00),
    # --- Free / local ---
    "deepseek/deepseek-chat": (0.0, 0.0),
    "deepseek/deepseek-reasoner": (0.0, 0.0),
    "qwen/qwen-2.5-72b-instruct": (0.0, 0.0),
    "meta-llama/llama-3.1-70b-instruct": (0.0, 0.0),
    "mistralai/mistral-7b-instruct": (0.0, 0.0),
    "google/gemma-2-27b-it": (0.0, 0.0),
    "microsoft/phi-3.5-mini-instruct": (0.0, 0.0),
    "ollama/*": (0.0, 0.0),
}

# Default prices for the auto-router / fallback free models actually used in production.
FREE_ROUTE_DEFAULT: Tuple[float, float] = (0.0, 0.0)

# Registry short ID (frontend, model_registry.py) -> upstream OpenRouter ID
REGISTRY_TO_UPSTREAM: Dict[str, str] = {
    "claude-3.5-sonnet": "anthropic/claude-3.5-sonnet",
    "claude-3-opus": "anthropic/claude-3-opus",
    "claude-3-haiku": "anthropic/claude-3-haiku",
    "gpt-4o": "openai/gpt-4o",
    "gpt-4o-mini": "openai/gpt-4o-mini",
    "o1": "openai/o1",
    "o3-mini": "openai/o3-mini",
    "gemini-1.5-pro": "google/gemini-1.5-pro",
    "gemini-1.5-flash": "google/gemini-1.5-flash",
    "gemini-2.0-flash": "google/gemini-2.0-flash",
    "grok-2": "x-ai/grok-2",
    "mistral-large-2": "mistralai/mistral-large-2",
    "command-r-plus": "cohere/command-r-plus",
    "deepseek-chat": "deepseek/deepseek-chat",
    "deepseek-reasoner": "deepseek/deepseek-reasoner",
    "qwen-2.5-72b": "qwen/qwen-2.5-72b-instruct",
    "llama-3.1-70b": "meta-llama/llama-3.1-70b-instruct",
    "llama-3.1-8b": "meta-llama/llama-3.1-8b-instruct",
    "gemma-2-27b": "google/gemma-2-27b-it",
    "phi-3.5": "microsoft/phi-3.5-mini-instruct",
}

_encoder = None


def _get_encoder():
    global _encoder
    if _encoder is None:
        _encoder = tiktoken.get_encoding("cl100k_base")
    return _encoder


def normalize_model_id(model_id: str) -> str:
    """Map a frontend/registry short ID to the upstream (OpenRouter) ID."""
    return REGISTRY_TO_UPSTREAM.get(model_id, model_id)


def get_pricing(model_id: str) -> Tuple[float, float]:
    """Resolve per-1M-token (input, output) pricing. Unknown models are treated as free."""
    return PRICING.get(model_id, FREE_ROUTE_DEFAULT)


def estimate_cost_usd(model_id: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_price, out_price = get_pricing(model_id)
    return (prompt_tokens / 1_000_000) * in_price + (completion_tokens / 1_000_000) * out_price


def count_tokens(text: str) -> int:
    return len(_get_encoder().encode(text))
