"""Graph factory for use with `langgraph dev`.

The LangGraph runtime injects store/checkpointer automatically in dev and in
deploy. That's why the entrypoint exposes a `ServerRuntime`-compatible
factory instead of an already-compiled `Pregel` with custom components.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from whatsapp_langchain.agents.catalog.waitlist_negotiator.agent import build_graph

if TYPE_CHECKING:
    from langgraph_sdk.runtime import ServerRuntime


def graph(runtime: ServerRuntime):
    """Builds the agent using the store provided by the LangGraph runtime."""
    return build_graph(store=runtime.store)
