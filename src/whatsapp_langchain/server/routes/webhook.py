"""Twilio webhook — asynchronous processing via queue.

Receives messages from Twilio, validates, applies rate limiting, and puts
them on the queue for the Worker to process. Returns 200 immediately
(empty TwiML).

Flow: Twilio -> POST /webhook/twilio -> Queue (PostgreSQL) -> Worker

Usage:
    curl -X POST ".../webhook/twilio?agent=waitlist_negotiator" \
         -d "MessageSid=SM123&From=whatsapp:+5511..."
"""

import structlog
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Response

from whatsapp_langchain.agents.loader import AgentNotFoundError, list_agents
from whatsapp_langchain.server.dependencies import (
    check_rate_limit,
    validate_twilio_signature,
)
from whatsapp_langchain.shared.config import settings
from whatsapp_langchain.shared.db import get_pool
from whatsapp_langchain.shared.queue import enqueue_or_buffer

logger = structlog.get_logger()

router = APIRouter(tags=["webhook"])

# Empty TwiML — tells Twilio we received the message
EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'


@router.post("/webhook/twilio")
async def webhook_twilio(
    agent: str = Query(
        description="ID of the agent to process the message",
    ),
    message_sid: str = Form(
        default="",
        alias="MessageSid",
        description="Message ID in Twilio (MessageSid).",
    ),
    from_number: str = Form(
        default="",
        alias="From",
        description="Sender number in whatsapp:+55... format",
    ),
    to_number_form: str = Form(
        default="",
        alias="To",
        description="Destination number in whatsapp:+... format",
    ),
    body: str = Form(
        default="",
        alias="Body",
        description="Message text (can be empty for media messages).",
    ),
    num_media_raw: str = Form(
        default="0",
        alias="NumMedia",
        description="Number of attached media files.",
    ),
    media_url_form: str | None = Form(
        default=None,
        alias="MediaUrl0",
        description="URL of the first media file (when NumMedia > 0).",
    ),
    media_type_form: str | None = Form(
        default=None,
        alias="MediaContentType0",
        description="MIME type of the first media file.",
    ),
    wa_id: str = Form(
        default="",
        alias="WaId",
        description="Sender's WhatsApp ID (fallback for From).",
    ),
    _signature: None = Depends(validate_twilio_signature),
) -> Response:
    """Receives a Twilio webhook and enqueues it for processing.

    The Worker consumes the message from the queue, runs the agent, and
    sends the response via Twilio. Signature validated via HMAC-SHA1
    (official SDK) when VALIDATE_TWILIO_SIGNATURE=true.

    Args:
        agent: Agent ID (query param).

    Returns:
        Empty TwiML with status 200.
    """
    # Check whether the agent exists
    available_agents = list_agents()
    if agent not in available_agents:
        raise AgentNotFoundError(agent)

    # Sanitize Twilio fields received via x-www-form-urlencoded.
    # From arrives as "whatsapp:+55...", WaId arrives as "5511..." without + (fallback).
    phone_number = (from_number or "").replace("whatsapp:", "")
    if not phone_number and wa_id:
        # WaId may arrive without a leading + — normalize to E.164
        phone_number = wa_id if wa_id.startswith("+") else f"+{wa_id}"
    body = body or ""
    to_number = (to_number_form or "").replace("whatsapp:", "")
    message_sid = message_sid or ""

    # Reject webhooks with no sender identity (both From and WaId empty)
    if not phone_number:
        logger.warning(
            "webhook_missing_sender",
            message_sid=message_sid,
            from_raw=from_number,
            wa_id_raw=wa_id,
        )
        raise HTTPException(
            status_code=400,
            detail="Missing sender identity (From/WaId)",
        )

    # Media (image, audio)
    try:
        num_media = int(num_media_raw or "0")
    except ValueError:
        num_media = 0
    media_url = media_url_form.strip() if (num_media > 0 and media_url_form) else None
    media_type = (
        media_type_form.strip() if (num_media > 0 and media_type_form) else None
    )

    # Rate limit
    await check_rate_limit(phone_number)

    # Enqueue the message
    pool = await get_pool()
    result = await enqueue_or_buffer(
        pool=pool,
        phone_number=phone_number,
        agent_id=agent,
        body=body,
        media_url=media_url,
        media_type=media_type,
        to_number=to_number,
        message_id=message_sid,
        buffer_seconds=settings.message_buffer_seconds,
    )

    logger.info(
        "webhook_twilio_received",
        phone=phone_number,
        agent_id=agent,
        message_id=result.message_id,
        buffered=result.is_buffered,
    )

    return Response(content=EMPTY_TWIML, media_type="application/xml")
