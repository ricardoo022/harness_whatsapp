"""Synchronous webhook — educational endpoint for quick tests.

Unlike the Twilio webhook (asynchronous via queue), this endpoint processes
the message inline and returns the response directly. Useful for:
- Quick tests without a Worker running
- Understanding the flow without the queue's complexity
- Demos and debugging

Do NOT use in production — it has no debounce, queue, retry, or rate limit.

Usage:
    curl -X POST "http://localhost:8000/webhook/sync?agent=waitlist_negotiator" \
         -H "Content-Type: application/json" \
         -d '{"phone": "+5511999999999", "message": "Olá!"}'
"""

import structlog
from fastapi import APIRouter, Query
from langgraph.store.memory import InMemoryStore
from pydantic import BaseModel, Field

from whatsapp_langchain.agents.loader import load_graph
from whatsapp_langchain.shared.config import settings

logger = structlog.get_logger()

router = APIRouter(tags=["webhook"])


class SyncRequest(BaseModel):
    """Synchronous webhook payload."""

    phone: str = Field(description="Sender's phone number (E.164)")
    message: str = Field(description="Message text")


class SyncResponse(BaseModel):
    """Synchronous webhook response."""

    response: str = Field(description="Agent's response")
    agent_id: str


@router.post("/webhook/sync", response_model=SyncResponse)
async def webhook_sync(
    payload: SyncRequest,
    agent: str = Query(description="Agent ID"),
) -> SyncResponse:
    """Processes a message synchronously (no queue).

    Loads the agent, runs it with the message, and returns the response
    directly. No checkpointer — each call is independent.

    Args:
        payload: Message to process.
        agent: Agent ID (query param).

    Returns:
        Agent's response.
    """
    logger.info(
        "webhook_sync_received",
        phone=payload.phone,
        agent_id=agent,
    )

    # Store is only created if memory is enabled
    # InMemoryStore in dev: no persistence across requests,
    # but functional to test the save/recall flow within a single call
    store = InMemoryStore() if settings.memory_enabled else None

    # Load agent without a checkpointer (no persistence)
    graph = load_graph(agent, store=store)

    # Run the agent
    thread_id = f"{payload.phone}:{agent}"
    result = await graph.ainvoke(
        {"messages": [{"role": "user", "content": payload.message}]},
        config={
            "configurable": {
                "thread_id": thread_id,
                "user_id": payload.phone,
            }
        },
    )

    # Extract the response from the last message
    response_text = result["messages"][-1].content

    logger.info(
        "webhook_sync_responded",
        phone=payload.phone,
        agent_id=agent,
    )

    return SyncResponse(response=response_text, agent_id=agent)
