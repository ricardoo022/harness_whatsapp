"""rhawk_assistant agent - general-purpose reference/example assistant.

Kept as a live, working reference for the agent-per-directory contract
(see CLAUDE.md) — not a second production agent alongside waitlist_negotiator.

Usage:
    from whatsapp_langchain.agents.catalog.rhawk_assistant import build_graph

    agent = build_graph()
    result = agent.invoke({"messages": [{"role": "user", "content": "Olá!"}]})
"""

from .agent import build_graph
from .prompts import SYSTEM_PROMPT

__all__ = ["build_graph", "SYSTEM_PROMPT"]
