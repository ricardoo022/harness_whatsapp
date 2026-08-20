"""waitlist_negotiator agent - negotiates a new time after a cancellation.

Agent that talks to the client over WhatsApp to reschedule a cancelled
appointment, using the professional's real Cal.com calendar.

Usage:
    from whatsapp_langchain.agents.catalog.waitlist_negotiator import build_graph

    agent = build_graph()
    result = agent.invoke({"messages": [{"role": "user", "content": "Olá!"}]})
"""

from .agent import build_graph
from .prompts import SYSTEM_PROMPT

__all__ = ["build_graph", "SYSTEM_PROMPT"]
