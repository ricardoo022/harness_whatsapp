"""Tests for the send_message -> mark_done / mark_failed flow in the processor.

Guarantees that:
- mark_done does NOT run when send_message fails
- mark_failed IS called on a send error
- the media auto-response also follows the rule (sends before mark_done)
- a failed auto-response enters retry via mark_failed
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from whatsapp_langchain.shared.models import MessageQueue
from whatsapp_langchain.worker.media import MediaPreprocessResult
from whatsapp_langchain.worker.twilio_client import TwilioSendError

# --- Fixtures ---


@pytest.fixture
def message():
    """Default text message for testing."""
    return MessageQueue(
        id=1,
        message_id="SM123",
        phone_number="+5511999999999",
        agent_id="waitlist_negotiator",
        thread_id="+5511999999999:waitlist_negotiator",
        incoming_message="Hi!",
    )


@pytest.fixture
def media_message():
    """Message with disabled/failed media, for testing the auto-response."""
    return MessageQueue(
        id=2,
        message_id="MM456",
        phone_number="+5511999999999",
        agent_id="waitlist_negotiator",
        thread_id="+5511999999999:waitlist_negotiator",
        incoming_message="",
        media_url="https://api.twilio.com/media/test.jpg",
        media_type="image/jpeg",
    )


@pytest.fixture
def mock_twilio():
    """Mock TwilioClient with send_message and send_typing."""
    twilio = AsyncMock()
    twilio.send_typing = AsyncMock(return_value=True)
    twilio.send_message = AsyncMock(return_value="SM_RESPONSE_123")
    return twilio


# --- Helpers ---


def _patch_processor(preprocess_result):
    """Returns context managers that mock the processor's dependencies."""
    return (
        patch(
            "whatsapp_langchain.worker.processor.preprocess_incoming_message",
            new_callable=AsyncMock,
            return_value=preprocess_result,
        ),
        patch("whatsapp_langchain.worker.processor.load_graph"),
        patch(
            "whatsapp_langchain.worker.processor.mark_done",
            new_callable=AsyncMock,
        ),
        patch(
            "whatsapp_langchain.worker.processor.mark_failed",
            new_callable=AsyncMock,
        ),
        patch(
            "whatsapp_langchain.worker.processor.upsert_conversation",
            new_callable=AsyncMock,
        ),
    )


TEXT_PREPROCESS = MediaPreprocessResult(
    should_invoke_agent=True,
    normalized_text="Hi!",
    media_processing_status="none",
)

MEDIA_DISABLED_PREPROCESS = MediaPreprocessResult(
    should_invoke_agent=False,
    normalized_text=None,
    media_processing_status="disabled",
    auto_response="Image processing is currently disabled.",
)


# === Normal (text) flow tests ===


