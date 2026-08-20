"""Pydantic models for data crossing boundaries (API, DB, Worker).

Defines the data structures shared between the project's modules.
All models use Pydantic v2 for validation and serialization.

Usage:
    from whatsapp_langchain.shared.models import MessageQueue, MessageStatus

    msg = MessageQueue(
        phone_number="+5511999999999", agent_id="waitlist_negotiator", ...
    )
"""

from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, Field


class MessageStatus(str, Enum):
    """Possible statuses for a message in the queue.

    Flow: queued → processing → done | failed
    """

    QUEUED = "queued"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class MessageQueue(BaseModel):
    """Maps to the message_queue table.

    Represents a message in the processing queue.
    The Worker consumes messages with status 'queued' and processes them.
    """

    id: int
    message_id: str | None = None
    phone_number: str = Field(description="E.164 format, e.g. +5511999999999")
    to_number: str | None = None
    agent_id: str = Field(description="Agent identifier from langgraph.json")
    thread_id: str = Field(description="Thread ID for the checkpointer: phone:agent_id")
    incoming_message: str
    media_url: str | None = None
    media_type: str | None = None
    normalized_input: str | None = None
    media_processing_status: str | None = None
    media_processing_error: str | None = None
    status: MessageStatus = MessageStatus.QUEUED
    process_after: datetime | None = None
    attempts: int = 0
    max_attempts: int = 3
    lease_until: datetime | None = None
    response: str | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    processed_at: datetime | None = None


class Conversation(BaseModel):
    """Maps to the conversations table.

    Aggregates data for a conversation between a phone number and an agent.
    Updated on every processed message.
    """

    id: int
    phone_number: str
    agent_id: str
    thread_id: str
    last_message: str
    last_message_at: datetime
    message_count: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TwilioWebhookPayload(BaseModel):
    """Payload received on the Twilio webhook.

    Twilio sends data as form-encoded (application/x-www-form-urlencoded).
    Optional fields may be absent depending on the message type.
    """

    MessageSid: str = Field(description="Unique message ID in Twilio")
    From: str = Field(description="Sender, e.g. whatsapp:+5511999999999")
    To: str = Field(description="Recipient, e.g. whatsapp:+14155238886")
    Body: str = Field(default="", description="Message text")
    NumMedia: str = Field(default="0", description="Number of attached media files")
    MediaUrl0: str | None = Field(
        default=None, description="URL of the first media file"
    )
    MediaContentType0: str | None = Field(
        default=None, description="MIME type of the first media file"
    )


class EnqueueResult(BaseModel):
    """Result of an enqueue operation.

    Indicates whether the message was inserted into the queue or buffered
    (debounce).
    """

    message_id: int
    is_buffered: bool = Field(
        default=False,
        description="True if concatenated onto an existing message (debounce)",
    )
