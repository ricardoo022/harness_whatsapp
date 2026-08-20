"""Factory for creating the LLM model with rate limiting.

Centralizes ChatOpenAI creation with LangChain's InMemoryRateLimiter.
Every place that creates models should use this factory to guarantee
uniform cost control.

Usage:
    from whatsapp_langchain.shared.llm import create_chat_model

    model = create_chat_model()                          # default
    model = create_chat_model(model="gpt-4o-mini")       # override model
    model = create_chat_model(temperature=0.0)           # deterministic
"""

from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from whatsapp_langchain.shared.config import settings

_RATE_LIMITERS: dict[tuple[float, int], InMemoryRateLimiter] = {}


def _get_rate_limiter(
    requests_per_second: float,
    max_bucket_size: int,
) -> InMemoryRateLimiter:
    """Returns a limiter shared per configuration.

    Reuses the same instance across models with the same parameters so
    the bucket reflects the process's real throughput (not a single call's).
    """
    key = (requests_per_second, max_bucket_size)
    if key not in _RATE_LIMITERS:
        _RATE_LIMITERS[key] = InMemoryRateLimiter(
            requests_per_second=requests_per_second,
            max_bucket_size=max_bucket_size,
        )
    return _RATE_LIMITERS[key]


def create_chat_model(
    model: str | None = None,
    temperature: float | None = None,
) -> ChatOpenAI:
    """Creates a ChatOpenAI instance configured with a rate limiter.

    The rate limiter uses a token bucket: it limits requests per second
    with burst capacity for controlled spikes. Values come from settings
    (LLM_RATE_LIMIT_REQUESTS_PER_SECOND and LLM_RATE_LIMIT_MAX_BURST).

    Args:
        model: Model name. Default: settings.openrouter_model.
        temperature: Temperature. Default: None (uses the provider's default).

    Returns:
        ChatOpenAI with the rate limiter applied.
    """
    api_key = settings.openrouter_api_key
    secret_key = SecretStr(api_key.get_secret_value()) if api_key else None

    rate_limiter = _get_rate_limiter(
        requests_per_second=settings.llm_rate_limit_requests_per_second,
        max_bucket_size=settings.llm_rate_limit_max_burst,
    )

    kwargs: dict = {
        "model": model or settings.openrouter_model,
        "api_key": secret_key,
        "base_url": settings.openrouter_base_url,
        "rate_limiter": rate_limiter,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature

    return ChatOpenAI(**kwargs)
