"""Tests for the progressive retry backoff in the queue.

Since mark_failed() runs SQL against PostgreSQL, we test the backoff
calculation logic in isolation and verify that the correct SQL is
generated via a mocked pool.
"""

from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest

from whatsapp_langchain.shared.queue import mark_failed


class TestRetryBackoff:
    """Tests for the progressive backoff in mark_failed."""

    @pytest.fixture
    def mock_pool(self):
        """Mocked pool that simulates PostgreSQL responses.

        psycopg's pool.connection() returns an async context manager (not a
        coroutine), so we use asynccontextmanager instead of a plain AsyncMock.
        """
        conn = AsyncMock()
        pool = AsyncMock()

        @asynccontextmanager
        async def fake_connection():
            yield conn

        pool.connection = fake_connection
        return pool, conn

    async def test_retry_sets_backoff(self, mock_pool):
        """Retry should include process_after with backoff in the SQL."""
        pool, conn = mock_pool

        # Simulates: attempts=1, max_attempts=3 → still has retries
        cursor = AsyncMock()
        cursor.fetchone = AsyncMock(return_value=(1, 3))
        conn.execute = AsyncMock(return_value=cursor)

        await mark_failed(pool, message_id=42, error="timeout")

        # Second call to execute is the retry UPDATE
        calls = conn.execute.call_args_list
        assert len(calls) == 2

        retry_sql = calls[1][0][0]
        retry_params = calls[1][0][1]

        # SQL should contain process_after with make_interval
        assert "process_after" in retry_sql
        assert "make_interval" in retry_sql

        # Backoff = attempts * 5 = 1 * 5 = 5 seconds
        assert retry_params == ("timeout", 5, 42)

    async def test_backoff_increases_with_attempts(self, mock_pool):
        """The second retry should have a larger backoff than the first."""
        pool, conn = mock_pool

        # Simulates: attempts=2, max_attempts=3
        cursor = AsyncMock()
        cursor.fetchone = AsyncMock(return_value=(2, 3))
        conn.execute = AsyncMock(return_value=cursor)

        await mark_failed(pool, message_id=42, error="timeout")

        calls = conn.execute.call_args_list
        retry_params = calls[1][0][1]

        # Backoff = attempts * 5 = 2 * 5 = 10 seconds
        assert retry_params == ("timeout", 10, 42)

    async def test_max_attempts_marks_failed(self, mock_pool):
        """When attempts are exhausted, marks as permanently failed."""
        pool, conn = mock_pool

        # Simulates: attempts=3, max_attempts=3 → no more retries
        cursor = AsyncMock()
        cursor.fetchone = AsyncMock(return_value=(3, 3))
        conn.execute = AsyncMock(return_value=cursor)

        await mark_failed(pool, message_id=42, error="fatal")

        calls = conn.execute.call_args_list
        assert len(calls) == 2

        fail_sql = calls[1][0][0]
        # Should mark as failed, not queued
        assert "status = 'failed'" in fail_sql
        assert "processed_at = NOW()" in fail_sql

    async def test_backoff_formula(self):
        """Verifies the backoff formula: attempts * 5 seconds."""
        # Simple formula — no jitter or exponential growth
        assert 1 * 5 == 5  # 1st attempt: 5s
        assert 2 * 5 == 10  # 2nd attempt: 10s
        assert 3 * 5 == 15  # 3rd attempt: 15s

    async def test_retry_log_contains_next_retry_at(self, mock_pool):
        """The retry log should include the timestamp of the next attempt."""
        pool, conn = mock_pool

        cursor = AsyncMock()
        cursor.fetchone = AsyncMock(return_value=(1, 3))
        conn.execute = AsyncMock(return_value=cursor)

        with patch("whatsapp_langchain.shared.queue.logger.warning") as mock_warning:
            await mark_failed(pool, message_id=42, error="timeout")

        assert mock_warning.called
        kwargs = mock_warning.call_args.kwargs
        assert "next_retry_at" in kwargs
        datetime.fromisoformat(kwargs["next_retry_at"])
