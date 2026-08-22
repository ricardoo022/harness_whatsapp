"""Message processor — orchestrates the agent, typing, and Twilio sending.

Responsible for:
1. Preprocessing input (media -> text)
2. Sending the typing indicator (best-effort)
3. Loading the agent via the loader (with the PostgreSQL checkpointer)
4. Running the agent
5. Sending the response to the user via Twilio
6. Saving to the database (mark_done only after a confirmed send)

Architectural decisions:
- Twilio is required — there is no path without a confirmed send.
- Typing is attempted on 100% of normal runs (best-effort).
- A typing failure does NOT interrupt processing.
- mark_done only happens after a successful Twilio send.
- A send failure enters the retry flow (mark_failed).

Usage:
    from whatsapp_langchain.worker.processor import process_message

    await process_message(
        message, pool,
        checkpointer=checkpointer,
        store=store,
        twilio=twilio,
    )
"""

import structlog
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore
from psycopg_pool import AsyncConnectionPool

from whatsapp_langchain.agents.loader import load_graph
from whatsapp_langchain.shared.models import MessageQueue
from whatsapp_langchain.shared.queue import (
    mark_done,
    mark_failed,
    upsert_conversation,
)
from whatsapp_langchain.worker.media import (
    AUTO_RESPONSE_MEDIA_FAILURE,
    preprocess_incoming_message,
)
from whatsapp_langchain.worker.twilio_client import TwilioClient

logger = structlog.get_logger()


async def process_message(
    message: MessageQueue,
    pool: AsyncConnectionPool,
    *,
    checkpointer: BaseCheckpointSaver,
    store: BaseStore | None = None,
    twilio: TwilioClient,
) -> None:
    """Processes a queue message with the appropriate agent.

    Downloads media if present, sends typing, loads the agent's graph
    with the PostgreSQL checkpointer, runs it, sends the response via
    Twilio, and saves to the database.

    Twilio is required — no mark_done happens without a confirmed send.

    Args:
        message: Message to process (already reserved via claim).
        pool: psycopg connection pool.
        checkpointer: LangGraph checkpointer already initialized at boot.
        store: Shared LangGraph store (None if memory is disabled).
        twilio: Twilio client for sending (required).
    """
    logger.info(
        "processing_message",
        message_id=message.id,
        phone=message.phone_number,
        agent_id=message.agent_id,
        attempt=message.attempts,
    )

    try:
        # 1. Preprocess input (media -> text) before the agent
        pre = await preprocess_incoming_message(
            body=message.incoming_message,
            media_url=message.media_url,
            media_type=message.media_type,
        )

        # If media is disabled or failed, don't call the agent
        if not pre.should_invoke_agent:
            auto_response = pre.auto_response or AUTO_RESPONSE_MEDIA_FAILURE

            # Send the auto-response via Twilio before marking as done
            await twilio.send_message(message.phone_number, auto_response)

            await mark_done(
                pool,
                message.id,
                auto_response,
                normalized_input=None,
                media_processing_status=pre.media_processing_status,
                media_processing_error=pre.media_processing_error,
            )
            await upsert_conversation(
                pool,
                phone_number=message.phone_number,
                agent_id=message.agent_id,
                last_message=auto_response,
            )
            logger.info(
                "message_auto_responded",
                message_id=message.id,
                phone=message.phone_number,
                agent_id=message.agent_id,
                media_status=pre.media_processing_status,
            )
            return

        # 2. Typing indicator (best-effort, a failure doesn't stop processing)
        try:
            await twilio.send_typing(message.phone_number, message.message_id)
        except Exception as typing_err:
            logger.warning(
                "typing_failed",
                message_id=message.id,
                phone=message.phone_number,
                error=str(typing_err),
            )

        # 3. Load agent with checkpointer + store (if memory is enabled)
        normalized_text = pre.normalized_text or message.incoming_message
        human_message = HumanMessage(content=normalized_text)

        invoke_config = {
            "configurable": {
                "thread_id": message.thread_id,
                "user_id": message.phone_number,
            }
        }

        graph = load_graph(
            message.agent_id,
            checkpointer=checkpointer,
            store=store,
        )
        result = await graph.ainvoke(
            {"messages": [human_message]},
            config=invoke_config,
        )

        # 4. Extract the response
        response_text = result["messages"][-1].content

        # 5. Send the response via Twilio (required before mark_done)
        await twilio.send_message(message.phone_number, response_text)

        # 6. mark_done only after a confirmed send
        await mark_done(
            pool,
            message.id,
            response_text,
            normalized_input=pre.normalized_text,
            media_processing_status=pre.media_processing_status,
            media_processing_error=pre.media_processing_error,
        )
        await upsert_conversation(
            pool,
            phone_number=message.phone_number,
            agent_id=message.agent_id,
            last_message=response_text,
        )

        logger.info(
            "message_processed",
            message_id=message.id,
            phone=message.phone_number,
            agent_id=message.agent_id,
            response_length=len(response_text),
        )

    except Exception as e:
        logger.error(
            "message_processing_error",
            message_id=message.id,
            phone=message.phone_number,
            agent_id=message.agent_id,
            error=str(e),
        )
        await mark_failed(pool, message.id, str(e))
