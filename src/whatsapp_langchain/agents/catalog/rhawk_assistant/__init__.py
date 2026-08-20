"""rhawk_assistant agent - Top Hawks community assistant.

This is the project's default agent, used as an example and template
for creating new agents.

Usage:
    from whatsapp_langchain.agents.catalog.rhawk_assistant import build_graph

    agent = build_graph()
    result = agent.invoke({"messages": [{"role": "user", "content": "Olá!"}]})
"""

from .agent import build_graph
from .prompts import SYSTEM_PROMPT

__all__ = ["build_graph", "SYSTEM_PROMPT"]
