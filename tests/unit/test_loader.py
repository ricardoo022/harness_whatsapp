"""Tests for the agent loader — dynamic agent loading."""

import pytest
from langgraph.store.memory import InMemoryStore

from whatsapp_langchain.agents.loader import (
    AgentNotFoundError,
    list_agents,
    load_graph,
)


class TestListAgents:
    """Agent listing tests."""

    def test_lists_waitlist_negotiator(self):
        """Should find the waitlist_negotiator agent in the catalog."""
        agents = list_agents()
        assert "waitlist_negotiator" in agents

    def test_returns_list(self):
        """Should return a list of strings."""
        agents = list_agents()
        assert isinstance(agents, list)
        for agent in agents:
            assert isinstance(agent, str)


class TestLoadGraph:
    """Agent loading tests."""

    def test_load_waitlist_negotiator(self):
        """Should load the waitlist_negotiator agent successfully."""
        graph = load_graph("waitlist_negotiator")
        assert graph is not None

    def test_load_waitlist_negotiator_with_store(self):
        """Should load the agent with a store for semantic memory."""
        store = InMemoryStore()
        graph = load_graph("waitlist_negotiator", store=store)
        assert graph is not None

    def test_load_nonexistent_agent(self):
        """Should fail with AgentNotFoundError for a nonexistent agent."""
        with pytest.raises(AgentNotFoundError) as exc_info:
            load_graph("agente_que_nao_existe")
        assert exc_info.value.agent_id == "agente_que_nao_existe"

    def test_agent_not_found_error_message(self):
        """AgentNotFoundError should contain the agent_id in its message."""
        error = AgentNotFoundError("test_agent")
        assert "test_agent" in str(error)
