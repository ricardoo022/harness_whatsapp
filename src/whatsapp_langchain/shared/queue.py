"""PostgreSQL queue operations.

Module shared between the API and the Worker to manipulate the
message_queue table. The API inserts messages (enqueue), the Worker
consumes them (claim) and finalizes them (mark_done/failed).

Debounce groups fast messages from the same sender: if the user sends
3 messages within 2 seconds, they get concatenated into a single queue
entry.

Usage:
    from whatsapp_langchain.shared.queue import enqueue_or_buffer

    result = await enqueue_or_buffer(pool, phone="+55...", body="Olá")
    message = await claim_next(pool, lease_seconds=60)
"""

import hashlib
from datetime import UTC, datetime, timedelta

import structlog
from psycopg_pool import AsyncConnectionPool

from whatsapp_langchain.shared.models import EnqueueResult, MessageQueue

logger = structlog.get_logger()


async def enqueue_or_buffer(
    pool: AsyncConnectionPool,
    phone_number: str,
    agent_id: str,
    body: str,
    media_url: str | None = None,
    media_type: str | None = None,
    to_number: str | None = None,
    message_id: str | None = None,
    buffer_seconds: float = 2.0,
) -> EnqueueResult:
    """Inserts a message into the queue or merges it with a pending one (debounce).

    Debounce rules:
    - Debounce applies to text only (media_url IS NULL).
    - A message with media never debounces (immediate entry).
    - Before inserting media, flushes any pending text from the same
      phone+agent so the worker processes the text BEFORE the media
      (ordered by created_at).
    - Concurrency guarded by pg_advisory_xact_lock(hash(phone+agent)).

    Known limitation: NumMedia > 1 within a single webhook is out of scope.

    Args:
        pool: psycopg connection pool.
        phone_number: Sender's phone number (E.164).
        agent_id: ID of the agent that will process it.
        body: Message text.
        media_url: Attached media URL (optional).
        media_type: Media MIME type (optional).
        to_number: Recipient number (optional).
        message_id: External message ID, e.g. Twilio MessageSid (optional).
        buffer_seconds: Debounce seconds. Default: 2.0.

    Returns:
        EnqueueResult with message_id and whether it was buffered.
    """
    thread_id = f"{phone_number}:{agent_id}"
    has_media = media_url is not None

    # Deterministic hash for pg_advisory_xact_lock.
    # Uses the first 8 bytes of SHA-256 as a signed int64, giving a unique
    # key per phone+agent with no practical collision risk.
    lock_key = int.from_bytes(
        hashlib.sha256(thread_id.encode()).digest()[:8],
        byteorder="big",
        signed=True,
    )

    async with pool.connection() as conn:
        # Transactional lock: serializes debounce for the same phone+agent.
        # Released automatically on transaction commit/rollback.
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (lock_key,))

        if has_media:
            # Media: flush pending text and insert immediately.
            # The flush brings forward the process_after of texts still
            # debouncing, so the worker processes them before the media
            # (via created_at ordering).
            flushed = await conn.execute(
                """
                UPDATE message_queue
                SET process_after = NOW(),
                    updated_at = NOW()
                WHERE phone_number = %s
                  AND agent_id = %s
                  AND status = 'queued'
                  AND process_after > NOW()
                  AND media_url IS NULL
                """,
                (phone_number, agent_id),
            )
            if flushed.rowcount and flushed.rowcount > 0:
                logger.info(
                    "text_flushed_for_media",
                    phone=phone_number,
                    agent_id=agent_id,
                    flushed_count=flushed.rowcount,
                )

            # Insert media with process_after=NOW() (no buffer)
            cursor = await conn.execute(
                """
                INSERT INTO message_queue
                    (message_id, phone_number, to_number, agent_id,
                     thread_id, incoming_message, media_url, media_type,
                     process_after)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                RETURNING id
                """,
                (
                    message_id,
                    phone_number,
                    to_number,
                    agent_id,
                    thread_id,
                    body,
                    media_url,
                    media_type,
                ),
            )
            row = await cursor.fetchone()
            assert row is not None
            new_id = row[0]
            await conn.commit()

            logger.info(
                "media_message_enqueued",
                message_id=new_id,
                phone=phone_number,
                agent_id=agent_id,
            )
            return EnqueueResult(message_id=new_id, is_buffered=False)

        # Text: normal debounce (merges with pending text if any)
        process_after = datetime.now(UTC) + timedelta(seconds=buffer_seconds)

        # Looks for pending text to debounce against (media_url IS NULL
        # ensures we never debounce text into a media message)
        cursor = await conn.execute(
            """
            SELECT id, incoming_message
            FROM message_queue
            WHERE phone_number = %s
              AND agent_id = %s
              AND status = 'queued'
              AND process_after > NOW()
              AND media_url IS NULL
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (phone_number, agent_id),
        )
        existing = await cursor.fetchone()

        if existing:
            # Debounce: concatenate text and reset the timer
            existing_id, existing_body = existing
            new_body = f"{existing_body}\n{body}"

            await conn.execute(
                """
                UPDATE message_queue
                SET incoming_message = %s,
                    process_after = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (new_body, process_after, existing_id),
            )
            await conn.commit()

            logger.info(
                "message_buffered",
                message_id=existing_id,
                phone=phone_number,
                agent_id=agent_id,
            )
            return EnqueueResult(message_id=existing_id, is_buffered=True)

        # New text message on the queue
        cursor = await conn.execute(
            """
            INSERT INTO message_queue
                (message_id, phone_number, to_number, agent_id, thread_id,
                 incoming_message, media_url, media_type, process_after)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                message_id,
                phone_number,
                to_number,
                agent_id,
                thread_id,
                body,
                None,
                None,
                process_after,
            ),
        )
        row = await cursor.fetchone()
        assert row is not None
        new_id = row[0]
        await conn.commit()

        logger.info(
            "message_enqueued",
            message_id=new_id,
            phone=phone_number,
            agent_id=agent_id,
        )
        return EnqueueResult(message_id=new_id, is_buffered=False)


async def claim_next(
    pool: AsyncConnectionPool,
    lease_seconds: int = 60,
) -> MessageQueue | None:
    """Finds and reserves the next message ready for processing.

    Uses FOR UPDATE SKIP LOCKED for safe concurrency across multiple workers.
    Only returns messages with process_after <= NOW() (debounce complete)
    and within the attempts limit.

    Args:
        pool: psycopg connection pool.
        lease_seconds: Seconds to lock for the worker to process.

    Returns:
        MessageQueue if a message is available, None otherwise.
    """
    lease_until = datetime.now(UTC) + timedelta(seconds=lease_seconds)

    async with pool.connection() as conn:
        # Avoids messages stuck in processing forever after a crash:
        # if the lease expired and there are no attempts left, marks it as failed.
        await conn.execute(
            """
            UPDATE message_queue
            SET status = 'failed',
                error = COALESCE(
                    error,
                    'Processing lease expired after max attempts'
                ),
                processed_at = NOW(),
                updated_at = NOW()
            WHERE status = 'processing'
              AND lease_until IS NOT NULL
              AND lease_until <= NOW()
              AND attempts >= max_attempts
            """
        )

        cursor = await conn.execute(
            """
            UPDATE message_queue
            SET status = 'processing',
                lease_until = %s,
                attempts = attempts + 1,
                updated_at = NOW()
            WHERE id = (
                SELECT id FROM message_queue
                WHERE (
                    status = 'queued'
                    AND process_after <= NOW()
                    AND attempts < max_attempts
                )
                OR (
                    status = 'processing'
                    AND lease_until IS NOT NULL
                    AND lease_until <= NOW()
                    AND attempts < max_attempts
                )
                ORDER BY created_at ASC
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, message_id, phone_number, to_number, agent_id, thread_id,
                      incoming_message, media_url, media_type,
                      normalized_input, media_processing_status, media_processing_error,
                      status,
                      process_after, attempts, max_attempts, lease_until,
                      response, error, created_at, updated_at, processed_at
            """,
            (lease_until,),
        )
        row = await cursor.fetchone()
        await conn.commit()

        if row is None:
            return None

        message = MessageQueue(
            id=row[0],
            message_id=row[1],
            phone_number=row[2],
            to_number=row[3],
            agent_id=row[4],
            thread_id=row[5],
            incoming_message=row[6],
            media_url=row[7],
            media_type=row[8],
            normalized_input=row[9],
            media_processing_status=row[10],
            media_processing_error=row[11],
            status=row[12],
            process_after=row[13],
            attempts=row[14],
            max_attempts=row[15],
            lease_until=row[16],
            response=row[17],
            error=row[18],
            created_at=row[19],
            updated_at=row[20],
            processed_at=row[21],
        )

        logger.info(
            "message_claimed",
            message_id=message.id,
            phone=message.phone_number,
            agent_id=message.agent_id,
            attempt=message.attempts,
        )
        return message


async def mark_done(
    pool: AsyncConnectionPool,
    message_id: int,
    response: str,
    normalized_input: str | None = None,
    media_processing_status: str | None = None,
    media_processing_error: str | None = None,
) -> None:
    """Marks a message as successfully processed.

    Args:
        pool: psycopg connection pool.
        message_id: ID of the message in the queue.
        response: Response generated by the agent.
        normalized_input: Normalized text sent to the agent.
        media_processing_status: Result of media preprocessing.
        media_processing_error: Media preprocessing error, if any.
    """
    async with pool.connection() as conn:
        await conn.execute(
            """
            UPDATE message_queue
            SET status = 'done',
                response = %s,
                normalized_input = COALESCE(%s, normalized_input),
                media_processing_status = COALESCE(%s, media_processing_status),
                media_processing_error = COALESCE(%s, media_processing_error),
                processed_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                response,
                normalized_input,
                media_processing_status,
                media_processing_error,
                message_id,
            ),
        )
        await conn.commit()

    logger.info("message_done", message_id=message_id)


