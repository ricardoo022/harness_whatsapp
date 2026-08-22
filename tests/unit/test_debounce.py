"""Deterministic debounce test matrix.

Validates the debounce rules:
- Debounce applies to text only.
- A message with media never debounces (immediate entry).
- Before inserting media, pending text from the same phone+agent is flushed.
- Isolation by agent_id and phone_number.
- Concurrency guarded by pg_advisory_xact_lock.
- Correct interaction between debounce and retry/lease.

Known limitation: NumMedia > 1 within a single webhook is out of scope.
"""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from whatsapp_langchain.shared.queue import enqueue_or_buffer


@pytest.fixture
def mock_pool():
    """Mock pool with a fake connection via asynccontextmanager.

    Returns (pool, conn) so the executed SQL can be inspected.
    """
    conn = AsyncMock()
    pool = AsyncMock()

    @asynccontextmanager
    async def fake_connection():
        yield conn

    pool.connection = fake_connection
    return pool, conn


def lock_cursor():
    """Cursor for pg_advisory_xact_lock (first call in every operation)."""
    return AsyncMock()


def setup_no_existing(conn):
    """Configures the mock for: no existing message (new INSERT).

    Execute order: [lock, SELECT, INSERT].
    """
    select_cursor = AsyncMock()
    select_cursor.fetchone = AsyncMock(return_value=None)
    insert_cursor = AsyncMock()
    insert_cursor.fetchone = AsyncMock(return_value=(42,))

    conn.execute = AsyncMock(side_effect=[lock_cursor(), select_cursor, insert_cursor])


def setup_existing_text(conn, existing_id=10, existing_body="Hi"):
    """Configures the mock for: existing text message (debounce).

    Execute order: [lock, SELECT, UPDATE].
    """
    select_cursor = AsyncMock()
    select_cursor.fetchone = AsyncMock(return_value=(existing_id, existing_body))
    update_cursor = AsyncMock()

    conn.execute = AsyncMock(side_effect=[lock_cursor(), select_cursor, update_cursor])


def setup_media_no_pending(conn, new_id=50):
    """Configures the mock for media: no pending text to flush.

    Execute order: [lock, UPDATE(flush), INSERT].
    """
    flush_cursor = AsyncMock()
    flush_cursor.rowcount = 0
    insert_cursor = AsyncMock()
    insert_cursor.fetchone = AsyncMock(return_value=(new_id,))

    conn.execute = AsyncMock(side_effect=[lock_cursor(), flush_cursor, insert_cursor])


def setup_media_with_pending(conn, new_id=50, flushed_count=1):
    """Configures the mock for media: pending text that will be flushed.

    Execute order: [lock, UPDATE(flush), INSERT].
    """
    flush_cursor = AsyncMock()
    flush_cursor.rowcount = flushed_count
    insert_cursor = AsyncMock()
    insert_cursor.fetchone = AsyncMock(return_value=(new_id,))

    conn.execute = AsyncMock(side_effect=[lock_cursor(), flush_cursor, insert_cursor])


