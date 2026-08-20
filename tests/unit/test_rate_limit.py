"""Tests for the in-memory rate limiter."""

import time

import pytest
from fastapi import HTTPException

from whatsapp_langchain.server.dependencies import check_rate_limit, request_history


@pytest.fixture(autouse=True)
def clear_history():
    """Clears the request history between tests."""
    request_history.clear()
    yield
    request_history.clear()


class TestRateLimit:
    """Tests for the sliding window rate limiter."""

    async def test_allows_within_limit(self):
        """Allows requests within the limit."""
        # Default limit: 30/hour
        for _ in range(5):
            await check_rate_limit("+5511999999999")
        # No exception = within the limit

    async def test_blocks_over_limit(self, monkeypatch):
        """Blocks when the limit is exceeded."""
        # Sets a low limit for the test
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "rate_limit_per_hour", 3)

        # First 3 go through
        for _ in range(3):
            await check_rate_limit("+5511999999999")

        # The 4th should be blocked
        with pytest.raises(HTTPException) as exc_info:
            await check_rate_limit("+5511999999999")
        assert exc_info.value.status_code == 429

    async def test_different_phones_independent(self, monkeypatch):
        """Rate limit is independent per phone number."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "rate_limit_per_hour", 2)

        # Phone A: 2 requests (at the limit)
        await check_rate_limit("+5511111111111")
        await check_rate_limit("+5511111111111")

        # Phone B: can still go through
        await check_rate_limit("+5522222222222")

    async def test_old_requests_expire(self, monkeypatch):
        """Old requests (>1h) don't count toward the limit."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "rate_limit_per_hour", 2)

        # Simulates requests from 2 hours ago
        old_time = time.time() - 7200
        request_history["+5511999999999"] = [old_time, old_time]

        # Should allow new requests (the old ones expired)
        await check_rate_limit("+5511999999999")
