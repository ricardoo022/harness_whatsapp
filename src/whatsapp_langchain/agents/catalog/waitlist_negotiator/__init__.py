"""Agente waitlist_negotiator - negocia um novo horário após um cancelamento.

Agente que conversa com o cliente pelo WhatsApp para reagendar um horário
cancelado, usando a agenda real do profissional no Cal.com.

Uso:
    from whatsapp_langchain.agents.catalog.waitlist_negotiator import build_graph

    agent = build_graph()
    result = agent.invoke({"messages": [{"role": "user", "content": "Olá!"}]})
"""

from .agent import build_graph
from .prompts import SYSTEM_PROMPT

__all__ = ["build_graph", "SYSTEM_PROMPT"]
