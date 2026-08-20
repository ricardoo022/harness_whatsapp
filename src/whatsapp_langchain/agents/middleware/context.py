"""Factory for context-management middlewares.

This module provides a unified interface to choose between different
context-management strategies via an environment variable.

Available strategies:
    - trim: Removes old turns (zero cost, loses context)
    - summarize: Summarizes old messages (extra cost, preserves context)
    - none: No management (for tests or short conversations)

Configuration via .env:
    CONTEXT_STRATEGY=trim              # trim | summarize | none

    # For TRIM:
    TRIM_KEEP_TURNS=5                  # Recent turns to keep

    # For SUMMARIZE:
    SUMMARIZE_TRIGGER_TOKENS=4000      # Tokens before summarizing
    SUMMARIZE_KEEP_MESSAGES=10         # Messages to keep after summarizing
    SUMMARIZE_MODEL=anthropic/claude-3-haiku  # Model used for summarization

Example:
    from whatsapp_langchain.agents.middleware import get_context_middleware

    # Reads configuration from .env automatically
    middlewares = get_context_middleware()

    agent = create_agent(
        model=model,
        middleware=middlewares,
        ...
    )
"""

from typing import Any

from whatsapp_langchain.agents.middleware.summarize import create_summarize_middleware
from whatsapp_langchain.agents.middleware.trim import create_trim_middleware
from whatsapp_langchain.shared.config import settings
from whatsapp_langchain.shared.llm import create_chat_model


def get_context_middleware(
    strategy: str | None = None,
    trim_keep_turns: int | None = None,
    summarize_trigger_tokens: int | None = None,
    summarize_keep_messages: int | None = None,
    summarize_model: str | None = None,
    summarize_prompt: str | None = None,
) -> list[Any]:
    """Returns a list of middlewares based on the configured strategy.

    Reads defaults from `shared.config.settings`, but allows overrides via parameters.

    Args:
        strategy: Context strategy (trim/summarize/none).
                  Default: settings.context_strategy.
        trim_keep_turns: Recent turns to keep with trim.
                         Default: settings.trim_keep_turns.
        summarize_trigger_tokens: Tokens before triggering summarization.
                                  Default: settings.summarize_trigger_tokens.
        summarize_keep_messages: Messages to keep after summarizing.
                                 Default: settings.summarize_keep_messages.
        summarize_model: Model used for summarization.
                         Default: settings.summarize_model.
        summarize_prompt: Custom prompt for summarization.
                          Default: default Portuguese prompt (see summarize.py).

    Returns:
        List of middlewares to pass to create_agent().
        Empty list if strategy="none".

    Example:
        # Using .env configuration
        middlewares = get_context_middleware()

        # Override for tests
        middlewares = get_context_middleware(strategy="trim", trim_keep_turns=3)
    """
    middlewares: list[Any] = []

    # Context strategy (trim/summarize/none)
    resolved_strategy = strategy or settings.context_strategy

    if resolved_strategy == "trim":
        resolved_keep = (
            trim_keep_turns if trim_keep_turns is not None else settings.trim_keep_turns
        )
        middlewares.append(create_trim_middleware(keep_turns=resolved_keep))

    elif resolved_strategy == "summarize":
        resolved_tokens = (
            summarize_trigger_tokens
            if summarize_trigger_tokens is not None
            else settings.summarize_trigger_tokens
        )
        resolved_keep = (
            summarize_keep_messages
            if summarize_keep_messages is not None
            else settings.summarize_keep_messages
        )
        resolved_model = summarize_model or settings.summarize_model
        middlewares.append(
            create_summarize_middleware(
                model=create_chat_model(model=resolved_model, temperature=0.0),
                trigger_tokens=resolved_tokens,
                keep_messages=resolved_keep,
                prompt=summarize_prompt,
            )
        )

    return middlewares
