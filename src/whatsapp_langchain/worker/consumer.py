"""Queue message consumer.

Encapsulates the PostgreSQL queue polling logic.
The Worker calls claim_next_message() in a loop to fetch messages.

Usage:
    from whatsapp_langchain.worker.consumer import claim_next_message

    message = await claim_next_message(pool, lease_seconds=60)
    if message:
        await process_message(message)
"""

import structlog
from psycopg_pool import AsyncConnectionPool

from whatsapp_langchain.shared.models import MessageQueue
from whatsapp_langchain.shared.queue import claim_next

logger = structlog.get_logger()


async def claim_next_message(
    pool: AsyncConnectionPool,
    lease_seconds: int = 60,
) -> MessageQueue | None:
    """Fetches the next ready message from the queue.

    Wrapper around shared/queue.claim_next() with contextual logging
    for the Worker.

    Args:
        pool: psycopg connection pool.
        lease_seconds: Seconds to lock for processing.

    Returns:
        MessageQueue if a message is available, None if the queue is empty.
    """
    message = await claim_next(pool, lease_seconds=lease_seconds)

    if message is None:
        logger.debug("queue_empty")

    return message
