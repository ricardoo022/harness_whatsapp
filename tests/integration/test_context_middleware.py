"""Integration tests for context middlewares.

These tests verify that the context-management strategies (trim,
summarize, none) work correctly with the real agent.

Run with: pytest tests/integration/ -v

Note: the message/prompt content sent to the LLM in these tests is
intentionally left in Portuguese, not translated — some tests (e.g.
test_summarize_triggers_on_threshold) rely on specific character/token
counts to cross a trigger threshold, and translating the text could
silently change those counts and break the test.
"""

import os

import pytest
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from whatsapp_langchain.agents.middleware import get_context_middleware

load_dotenv()


# --- Fixtures ---


@pytest.fixture
def model():
    """Model configured for tests."""
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        pytest.skip("OPENROUTER_API_KEY not configured")

    return ChatOpenAI(
        model=os.getenv("OPENROUTER_MODEL", "openai/gpt-oss-120b"),
        api_key=SecretStr(api_key),
        base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
    )


# --- Trim Middleware Tests ---


class TestTrimMiddleware:
    """Tests for the trim (turn-based) strategy."""

    def test_trim_creates_middleware(self):
        """Verifies that trim creates the middleware correctly."""
        middleware = get_context_middleware(strategy="trim", trim_keep_turns=2)

        assert len(middleware) == 1
        assert middleware[0] is not None

    def test_trim_removes_old_turns(self):
        """Invokes the real middleware and verifies old turns are removed."""
        from langgraph.graph import add_messages

        from whatsapp_langchain.agents.middleware.trim import create_trim_middleware

        # keep_turns=2 → keeps the last 2 turns
        mw = create_trim_middleware(keep_turns=2)

        # 4 turns: [h1 a1] [h2 a2] [h3 a3] [h4]
        messages = [
            HumanMessage(content="Olá", id="h1"),
            AIMessage(content="Resp 1", id="a1"),
            HumanMessage(content="Msg 2", id="h2"),
            AIMessage(content="Resp 2", id="a2"),
            HumanMessage(content="Msg 3", id="h3"),
            AIMessage(content="Resp 3", id="a3"),
            HumanMessage(content="Msg 4", id="h4"),
        ]

        result = mw.before_model({"messages": messages}, None)

        # Should remove turns 1 and 2 (h1, a1, h2, a2 = 4 messages)
        assert result is not None
        assert len(result["messages"]) == 4

        # Applies via the real reducer — same as what LangGraph does
        final = add_messages(messages, result["messages"])

        assert len(final) == 3
        assert final[0].content == "Msg 3"
        assert final[1].content == "Resp 3"
        assert final[2].content == "Msg 4"

    def test_trim_with_tool_calls(self):
        """A turn with tool_calls (4+ msgs) counts as 1 turn."""
        from langgraph.graph import add_messages

        from whatsapp_langchain.agents.middleware.trim import create_trim_middleware

        # keep_turns=2 → keeps the last 2 turns
        mw = create_trim_middleware(keep_turns=2)

        # Turn 1: simple (h1, a1)
        # Turn 2: with tool_calls (h2, a2_tool_call, tool_result, a2_final)
        # Turn 3: simple (h3, a3)
        messages = [
            HumanMessage(content="Olá", id="h1"),
            AIMessage(content="Resp 1", id="a1"),
            HumanMessage(content="Consulta estoque", id="h2"),
            AIMessage(
                content="",
                id="a2_call",
                additional_kwargs={
                    "tool_calls": [
                        {
                            "id": "tc1",
                            "function": {
                                "name": "check",
                                "arguments": "{}",
                            },
                        }
                    ],
                },
            ),
            ToolMessage(content="42 unidades", id="t1", tool_call_id="tc1"),
            AIMessage(content="Temos 42 unidades!", id="a2_final"),
            HumanMessage(content="Obrigado", id="h3"),
            AIMessage(content="De nada!", id="a3"),
        ]

        result = mw.before_model({"messages": messages}, None)

        # Should remove turn 1 (h1, a1 = 2 messages)
        assert result is not None
        assert len(result["messages"]) == 2

        # Applies via the real reducer
        final = add_messages(messages, result["messages"])

        # Turns 2 and 3 remain (6 messages)
        assert len(final) == 6
        assert final[0].content == "Consulta estoque"  # h2
        assert final[1].id == "a2_call"
        assert final[2].content == "42 unidades"  # tool result
        assert final[3].content == "Temos 42 unidades!"  # a2_final
        assert final[4].content == "Obrigado"  # h3
        assert final[5].content == "De nada!"  # a3

    def test_trim_no_op_when_few_turns(self):
        """Does nothing when there are enough turns (within the limit)."""
        from whatsapp_langchain.agents.middleware.trim import create_trim_middleware

        mw = create_trim_middleware(keep_turns=3)

        # Only 2 turns — below the limit of 3
        messages = [
            HumanMessage(content="Olá", id="h1"),
            AIMessage(content="Resp 1", id="a1"),
            HumanMessage(content="Tudo bem?", id="h2"),
            AIMessage(content="Tudo sim!", id="a2"),
        ]

        result = mw.before_model({"messages": messages}, None)

        assert result is None

    def test_trim_exact_boundary(self):
        """Does nothing when the number of turns is exactly the limit."""
        from whatsapp_langchain.agents.middleware.trim import create_trim_middleware

        mw = create_trim_middleware(keep_turns=2)

        # Exactly 2 turns = limit
        messages = [
            HumanMessage(content="Olá", id="h1"),
            AIMessage(content="Resp 1", id="a1"),
            HumanMessage(content="Msg 2", id="h2"),
            AIMessage(content="Resp 2", id="a2"),
        ]

        result = mw.before_model({"messages": messages}, None)

        assert result is None

    def test_trim_with_agent_integration(self, model):
        """Integration test: agent with trim responds correctly."""
        middleware = get_context_middleware(strategy="trim", trim_keep_turns=2)

        agent = create_agent(
            model=model,
            tools=[],
            system_prompt="Responda de forma breve.",
            middleware=middleware,
        )

        # First message
        result = agent.invoke(
            {"messages": [HumanMessage(content="Olá, meu nome é Carlos.")]},
            config={"configurable": {"thread_id": "test-trim-1"}},
        )

        assert result is not None
        assert "messages" in result


