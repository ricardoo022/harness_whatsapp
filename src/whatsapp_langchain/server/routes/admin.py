"""Administrative routes for the control panel.

Endpoints to view conversations, metrics, and available agents.
Used by the frontend (Next.js Admin Panel).

Usage:
    curl http://localhost:8000/api/agents
    curl http://localhost:8000/api/chats?limit=20
    curl http://localhost:8000/api/chats/+5511999999999
    curl http://localhost:8000/api/metrics
"""

import structlog
from fastapi import APIRouter, Query

from whatsapp_langchain.agents.loader import list_agents
from whatsapp_langchain.shared.db import get_pool

logger = structlog.get_logger()

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/agents")
async def get_agents() -> dict[str, list[str]]:
    """Lists agents available in the catalog.

    Returns:
        List of registered agent_ids.
    """
    return {"agents": list_agents()}


@router.get("/chats")
async def get_chats(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Lists active conversations, ordered by last message.

    Args:
        limit: Maximum number of results (1-100). Default: 20.
        offset: Pagination offset. Default: 0.

    Returns:
        Paginated list of conversations.
    """
    pool = await get_pool()

    async with pool.connection() as conn:
        cursor = await conn.execute(
            """
            SELECT phone_number, agent_id, thread_id, last_message,
                   last_message_at, message_count, created_at
            FROM conversations
            ORDER BY last_message_at DESC
            LIMIT %s OFFSET %s
            """,
            (limit, offset),
        )
        rows = await cursor.fetchall()

        # Total for pagination
        count_cursor = await conn.execute("SELECT COUNT(*) FROM conversations")
        count_row = await count_cursor.fetchone()
        total = count_row[0] if count_row else 0

    chats = [
        {
            "phone_number": row[0],
            "agent_id": row[1],
            "thread_id": row[2],
            "last_message": row[3],
            "last_message_at": row[4].isoformat() if row[4] else None,
            "message_count": row[5],
            "created_at": row[6].isoformat() if row[6] else None,
        }
        for row in rows
    ]

    return {"chats": chats, "total": total, "limit": limit, "offset": offset}


@router.get("/chats/{phone_number:path}")
async def get_chat_messages(
    phone_number: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Lists messages for a specific conversation.

    Args:
        phone_number: Sender's phone number.
        limit: Maximum number of results (1-200). Default: 50.
        offset: Pagination offset. Default: 0.

    Returns:
        List of messages in the conversation.
    """
    pool = await get_pool()

    async with pool.connection() as conn:
        cursor = await conn.execute(
            """
            SELECT id, agent_id, incoming_message, media_type,
                   normalized_input, media_processing_status,
                   response, status, created_at, processed_at,
                   media_processing_error, error
            FROM message_queue
            WHERE phone_number = %s
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """,
            (phone_number, limit, offset),
        )
        rows = await cursor.fetchall()

    messages = [
        {
            "id": row[0],
            "agent_id": row[1],
            "incoming_message": row[2],
            "media_type": row[3],
            "normalized_input": row[4],
            "media_processing_status": row[5],
            "response": row[6],
            "status": row[7],
            "created_at": row[8].isoformat() if row[8] else None,
            "processed_at": row[9].isoformat() if row[9] else None,
            "media_processing_error": row[10],
            "error": row[11],
        }
        for row in rows
    ]

    return {"phone_number": phone_number, "messages": messages}


@router.get("/metrics")
async def get_metrics() -> dict:
    """Operational metrics for the message queue.

    Returns:
        Metrics: total today, failures, average processing time, current queue.
    """
    pool = await get_pool()

    async with pool.connection() as conn:
        # Total messages today
        cursor = await conn.execute(
            """
            SELECT COUNT(*) FROM message_queue
            WHERE created_at >= CURRENT_DATE
            """
        )
        row = await cursor.fetchone()
        total_today = row[0] if row else 0

        # Failures today
        cursor = await conn.execute(
            """
            SELECT COUNT(*) FROM message_queue
            WHERE status = 'failed' AND created_at >= CURRENT_DATE
            """
        )
        row = await cursor.fetchone()
        failures_today = row[0] if row else 0

        # Average processing time (in seconds)
        cursor = await conn.execute(
            """
            SELECT AVG(EXTRACT(EPOCH FROM (processed_at - created_at)))
            FROM message_queue
            WHERE status = 'done' AND processed_at IS NOT NULL
              AND created_at >= CURRENT_DATE
            """
        )
        row = await cursor.fetchone()
        avg_processing_time = round(row[0], 2) if row and row[0] else None

        # Messages currently in the queue
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM message_queue WHERE status = 'queued'"
        )
        row = await cursor.fetchone()
        queue_size = row[0] if row else 0

    return {
        "total_today": total_today,
        "failures_today": failures_today,
        "avg_processing_time_seconds": avg_processing_time,
        "queue_size": queue_size,
    }