class TestTextDebounce:
    """Debounce of text messages (no media)."""

    async def test_first_text_creates_new_entry(self, mock_pool):
        """The first text message creates a new queue entry."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Hi",
        )

        assert result.is_buffered is False
        assert result.message_id == 42

    async def test_rapid_text_concatenates_body(self, mock_pool):
        """Fast texts from the same phone+agent concatenate in the body."""
        pool, conn = mock_pool
        setup_existing_text(conn, existing_id=10, existing_body="Hi")

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="How are you?",
        )

        assert result.is_buffered is True
        assert result.message_id == 10

        # calls[0]=lock, calls[1]=SELECT, calls[2]=UPDATE
        calls = conn.execute.call_args_list
        update_sql = calls[2][0][0]
        update_params = calls[2][0][1]
        assert "incoming_message" in update_sql
        assert "process_after" in update_sql
        # Body concatenated with \n
        assert update_params[0] == "Hi\nHow are you?"

    async def test_triple_text_concatenation_order(self, mock_pool):
        """Three fast texts concatenate in the correct order."""
        pool, conn = mock_pool
        setup_existing_text(conn, existing_id=10, existing_body="Hi\nHow are you?")

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="What's up?",
        )

        assert result.is_buffered is True
        # calls[0]=lock, calls[1]=SELECT, calls[2]=UPDATE
        calls = conn.execute.call_args_list
        update_params = calls[2][0][1]
        assert update_params[0] == "Hi\nHow are you?\nWhat's up?"

    async def test_text_debounce_resets_timer(self, mock_pool):
        """Debounce resets process_after to the new buffer."""
        pool, conn = mock_pool
        setup_existing_text(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="More text",
            buffer_seconds=3.0,
        )

        # calls[0]=lock, calls[1]=SELECT, calls[2]=UPDATE
        calls = conn.execute.call_args_list
        update_sql = calls[2][0][0]
        assert "process_after = %s" in update_sql

    async def test_select_only_text_messages(self, mock_pool):
        """The debounce query filters on media_url IS NULL."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Text",
        )

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_sql = calls[1][0][0]
        assert "media_url IS NULL" in select_sql

    async def test_text_insert_has_null_media(self, mock_pool):
        """A text insert always has media_url=NULL and media_type=NULL."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Plain text",
        )

        # calls[0]=lock, calls[1]=SELECT, calls[2]=INSERT
        calls = conn.execute.call_args_list
        insert_params = calls[2][0][1]
        # media_url and media_type must be None on a text insert
        assert insert_params[6] is None  # media_url
        assert insert_params[7] is None  # media_type


class TestMediaNoDebounce:
    """Messages with media never debounce."""

    async def test_media_inserts_immediately(self, mock_pool):
        """Media is inserted with process_after=NOW() (no buffer)."""
        pool, conn = mock_pool
        setup_media_no_pending(conn, new_id=50)

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        assert result.is_buffered is False
        assert result.message_id == 50

        # calls[0]=lock, calls[1]=UPDATE(flush), calls[2]=INSERT
        calls = conn.execute.call_args_list
        insert_sql = calls[2][0][0]
        assert "process_after" in insert_sql
        assert "NOW()" in insert_sql

    async def test_media_never_concatenates(self, mock_pool):
        """Media is never concatenated with an existing message."""
        pool, conn = mock_pool
        setup_media_no_pending(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Receipt photo",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        # calls[0]=lock, calls[1]=UPDATE(flush), calls[2]=INSERT
        calls = conn.execute.call_args_list
        assert len(calls) == 3
        flush_sql = calls[1][0][0]
        insert_sql = calls[2][0][0]
        assert "UPDATE" in flush_sql  # flush
        assert "INSERT" in insert_sql  # direct insert

    async def test_media_preserves_body_text(self, mock_pool):
        """Media with text in the body preserves the text on insert."""
        pool, conn = mock_pool
        setup_media_no_pending(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Check out this photo",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        # calls[0]=lock, calls[1]=UPDATE(flush), calls[2]=INSERT
        calls = conn.execute.call_args_list
        insert_params = calls[2][0][1]
        # Body is preserved on media
        assert insert_params[5] == "Check out this photo"
        # media_url and media_type present
        assert insert_params[6] == "https://api.twilio.com/media/img.jpg"
        assert insert_params[7] == "image/jpeg"


class TestMediaFlushPendingText:
    """Flushing pending text before inserting media."""

    async def test_flush_sets_process_after_now(self, mock_pool):
        """Flush sets process_after=NOW() for pending text."""
        pool, conn = mock_pool
        setup_media_with_pending(conn, flushed_count=1)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        # calls[0]=lock, calls[1]=UPDATE(flush), calls[2]=INSERT
        calls = conn.execute.call_args_list
        flush_sql = calls[1][0][0]
        flush_params = calls[1][0][1]

        # Flush SQL: process_after = NOW() only for pending text
        assert "SET process_after = NOW()" in flush_sql
        assert "status = 'queued'" in flush_sql
        assert "process_after > NOW()" in flush_sql
        assert "media_url IS NULL" in flush_sql
        # Params: phone_number, agent_id
        assert flush_params == ("+5511999999999", "assistant")

    async def test_flush_only_same_phone_and_agent(self, mock_pool):
        """Flush is isolated by phone_number + agent_id."""
        pool, conn = mock_pool
        setup_media_with_pending(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511111111111",
            agent_id="bot_a",
            body="",
            media_url="https://api.twilio.com/media/audio.ogg",
            media_type="audio/ogg",
        )

        # calls[0]=lock, calls[1]=UPDATE(flush)
        calls = conn.execute.call_args_list
        flush_params = calls[1][0][1]
        assert flush_params == ("+5511111111111", "bot_a")

    async def test_no_pending_text_skips_flush_log(self, mock_pool):
        """If there's no pending text, the flush is a no-op (rowcount=0)."""
        pool, conn = mock_pool
        setup_media_no_pending(conn)

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        # Media is inserted normally
        assert result.is_buffered is False

    async def test_flush_does_not_affect_queued_media(self, mock_pool):
        """Regression: flush never brings forward queued media, only text."""
        pool, conn = mock_pool
        setup_media_with_pending(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="",
            media_url="https://api.twilio.com/media/img2.jpg",
            media_type="image/jpeg",
        )

        # calls[0]=lock, calls[1]=UPDATE(flush)
        calls = conn.execute.call_args_list
        flush_sql = calls[1][0][0]
        # Flush is restricted to text: media_url IS NULL prevents touching queued media
        assert "media_url IS NULL" in flush_sql


class TestAgentIsolation:
    """Debounce is isolated by agent_id."""

    async def test_different_agents_no_debounce(self, mock_pool):
        """Messages for different agents never debounce."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="bot_b",
            body="Hi bot B",
        )

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_params = calls[1][0][1]
        # The SELECT filters on agent_id
        assert select_params[1] == "bot_b"

    async def test_select_includes_agent_filter(self, mock_pool):
        """The debounce query includes an agent_id filter."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="custom_agent",
            body="Test",
        )

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_sql = calls[1][0][0]
        assert "agent_id = %s" in select_sql


