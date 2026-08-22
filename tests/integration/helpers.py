"""Shared helpers for E2E integration tests.

Utility functions to interact with the database, send webhooks,
and wait for terminal states during tests.

Prerequisite: Docker stack running (make up).
"""

from __future__ import annotations

import os
import time
import uuid

import httpx
import psycopg

DEFAULT_DB_URL = "postgresql://postgres:postgres@localhost:5432/whatsapp_langchain"
API_BASE_URL = "http://localhost:8000"
TEST_INTERNAL_SERVICE_TOKEN = "test-internal-token"


def get_db_url() -> str:
    """Returns the database connection URL."""
    return os.getenv("DATABASE_URL", DEFAULT_DB_URL)


def get_admin_api_headers() -> dict[str, str]:
    """Returns headers for protected admin routes."""
    token = os.getenv("INTERNAL_SERVICE_TOKEN", TEST_INTERNAL_SERVICE_TOKEN)
    return {"Authorization": f"Bearer {token}"}


def unique_phone(ddd: str = "99") -> str:
    """Generates a unique phone number for test isolation."""
    return f"+55{ddd}{uuid.uuid4().int % 10**8:08d}"


def unique_sid(prefix: str = "SM") -> str:
    """Generates a unique MessageSid in Twilio's format."""
    return f"{prefix}{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------------------
# Database queries
# ---------------------------------------------------------------------------


def query_message_status(db_url: str, message_sid: str) -> tuple | None:
    """Fetches status, response, error, and media_type of a message by SID."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT status, response, error, media_type
                FROM message_queue
                WHERE message_id = %s
                ORDER BY id DESC
                LIMIT 1
                """,
                (message_sid,),
            )
            return cur.fetchone()


def query_conversation(db_url: str, phone_number: str, agent_id: str) -> tuple | None:
    """Fetches conversation data: message_count, last_message, thread_id."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT message_count, last_message, thread_id
                FROM conversations
                WHERE phone_number = %s AND agent_id = %s
                """,
                (phone_number, agent_id),
            )
            return cur.fetchone()


def count_queue_entries(
    db_url: str,
    phone_number: str,
    agent_id: str,
    status: str | None = None,
) -> int:
    """Counts queue entries for a phone+agent, optionally filtered by status."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            if status:
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM message_queue
                    WHERE phone_number = %s AND agent_id = %s AND status = %s
                    """,
                    (phone_number, agent_id, status),
                )
            else:
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM message_queue
                    WHERE phone_number = %s AND agent_id = %s
                    """,
                    (phone_number, agent_id),
                )
            row = cur.fetchone()
            return int(row[0]) if row else 0


def query_queue_entry(db_url: str, phone_number: str, agent_id: str) -> tuple | None:
    """Fetches the most recent queue entry: id, incoming_message, status, response."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, incoming_message, status, response
                FROM message_queue
                WHERE phone_number = %s AND agent_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (phone_number, agent_id),
            )
            return cur.fetchone()


def memory_count_for_user(
    db_url: str, user_id: str, contains: str | None = None
) -> int:
    """Counts memories in the store for a user, optionally filtered by content."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            if contains:
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM store
                    WHERE prefix = %s
                      AND value->>'memory' ILIKE %s
                    """,
                    (f"{user_id}.memories", f"%{contains}%"),
                )
            else:
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM store
                    WHERE prefix = %s
                    """,
                    (f"{user_id}.memories",),
                )
            row = cur.fetchone()
            return int(row[0]) if row else 0


def clear_thread_checkpoints(db_url: str, thread_id: str) -> None:
    """Removes the thread's history to force recall via the store."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM checkpoint_writes WHERE thread_id = %s",
                (thread_id,),
            )
            cur.execute(
                "DELETE FROM checkpoints WHERE thread_id = %s",
                (thread_id,),
            )
        conn.commit()


# ---------------------------------------------------------------------------
# Polling waits
# ---------------------------------------------------------------------------


def wait_terminal_status(
    db_url: str,
    message_sid: str,
    timeout_seconds: int = 90,
) -> tuple:
    """Waits for a message to reach a terminal status (done/failed) via polling."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        row = query_message_status(db_url, message_sid)
        if row and row[0] in {"done", "failed"}:
            return row
        time.sleep(1)
    raise AssertionError(
        f"Message {message_sid} did not finish within {timeout_seconds}s"
    )


def wait_memory_saved(
    db_url: str,
    user_id: str,
    contains: str,
    timeout_seconds: int = 60,
) -> None:
    """Waits for a memory with specific content to be saved to the store."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        if memory_count_for_user(db_url, user_id, contains=contains) > 0:
            return
        time.sleep(1)
    raise AssertionError(f"Memory containing '{contains}' was not found for {user_id}")


def wait_conversation_count(
    db_url: str,
    phone_number: str,
    agent_id: str,
    expected_count: int,
    timeout_seconds: int = 90,
) -> tuple:
    """Waits for conversations.message_count to reach the expected value."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        row = query_conversation(db_url, phone_number, agent_id)
        if row and row[0] >= expected_count:
            return row
        time.sleep(1)
    raise AssertionError(
        f"Conversation for {phone_number} did not reach {expected_count} messages "
        f"within {timeout_seconds}s"
    )


def wait_queue_done(
    db_url: str,
    phone_number: str,
    agent_id: str,
    timeout_seconds: int = 90,
) -> None:
    """Waits for a phone+agent's queued messages to leave queued/processing."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        pending = count_queue_entries(db_url, phone_number, agent_id, status="queued")
        processing = count_queue_entries(
            db_url, phone_number, agent_id, status="processing"
        )
        if pending == 0 and processing == 0:
            return
        time.sleep(1)
    raise AssertionError(
        f"Queue for {phone_number} did not drain within {timeout_seconds}s"
    )


# ---------------------------------------------------------------------------
# Sending webhooks
# ---------------------------------------------------------------------------


def send_webhook(
    phone: str,
    body: str,
    agent: str = "waitlist_negotiator",
    message_sid: str | None = None,
    timeout: int = 10,
) -> httpx.Response:
    """Sends a POST to /webhook/twilio simulating a Twilio message."""
    sid = message_sid or unique_sid()
    return httpx.post(
        f"{API_BASE_URL}/webhook/twilio?agent={agent}",
        data={
            "MessageSid": sid,
            "From": f"whatsapp:{phone}",
            "To": "whatsapp:+14155238886",
            "Body": body,
            "NumMedia": "0",
        },
        timeout=timeout,
    )


def send_webhook_and_wait(
    db_url: str,
    phone: str,
    body: str,
    agent: str = "waitlist_negotiator",
    timeout_seconds: int = 90,
) -> tuple[str, tuple]:
    """Sends a webhook and waits for a terminal status. Returns (sid, row)."""
    sid = unique_sid()
    response = send_webhook(phone, body, agent=agent, message_sid=sid)
    assert response.status_code == 200, f"Webhook returned {response.status_code}"
    row = wait_terminal_status(db_url, sid, timeout_seconds=timeout_seconds)
    return sid, row