# --- Summarize Middleware Tests ---


class TestSummarizeMiddleware:
    """Tests for the summarize strategy."""

    def test_summarize_creates_middleware(self):
        """Verifies that summarize creates the middleware correctly."""
        middleware = get_context_middleware(
            strategy="summarize",
            summarize_trigger_tokens=100,
            summarize_keep_messages=2,
        )

        assert len(middleware) == 1
        assert middleware[0] is not None

    def test_summarize_no_op_below_threshold(self):
        """Doesn't summarize when tokens are below the threshold."""
        from whatsapp_langchain.agents.middleware.summarize import (
            create_summarize_middleware,
        )

        # High trigger_tokens → a few messages won't trigger it
        mw = create_summarize_middleware(
            trigger_tokens=10000,
            keep_messages=2,
        )

        messages = [
            HumanMessage(content="Olá", id="h1"),
            AIMessage(content="Oi!", id="a1"),
            HumanMessage(content="Tudo bem?", id="h2"),
            AIMessage(content="Tudo sim!", id="a2"),
        ]

        result = mw.before_model({"messages": messages}, None)

        # No summarization needed
        assert result is None

    def test_summarize_triggers_on_threshold(self, model):
        """Summarizes when tokens exceed the threshold."""
        from whatsapp_langchain.agents.middleware.summarize import (
            create_summarize_middleware,
        )

        # Low trigger_tokens → summarizes with just a few messages
        # Rough estimate: ~4 chars/token
        mw = create_summarize_middleware(
            model=model,
            trigger_tokens=50,
            keep_messages=2,
        )

        # Messages with enough text to exceed 50 tokens
        messages = [
            HumanMessage(
                content="Meu nome é Carlos, moro em São Paulo.",
                id="h1",
            ),
            AIMessage(
                content="Prazer Carlos! São Paulo é incrível.",
                id="a1",
            ),
            HumanMessage(
                content="Trabalho com LangGraph e WhatsApp.",
                id="h2",
            ),
            AIMessage(
                content="LangGraph é ótimo para agentes.",
                id="a2",
            ),
            HumanMessage(
                content="Preciso de ajuda com middleware.",
                id="h3",
            ),
            AIMessage(
                content="Posso ajudar com trim ou summarize.",
                id="a3",
            ),
        ]

        result = mw.before_model({"messages": messages}, None)

        # Summarization should have been triggered
        assert result is not None
        assert "messages" in result

        # SummarizationMiddleware adds a HumanMessage
        # with lc_source="summarization" containing the summary
        summary_msgs = [
            m
            for m in result["messages"]
            if hasattr(m, "additional_kwargs")
            and m.additional_kwargs.get("lc_source") == "summarization"
        ]
        assert len(summary_msgs) == 1
        assert len(summary_msgs[0].content) > 0

    def test_summarize_multi_turn_bounded_history(self, model):
        """Multiple turns with summarize keep the history bounded."""
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()
        middleware = get_context_middleware(
            strategy="summarize",
            summarize_trigger_tokens=100,
            summarize_keep_messages=4,
        )

        agent = create_agent(
            model=model,
            tools=[],
            system_prompt="Responda em uma frase curta.",
            middleware=middleware,
            checkpointer=checkpointer,
        )

        thread = "test-summarize-bounded"
        config = {"configurable": {"thread_id": thread}}

        # Sends 5 messages on the same thread to accumulate tokens
        prompts = [
            "Meu nome é Carlos, moro em São Paulo.",
            "Trabalho como desenvolvedor Python há 5 anos.",
            "Estou estudando LangGraph para chatbots.",
            "Quero integrar com WhatsApp usando Twilio.",
            "Preciso configurar middleware de contexto.",
        ]

        result = None
        for msg in prompts:
            result = agent.invoke(
                {"messages": [HumanMessage(content=msg)]},
                config=config,
            )

        # Without summarize: 10 messages (5 human + 5 AI)
        # With summarize (trigger=100, keep=4): should be fewer
        final_messages = result["messages"]
        assert len(final_messages) < 10

    def test_summarize_with_agent_integration(self, model):
        """Integration test: agent with summarize responds."""
        middleware = get_context_middleware(
            strategy="summarize",
            summarize_trigger_tokens=500,
            summarize_keep_messages=2,
        )

        agent = create_agent(
            model=model,
            tools=[],
            system_prompt="Responda de forma breve.",
            middleware=middleware,
        )

        result = agent.invoke(
            {"messages": [HumanMessage(content="Olá!")]},
            config={"configurable": {"thread_id": "test-sum-1"}},
        )

        assert result is not None
        assert "messages" in result


