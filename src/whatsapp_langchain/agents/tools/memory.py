"""Semantic memory tools for agents.

Provides:
- save_memory: persists important information about the user.
- read_memory: retrieves relevant memories via semantic search.

Note: the strings the tools return below are kept in Portuguese on
purpose — they get relayed back into the agent's message history, and
every agent in this catalog speaks Portuguese to the WhatsApp end user
(see each agent's SYSTEM_PROMPT).
"""

from typing import Annotated, Any
from uuid import uuid4

import structlog
from langchain_core.runnables.config import var_child_runnable_config
from langchain_core.tools import InjectedToolArg, tool
from langgraph.prebuilt import InjectedStore
from langgraph.store.base import BaseStore

from whatsapp_langchain.shared.config import settings

logger = structlog.get_logger()


def _extract_configurable(runtime: Any) -> dict:
    """Extracts `configurable` from the tool's execution context."""
    if runtime is not None:
        config = getattr(runtime, "config", None)
        if isinstance(config, dict):
            configurable = config.get("configurable", {})
            if isinstance(configurable, dict):
                return configurable

    cfg = var_child_runnable_config.get(None)
    if isinstance(cfg, dict):
        configurable = cfg.get("configurable", {})
        if isinstance(configurable, dict):
            return configurable

    return {}


def _extract_namespace(runtime: Any) -> tuple[tuple[str, str] | None, str | None]:
    """Resolves the memory namespace from user_id."""
    configurable = _extract_configurable(runtime)
    user_id = configurable.get("user_id")
    if not user_id:
        return None, "user_id não encontrado na configuração."
    return (str(user_id), "memories"), None


@tool
async def save_memory(
    memory: str,
    *,
    runtime: Annotated[Any, InjectedToolArg()] = None,
    store: Annotated[BaseStore | None, InjectedStore()] = None,
) -> str:
    """Saves important information about the user to remember later."""
    if store is None:
        return "Memória semântica não está disponível nesta sessão."

    namespace, error = _extract_namespace(runtime)
    if error:
        return error
    assert namespace is not None

    key = str(uuid4())
    await store.aput(namespace, key, {"memory": memory})
    logger.info("memory_saved", user_id=namespace[0], key=key, memory=memory)
    return "Memória salva com sucesso."


@tool
async def read_memory(
    query: str,
    limit: int | None = None,
    *,
    runtime: Annotated[Any, InjectedToolArg()] = None,
    store: Annotated[BaseStore | None, InjectedStore()] = None,
) -> str:
    """Searches for memories relevant to the current query."""
    if store is None:
        return "Memória semântica não está disponível nesta sessão."

    query = (query or "").strip()
    if not query:
        return "Forneça uma consulta de memória não vazia."

    namespace, error = _extract_namespace(runtime)
    if error:
        return error
    assert namespace is not None

    resolved_limit = settings.memory_search_limit if limit is None else limit
    safe_limit = max(1, min(resolved_limit, 10))

    try:
        results = await store.asearch(namespace, query=query, limit=safe_limit)
    except Exception as exc:
        logger.warning("memory_read_failed", namespace=namespace, error=str(exc))
        return "Falha ao buscar memórias no momento."

    if not results:
        return "Nenhuma memória relevante encontrada."

    memories: list[str] = []
    for item in results:
        value = item.value if hasattr(item, "value") else item
        if isinstance(value, dict):
            text = str(value.get("memory", value))
        else:
            text = str(value)
        text = text.strip()
        if text:
            memories.append(text)

    if not memories:
        return "Nenhuma memória relevante encontrada."

    logger.info("memory_read", user_id=namespace[0], count=len(memories))
    lines = ["Memórias relevantes encontradas:"]
    lines.extend(f"- {text}" for text in memories)
    return "\n".join(lines)
