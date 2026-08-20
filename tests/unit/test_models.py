"""Validation tests for the Pydantic models."""

import pytest
from pydantic import ValidationError

from whatsapp_langchain.shared.models import (
    EnqueueResult,
    MessageQueue,
    MessageStatus,
    TwilioWebhookPayload,
)


class TestMessageStatus:
    """Tests for the MessageStatus enum."""

    def test_status_values(self):
        """Verifies that all expected statuses exist."""
        assert MessageStatus.QUEUED == "queued"
        assert MessageStatus.PROCESSING == "processing"
        assert MessageStatus.DONE == "done"
        assert MessageStatus.FAILED == "failed"


class TestMessageQueue:
    """Tests for the MessageQueue model."""

    def test_minimal_message(self):
        """Creates a message with the minimal required fields."""
        msg = MessageQueue(
            id=1,
            phone_number="+5511999999999",
            agent_id="waitlist_negotiator",
            thread_id="+5511999999999:waitlist_negotiator",
            incoming_message="Olá!",
        )
        assert msg.status == MessageStatus.QUEUED
        assert msg.attempts == 0
        assert msg.max_attempts == 3
        assert msg.media_url is None

    def test_message_with_media(self):
        """Creates a message with attached media."""
        msg = MessageQueue(
            id=1,
            phone_number="+5511999999999",
            agent_id="waitlist_negotiator",
            thread_id="+5511999999999:waitlist_negotiator",
            incoming_message="Veja esta foto",
            media_url="https://example.com/image.jpg",
            media_type="image/jpeg",
        )
        assert msg.media_url == "https://example.com/image.jpg"
        assert msg.media_type == "image/jpeg"

    def test_message_missing_required_field(self):
        """Fails if a required field is missing."""
        with pytest.raises(ValidationError):
            MessageQueue(
                id=1,
                phone_number="+5511999999999",
                # agent_id missing
                thread_id="test",
                incoming_message="Olá!",
            )


class TestTwilioWebhookPayload:
    """Tests for the TwilioWebhookPayload model."""

    def test_full_payload(self):
        """Full Twilio payload."""
        payload = TwilioWebhookPayload(
            MessageSid="SM123",
            From="whatsapp:+5511999999999",
            To="whatsapp:+14155238886",
            Body="Olá, tudo bem?",
            NumMedia="0",
        )
        assert payload.MessageSid == "SM123"
        assert payload.Body == "Olá, tudo bem?"

    def test_payload_with_media(self):
        """Payload with attached media."""
        payload = TwilioWebhookPayload(
            MessageSid="SM456",
            From="whatsapp:+5511999999999",
            To="whatsapp:+14155238886",
            Body="",
            NumMedia="1",
            MediaUrl0="https://api.twilio.com/media/123",
            MediaContentType0="image/jpeg",
        )
        assert payload.MediaUrl0 == "https://api.twilio.com/media/123"
        assert payload.MediaContentType0 == "image/jpeg"

    def test_payload_defaults(self):
        """Optional fields have correct defaults."""
        payload = TwilioWebhookPayload(
            MessageSid="SM789",
            From="whatsapp:+5511999999999",
            To="whatsapp:+14155238886",
        )
        assert payload.Body == ""
        assert payload.NumMedia == "0"
        assert payload.MediaUrl0 is None


class TestEnqueueResult:
    """Tests for the EnqueueResult model."""

    def test_new_message(self):
        """Result for a new message in the queue."""
        result = EnqueueResult(message_id=42)
        assert result.message_id == 42
        assert result.is_buffered is False

    def test_buffered_message(self):
        """Result for a merged (debounce) message."""
        result = EnqueueResult(message_id=42, is_buffered=True)
        assert result.is_buffered is True
