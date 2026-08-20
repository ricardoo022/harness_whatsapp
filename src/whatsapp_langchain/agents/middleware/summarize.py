"""Summarize middleware for context management.

Summarize is the most sophisticated strategy for managing context:
it summarizes old messages while preserving important information.

Trade-offs:
    - Cost: One extra LLM call per summarization
    - Context: Preserved (the summary keeps key information)
    - Latency: Extra (time for the summarization call)

When to use:
    - Chatbots where history matters (support, sales)
    - Long conversations that need context
    - When quality is a priority over cost

Example:
    from whatsapp_langchain.agents.middleware.summarize import (
        create_summarize_middleware,
        DEFAULT_PROMPT,
    )

    summarize = create_summarize_middleware(
        model=my_cheap_model,
        trigger_tokens=4000,
        keep_messages=10,
    )
    agent = create_agent(model=model, middleware=[summarize], ...)
"""

from langchain.agents.middleware import SummarizationMiddleware
from langchain_openai import ChatOpenAI

from whatsapp_langchain.shared.config import settings
from whatsapp_langchain.shared.llm import create_chat_model

# Default Portuguese summarization prompt. Kept in Portuguese on purpose:
# the resulting summary is fed back into the agent's message history, which
# then continues the conversation in Portuguese with the WhatsApp end user
# (see prompts.py's SYSTEM_PROMPT) — an English summary would be
# inconsistent context in an otherwise Portuguese conversation.
# The {messages} placeholder is REQUIRED - LangChain inserts the history there
DEFAULT_PROMPT = """Resuma a conversa a seguir de forma concisa.

## Conversa
{messages}

## Instruções

Mantenha no resumo:
- Nome do usuário e informações pessoais mencionadas
- Preferências e interesses expressos
- Decisões ou acordos feitos
- Contexto importante para continuar a conversa

Ignore:
- Saudações e despedidas
- Repetições
- Detalhes triviais

Escreva o resumo em português brasileiro, em no máximo 3-4 frases."""


def create_summarize_middleware(
    model: ChatOpenAI | None = None,
    trigger_tokens: int = 4000,
    keep_messages: int = 10,
    prompt: str | None = None,
) -> SummarizationMiddleware:
    """Creates middleware that summarizes old messages.

    When the history exceeds `trigger_tokens`, the middleware summarizes
    the old messages and keeps only the most recent `keep_messages`
    together with the summary.

    Args:
        model: Model used for summarization. If None, creates one using env vars.
               Recommended to use a cheap/fast model.
        trigger_tokens: Tokens before triggering summarization.
                        Default: 4000.
        keep_messages: Recent messages to keep after summarizing.
                       Default: 10.
        prompt: Custom prompt for summarization.
                Default: Portuguese prompt focused on preserving context.

    Returns:
        Configured SummarizationMiddleware.

    Example:
        Conversation with 8000 tokens, trigger=4000, keep=4:

        Before: [system] [u1] [a1] [u2] [a2] ... [u10] [a10]
        After:  [system] [summary] [u9] [a9] [u10] [a10]

        The [summary] contains a summary of messages u1-u8/a1-a8.
    """
    resolved_prompt = prompt or DEFAULT_PROMPT

    # If no model was passed, create one using the centralized factory (shared/llm.py)
    if model is None:
        model = create_chat_model(
            model=settings.summarize_model,
            temperature=0.0,  # Deterministic for consistent summaries
        )

    return SummarizationMiddleware(
        model=model,
        trigger=("tokens", trigger_tokens),
        keep=("messages", keep_messages),
        summary_prompt=resolved_prompt,
    )