class TestSendMessageMarkDone:
    """Guarantees that mark_done only happens after a successful send_message."""

    async def test_mark_done_after_successful_send(self, message, mock_twilio):
        """Happy path: send_message ok -> mark_done called."""
        patches = _patch_processor(TEXT_PREPROCESS)
        with (
            patches[0],
            patches[1] as mock_load,
            patches[2] as mock_done,
            patches[3] as mock_failed,
            patches[4],
        ):
            mock_graph = AsyncMock()
            mock_graph.ainvoke.return_value = {
                "messages": [MagicMock(content="Agent response")]
            }
            mock_load.return_value = mock_graph

            from whatsapp_langchain.worker.processor import process_message

            await process_message(
                message,
                AsyncMock(),
                checkpointer=AsyncMock(),
                twilio=mock_twilio,
            )

            # send_message called with the agent's response
            mock_twilio.send_message.assert_awaited_once_with(
                "+5511999999999", "Agent response"
            )
            # mark_done called
            assert mock_done.await_count == 1
            # mark_failed NOT called
            mock_failed.assert_not_awaited()

    async def test_mark_done_not_called_when_send_fails(self, message, mock_twilio):
        """send_message fails -> mark_done is NOT called, mark_failed IS."""
        mock_twilio.send_message = AsyncMock(
            side_effect=TwilioSendError(500, "Internal Server Error")
        )

        patches = _patch_processor(TEXT_PREPROCESS)
        with (
            patches[0],
            patches[1] as mock_load,
            patches[2] as mock_done,
            patches[3] as mock_failed,
            patches[4],
        ):
            mock_graph = AsyncMock()
            mock_graph.ainvoke.return_value = {
                "messages": [MagicMock(content="Agent response")]
            }
            mock_load.return_value = mock_graph

            from whatsapp_langchain.worker.processor import process_message

            await process_message(
                message,
                AsyncMock(),
                checkpointer=AsyncMock(),
                twilio=mock_twilio,
            )

            # send_message was called (and failed)
            mock_twilio.send_message.assert_awaited_once()
            # mark_done NOT called
            mock_done.assert_not_awaited()
            # mark_failed called with the error
            mock_failed.assert_awaited_once()
            error_arg = mock_failed.call_args[0][2]
            assert "500" in error_arg

    async def test_mark_failed_on_generic_send_exception(self, message, mock_twilio):
        """A generic exception in send_message -> mark_failed."""
        mock_twilio.send_message = AsyncMock(
            side_effect=Exception("Connection timeout")
        )

        patches = _patch_processor(TEXT_PREPROCESS)
        with (
            patches[0],
            patches[1] as mock_load,
            patches[2] as mock_done,
            patches[3] as mock_failed,
            patches[4],
        ):
            mock_graph = AsyncMock()
            mock_graph.ainvoke.return_value = {
                "messages": [MagicMock(content="Response")]
            }
            mock_load.return_value = mock_graph

            from whatsapp_langchain.worker.processor import process_message

            await process_message(
                message,
                AsyncMock(),
                checkpointer=AsyncMock(),
                twilio=mock_twilio,
            )

            mock_done.assert_not_awaited()
            mock_failed.assert_awaited_once()
            assert "Connection timeout" in mock_failed.call_args[0][2]


# === Auto-response (media) flow tests ===


class TestAutoResponseTwilio:
    """Guarantees the media auto-response also sends via Twilio before mark_done."""

    async def test_auto_response_sends_via_twilio(self, media_message, mock_twilio):
        """Auto-response for disabled media sends via Twilio before mark_done."""
        patches = _patch_processor(MEDIA_DISABLED_PREPROCESS)
        with (
            patches[0],
            patches[1],
            patches[2] as mock_done,
            patches[3] as mock_failed,
            patches[4],
        ):
            from whatsapp_langchain.worker.processor import process_message

            await process_message(
                media_message,
                AsyncMock(),
                checkpointer=AsyncMock(),
                twilio=mock_twilio,
            )

            # Auto-response sent via Twilio
            mock_twilio.send_message.assert_awaited_once_with(
                "+5511999999999",
                "Image processing is currently disabled.",
            )
            # mark_done called after the send
            assert mock_done.await_count == 1
            mock_failed.assert_not_awaited()

    async def test_auto_response_mark_failed_when_send_fails(
        self, media_message, mock_twilio
    ):
        """Auto-response send fails -> mark_failed (retry)."""
        mock_twilio.send_message = AsyncMock(
            side_effect=TwilioSendError(503, "Service Unavailable")
        )

        patches = _patch_processor(MEDIA_DISABLED_PREPROCESS)
        with (
            patches[0],
            patches[1],
            patches[2] as mock_done,
            patches[3] as mock_failed,
            patches[4],
        ):
            from whatsapp_langchain.worker.processor import process_message

            await process_message(
                media_message,
                AsyncMock(),
                checkpointer=AsyncMock(),
                twilio=mock_twilio,
            )

            # send_message was called (and failed)
            mock_twilio.send_message.assert_awaited_once()
            # mark_done NOT called
            mock_done.assert_not_awaited()
            # mark_failed called
            mock_failed.assert_awaited_once()
            assert "503" in mock_failed.call_args[0][2]