# --- None (no middleware) Tests ---


class TestNoneMiddleware:
    """Tests for strategy=none (no context management)."""

    def test_none_returns_empty_list(self):
        """Verifies that strategy=none returns an empty list."""
        middleware = get_context_middleware(strategy="none")

        assert middleware == []
        assert len(middleware) == 0

    def test_none_with_agent_integration(self, model):
        """Integration test: agent without middleware responds correctly."""
        middleware = get_context_middleware(strategy="none")

        agent = create_agent(
            model=model,
            tools=[],
            system_prompt="Responda de forma breve.",
            middleware=middleware,
        )

        result = agent.invoke(
            {"messages": [HumanMessage(content="Olá!")]},
            config={"configurable": {"thread_id": "test-none-1"}},
        )

        assert result is not None
        assert "messages" in result


# --- Factory Tests ---


class TestGetContextMiddleware:
    """Tests for the get_context_middleware() factory."""

    def test_default_strategy_comes_from_settings(self):
        """Without an override, the strategy should come from shared.config.settings."""
        from unittest.mock import patch

        from whatsapp_langchain.shared.config import settings

        with patch.object(settings, "context_strategy", "summarize"):
            middleware = get_context_middleware()
            assert len(middleware) == 1

    def test_override_parameters(self):
        """Verifies that override parameters work."""
        middleware = get_context_middleware(
            strategy="trim",
            trim_keep_turns=3,
        )

        assert len(middleware) == 1

    def test_invalid_strategy_returns_empty(self):
        """Verifies that an invalid strategy returns an empty list."""
        middleware = get_context_middleware(strategy="invalid_strategy")

        assert middleware == []

    def test_none_returns_empty(self):
        """With no context strategy, there should be no middlewares."""
        middleware = get_context_middleware(strategy="none")
        assert middleware == []

    def test_trim_returns_one_middleware(self):
        """Trim should produce a single middleware."""
        middleware = get_context_middleware(strategy="trim")
        assert len(middleware) == 1
