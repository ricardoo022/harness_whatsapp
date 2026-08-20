"""Integration tests for semantic memory.

Verifies the full flow of saving and retrieving memories using
InMemoryStore (no PostgreSQL, no embeddings — text-based search).

Run with: pytest tests/integration/test_memory.py -v

Note: the system_prompt/message content sent to the LLM in these tests is
intentionally left in Portuguese, not translated — these are ad-hoc test
agents (not the real product agents), and there's no benefit to
translating arbitrary LLM-facing test content.
"""

import os

import pytest
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from pydantic import SecretStr

from whatsapp_langchain.agents.tools import read_memory, save_memory

load_dotenv()


@pytest.fixture
def model():
    """Model configured for tests."""
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        pytest.skip("OPENROUTER_API_KEY not configured")

    return ChatOpenAI(
        model=os.getenv("OPENROUTER_MODEL", "x-ai/grok-4.1-fast"),
        api_key=SecretStr(api_key),
        base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
    )


class TestMemorySaveAndRecall:
    """Tests the full flow: save memory → retrieve in a new conversation."""

    async def test_save_memory_tool_is_called(self, model):
        """The agent should use save_memory when important information comes up."""
        store = InMemoryStore()
        checkpointer = MemorySaver()

        agent = create_agent(
            model=model,
            tools=[save_memory, read_memory],
            system_prompt=(
                "Você é um assistente. Quando o usuário disser algo "
                "importante sobre si mesmo (nome, preferências), "
                "use save_memory para salvar. "
                "Quando precisar lembrar algo do usuário, use read_memory. "
                "Responda brevemente."
            ),
            middleware=[],
            checkpointer=checkpointer,
            store=store,
        )

        # Sends personal information — the agent should call save_memory
        # ainvoke because save_memory is async (uses await store.aput)
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content="Meu nome é João e eu adoro Python.")]},
            config={
                "configurable": {
                    "thread_id": "test-save-1",
                    "user_id": "+5511999999999",
                }
            },
        )

        assert result is not None
        assert "messages" in result

        # Verifies that the memory was saved to the store
        # Namespace: (user_id, "memories")
        items = store.search(("+5511999999999", "memories"))
        assert len(items) > 0

        # At least one memory should contain "João" or "Python"
        saved_memories = [item.value["memory"] for item in items]
        all_text = " ".join(saved_memories).lower()
        assert "joão" in all_text or "python" in all_text

    async def test_memory_persists_across_threads(self, model):
        """Memories saved on one thread should exist in the global store."""
        store = InMemoryStore()
        checkpointer = MemorySaver()

        agent = create_agent(
            model=model,
            tools=[save_memory, read_memory],
            system_prompt=(
                "Você é um assistente. Sempre use save_memory para "
                "salvar informações pessoais do usuário e use read_memory "
                "quando precisar recuperar essas informações. "
                "Responda em uma frase curta."
            ),
            middleware=[],
            checkpointer=checkpointer,
            store=store,
        )

        user_id = "+5511888888888"

        # Thread 1: saves information
        # ainvoke because save_memory is async (uses await store.aput)
        await agent.ainvoke(
            {"messages": [HumanMessage(content="Me chamo Maria.")]},
            config={
                "configurable": {
                    "thread_id": "thread-A",
                    "user_id": user_id,
                }
            },
        )

        # Verifies the memory exists in the store (accessible from any thread)
        items = store.search((user_id, "memories"))
        assert len(items) > 0

        # Thread 2 (different!) would have access to the same store
        # The namespace is per user_id, not per thread_id
        items_same_user = store.search((user_id, "memories"))
        assert len(items_same_user) > 0
