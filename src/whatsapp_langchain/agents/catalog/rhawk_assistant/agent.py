"""rhawk_assistant agent - general-purpose reference/example assistant.

Simple agent using LangChain 1.0's create_agent.
Uses configurable context middleware (trim or summarize)
and cross-thread semantic memory via LangGraph Store.

This file contains the `build_graph()` factory. For langgraph dev,
see graph.py, which exports the `graph` variable.

Configuration via .env:
    OPENROUTER_API_KEY=sk-or-...       # OpenRouter API key
    OPENROUTER_MODEL=anthropic/...     # Main model
    CONTEXT_STRATEGY=trim              # trim | summarize | none
    TRIM_KEEP_TURNS=5                  # Turns to keep (trim)
    SUMMARIZE_TRIGGER_TOKENS=4000      # Tokens before summarizing
    SUMMARIZE_KEEP_MESSAGES=10         # Messages kept after summarization
    SUMMARIZE_MODEL=anthropic/...      # Model used for summarization
    MEMORY_ENABLED=true                # Enables semantic memory
"""

from langchain.agents import create_agent
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from whatsapp_langchain.agents.middleware import get_context_middleware
from whatsapp_langchain.agents.tools import read_memory, save_memory
from whatsapp_langchain.shared.llm import create_chat_model

from .prompts import SYSTEM_PROMPT


def build_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    store: BaseStore | None = None,
):
    """Builds the rhawk_assistant agent.

    The agent uses configurable context middleware via CONTEXT_STRATEGY:
    - trim: Removes old messages (zero cost, loses context)
    - summarize: Summarizes old messages (extra cost, preserves context)
    - none: No context management

    If store is provided, enables semantic memory:
    - Automatic recall via middleware (searches memories before each call)
    - Explicit save via the save_memory tool (agent decides when to save)

    Args:
        checkpointer: Checkpointer for state persistence.
                      None in dev (in-memory), PostgresSaver in prod.
        store: Store for cross-thread semantic memory.
               None disables memory, InMemoryStore in dev,
               AsyncPostgresStore in prod.

    Returns:
        CompiledStateGraph: Compiled agent, ready to use.
    """
    # Main model with centralized rate limiter (shared/llm.py)
    model = create_chat_model()

    # Context middleware based on CONTEXT_STRATEGY
    middleware = get_context_middleware()

    # Memory tools — only made available when a store exists
    tools = [save_memory, read_memory] if store else []

    return create_agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        middleware=middleware,
        checkpointer=checkpointer,
        store=store,
    )