class TestPhoneIsolation:
    """Debounce is isolated by phone_number."""

    async def test_different_phones_no_debounce(self, mock_pool):
        """Messages from different phones never debounce."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5522222222222",
            agent_id="assistant",
            body="Hi",
        )

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_params = calls[1][0][1]
        # The SELECT filters on phone_number
        assert select_params[0] == "+5522222222222"


class TestDebounceWithRetry:
    """Interaction between debounce and retry/lease."""

    async def test_debounce_only_queued_status(self, mock_pool):
        """Debounce only considers messages with status='queued'."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Text",
        )

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_sql = calls[1][0][0]
        assert "status = 'queued'" in select_sql

    async def test_debounce_only_future_process_after(self, mock_pool):
        """Debounce only considers messages with process_after > NOW()."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Text",
        )

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_sql = calls[1][0][0]
        assert "process_after > NOW()" in select_sql

    async def test_debounce_ignores_processing_messages(self, mock_pool):
        """Messages in 'processing' don't participate in debounce."""
        pool, conn = mock_pool
        # Mock returns None (no queued message found)
        # Even if messages in 'processing' exist, the SELECT filters them out
        setup_no_existing(conn)

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Text",
        )

        # Creates a new entry (no debounce with processing)
        assert result.is_buffered is False


class TestSequentialTextThenMedia:
    """Scenario: text followed by media from the same user."""

    async def test_text_then_media_flushes_text(self, mock_pool):
        """When media arrives after text, the pending text is flushed."""
        pool, conn = mock_pool
        setup_media_with_pending(conn, new_id=51, flushed_count=1)

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Photo",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        # calls[0]=lock, calls[1]=UPDATE(flush), calls[2]=INSERT
        calls = conn.execute.call_args_list
        assert len(calls) == 3

        flush_sql = calls[1][0][0]
        assert "SET process_after = NOW()" in flush_sql

        insert_sql = calls[2][0][0]
        assert "INSERT" in insert_sql
        assert result.message_id == 51

    async def test_media_then_text_no_debounce_into_media(self, mock_pool):
        """Text after media never debounces into the media (media_url IS NULL)."""
        pool, conn = mock_pool
        # SELECT finds nothing (media has process_after=NOW()
        # and/or media_url IS NOT NULL)
        setup_no_existing(conn)

        result = await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Describe the image",
        )

        assert result.is_buffered is False

        # calls[0]=lock, calls[1]=SELECT
        calls = conn.execute.call_args_list
        select_sql = calls[1][0][0]
        assert "media_url IS NULL" in select_sql


class TestThreadIdGeneration:
    """Thread ID is generated as phone:agent_id."""

    async def test_thread_id_format(self, mock_pool):
        """Thread ID follows the 'phone:agent_id' format."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="waitlist_negotiator",
            body="Hi",
        )

        # calls[0]=lock, calls[1]=SELECT, calls[2]=INSERT
        calls = conn.execute.call_args_list
        insert_params = calls[2][0][1]
        # thread_id is the 5th param (index 4)
        assert insert_params[4] == "+5511999999999:waitlist_negotiator"


class TestAdvisoryLock:
    """Concurrency guarded by pg_advisory_xact_lock."""

    async def test_lock_called_before_any_operation(self, mock_pool):
        """The advisory lock is the first call inside the transaction."""
        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Hi",
        )

        calls = conn.execute.call_args_list
        lock_sql = calls[0][0][0]
        assert "pg_advisory_xact_lock" in lock_sql

    async def test_lock_uses_deterministic_key(self, mock_pool):
        """The lock key is deterministic for the same phone+agent."""
        import hashlib

        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="Hi",
        )

        calls = conn.execute.call_args_list
        lock_key = calls[0][0][1][0]

        # Computes the expected value
        thread_id = "+5511999999999:assistant"
        expected = int.from_bytes(
            hashlib.sha256(thread_id.encode()).digest()[:8],
            byteorder="big",
            signed=True,
        )
        assert lock_key == expected

    async def test_different_phone_different_lock(self, mock_pool):
        """Different phones produce different locks."""
        import hashlib

        pool, conn = mock_pool
        setup_no_existing(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5522222222222",
            agent_id="assistant",
            body="Hi",
        )

        calls = conn.execute.call_args_list
        lock_key = calls[0][0][1][0]

        # The lock for another phone must differ
        other_thread = "+5511999999999:assistant"
        other_key = int.from_bytes(
            hashlib.sha256(other_thread.encode()).digest()[:8],
            byteorder="big",
            signed=True,
        )
        assert lock_key != other_key

    async def test_media_also_acquires_lock(self, mock_pool):
        """Media also acquires the advisory lock before the flush."""
        pool, conn = mock_pool
        setup_media_no_pending(conn)

        await enqueue_or_buffer(
            pool,
            phone_number="+5511999999999",
            agent_id="assistant",
            body="",
            media_url="https://api.twilio.com/media/img.jpg",
            media_type="image/jpeg",
        )

        calls = conn.execute.call_args_list
        lock_sql = calls[0][0][0]
        assert "pg_advisory_xact_lock" in lock_sql
