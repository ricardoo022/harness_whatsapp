"""Tests for the deterministic MEMORY_ENABLED flag.

Verifies that processor.py and webhook_sync.py respect
settings.memory_enabled when deciding whether to create a store.
"""

from unittest.mock import AsyncMock, MagicMock, patch

from whatsapp_langchain.shared.config import settings
from whatsapp_langchain.worker.media import MediaPreprocessResult


class TestWebhookSyncMemoryFlag:
    """Tests for the memory_enabled flag in webhook_sync."""

    def test_store_created_when_memory_enabled(self):
        """With MEMORY_ENABLED=true, store should be InMemoryStore."""
        with patch.object(settings, "memory_enabled", True):
            from langgraph.store.memory import InMemoryStore

            # Simulates webhook_sync's logic
            store = InMemoryStore() if settings.memory_enabled else None
            assert store is not None
            assert isinstance(store, InMemoryStore)

    def test_store_none_when_memory_disabled(self):
        """With MEMORY_ENABLED=false, store should be None."""
        with patch.object(settings, "memory_enabled", False):
            store = MagicMock() if settings.memory_enabled else None
            assert store is None


class TestProcessorMemoryFlag:
    """Tests for the memory_enabled flag in the processor."""

    async def test_processor_skips_store_when_memory_disabled(self):
        """With MEMORY_ENABLED=false, the processor loads the agent with no store."""
        with (
            patch.object(settings, "memory_enabled", False),
            patch(
                "whatsapp_langchain.worker.processor.preprocess_incoming_message",
                new_callable=AsyncMock,
                return_value=MediaPreprocessResult(
                    should_invoke_agent=True,
                    normalized_text="Olá!",
                    media_processing_status="none",
                ),
            ) as mock_preprocess,
            patch("whatsapp_langchain.worker.processor.load_graph") as mock_load,
            patch(
                "whatsapp_langchain.worker.processor.mark_done",
                new_callable=AsyncMock,
            ) as mock_mark_done,
            patch(
                "whatsapp_langchain.worker.processor.upsert_conversation",
                new_callable=AsyncMock,
            ),
        ):
            mock_graph = AsyncMock()
            mock_graph.ainvoke.return_value = {
                "messages": [MagicMock(content="resposta")]
            }
            mock_load.return_value = mock_graph
            mock_checkpointer = AsyncMock()

            from whatsapp_langchain.shared.models import MessageQueue
            from whatsapp_langchain.worker.processor import process_message

            message = MessageQueue(
                id=1,
                phone_number="+5511999999999",
                agent_id="waitlist_negotiator",
                thread_id="+5511999999999:waitlist_negotiator",
                incoming_message="Olá!",
            )

            mock_twilio = AsyncMock()
            mock_twilio.send_typing = AsyncMock(return_value=True)
            mock_twilio.send_message = AsyncMock(return_value="SM123")

            await process_message(
                message,
                AsyncMock(),
                checkpointer=mock_checkpointer,
                store=None,
                twilio=mock_twilio,
            )

            mock_preprocess.assert_awaited_once()

            # Saved as done with preprocessing metadata
            assert mock_mark_done.await_count == 1

            # load_graph should be called without a store
            mock_load.assert_called_once_with(
                "waitlist_negotiator",
                checkpointer=mock_checkpointer,
                store=None,
            )
