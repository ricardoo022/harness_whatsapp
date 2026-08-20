"""Trim middleware for context management.

Trim is the simplest and cheapest strategy for managing context: it
removes old turns and keeps only the N most recent ones.

A **turn** starts at each HumanMessage and includes everything up to the
next HumanMessage (AI responses, tool calls, tool results, etc).
This guarantees that ``keep_turns=3`` always keeps 3 complete exchanges,
regardless of how many tool_calls exist within each turn.

Trade-offs:
    - Cost: Zero (no extra LLM call)
    - Context: Lost (old turns are discarded)
    - Latency: None

When to use:
    - Simple chatbots where old history doesn't matter
    - Tests and development
    - When cost is a priority over context

Example:
    from whatsapp_langchain.agents.middleware import create_trim_middleware

    trim = create_trim_middleware(keep_turns=5)
    agent = create_agent(model=model, middleware=[trim], ...)
"""

from typing import Any

from langchain.agents import AgentState
from langchain.agents.middleware import before_model
from langchain_core.messages import HumanMessage, RemoveMessage
from langgraph.runtime import Runtime


def create_trim_middleware(keep_turns: int = 5):
    """Creates middleware that keeps only the N most recent turns.

    A turn = 1 HumanMessage + all responses up to the next HumanMessage.
    This includes AIMessage, ToolMessage, etc. Turns are the atomic unit —
    we never cut in the middle of a turn.

    The system prompt needs no special handling — ``create_agent()`` injects
    it automatically via ``ModelRequest.system_message`` on every call.

    Args:
        keep_turns: Number of recent turns to keep. Default: 5.

    Returns:
        Middleware function decorated with @before_model.

    Example:
        Conversation with 4 turns, keep_turns=2:

        Before: [h1 a1] [h2 a2 tool1 a2b] [h3 a3] [h4 a4]
        After:  [h3 a3] [h4 a4]

        Note that turn 2 had tool_calls (4 msgs) but still counts as 1 turn.

    Important:
        The ``add_messages`` reducer merges rather than replaces — returning a
        shorter list does NOT remove messages. We use RemoveMessage for every
        message that should leave the state.
    """

    @before_model
    def trim_messages(state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        messages = state["messages"]

        # Find the indices where each turn starts (each HumanMessage)
        boundaries = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]

        # If we have few turns, no trimming is needed
        if len(boundaries) <= keep_turns:
            return None

        # The cutoff point is the start of turn N counting from the end
        cutoff = boundaries[-keep_turns]

        # Remove everything before the cutoff point
        messages_to_remove = messages[:cutoff]

        return {
            "messages": [
                RemoveMessage(id=m.id) for m in messages_to_remove if m.id is not None
            ]
        }

    return trim_messages