async def mark_failed(
    pool: AsyncConnectionPool,
    message_id: int,
    error: str,
) -> None:
    """Marks a message as failed.

    If it still has attempts remaining, goes back to 'queued' for retry.
    Otherwise, marks it as permanently 'failed'.

    Args:
        pool: psycopg connection pool.
        message_id: ID of the message in the queue.
        error: Error description.
    """
    async with pool.connection() as conn:
        # Checks whether there are attempts remaining
        cursor = await conn.execute(
            "SELECT attempts, max_attempts FROM message_queue WHERE id = %s",
            (message_id,),
        )
        row = await cursor.fetchone()

        if row and row[0] < row[1]:
            # Attempts remaining: goes back to the queue with progressive backoff
            # Each attempt waits attempts * 5s before being reprocessed
            backoff_seconds = row[0] * 5
            next_retry_at = datetime.now(UTC) + timedelta(seconds=backoff_seconds)
            await conn.execute(
                """
                UPDATE message_queue
                SET status = 'queued',
                    error = %s,
                    lease_until = NULL,
                    process_after = NOW() + make_interval(secs => %s),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (error, backoff_seconds, message_id),
            )
            logger.warning(
                "message_retry",
                message_id=message_id,
                attempt=row[0],
                max_attempts=row[1],
                backoff_seconds=backoff_seconds,
                next_retry_at=next_retry_at.isoformat(),
                error=error,
            )
        else:
            # No attempts left: permanent failure
            await conn.execute(
                """
                UPDATE message_queue
                SET status = 'failed',
                    error = %s,
                    processed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (error, message_id),
            )
            logger.error(
                "message_failed",
                message_id=message_id,
                error=error,
            )

        await conn.commit()


async def upsert_conversation(
    pool: AsyncConnectionPool,
    phone_number: str,
    agent_id: str,
    last_message: str,
) -> None:
    """Updates or creates a conversation record.

    Used after every processed message to keep the conversation history
    up to date (for the admin panel).

    Args:
        pool: psycopg connection pool.
        phone_number: Sender's phone number.
        agent_id: Agent ID.
        last_message: Last processed message.
    """
    thread_id = f"{phone_number}:{agent_id}"

    async with pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO conversations (
                phone_number, agent_id, thread_id,
                last_message, last_message_at, message_count)
            VALUES (%s, %s, %s, %s, NOW(), 1)
            ON CONFLICT (phone_number, agent_id) DO UPDATE SET
                last_message = EXCLUDED.last_message,
                last_message_at = NOW(),
                message_count = conversations.message_count + 1,
                updated_at = NOW()
            """,
            (phone_number, agent_id, thread_id, last_message),
        )
        await conn.commit()
