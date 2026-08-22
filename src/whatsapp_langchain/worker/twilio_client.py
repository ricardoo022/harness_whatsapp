"""Async client for sending WhatsApp messages via Twilio.

Uses httpx for non-blocking calls to the Twilio REST API (Messages API).
Outbound authentication uses an API Key (api_key_sid + api_key_secret),
separate from inbound authentication (auth_token, used only to validate
the webhook signature).

In local development, the client also supports `delivery_mode="mock"`,
which simulates outbound sending without consuming Twilio quota.

Usage:
    from whatsapp_langchain.worker.twilio_client import TwilioClient

    client = TwilioClient(
        account_sid="AC...",
        api_key_sid="SK...",
        api_key_secret="...",
        from_number="whatsapp:+14155238886",
    )
    sid = await client.send_message(to="+5511...", body="Hi!")
    await client.send_typing(to="+5511...")
"""

import re
import uuid

import httpx
import structlog

logger = structlog.get_logger()

# Twilio Messages API base URL
TWILIO_MESSAGES_URL = (
    "https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
)

# Typing indicator endpoint (Public Beta, Oct/2025)
# Marks the message as read and shows "typing..." for up to 25s
TWILIO_TYPING_URL = "https://messaging.twilio.com/v2/Indicators/Typing.json"
TWILIO_MESSAGE_SID_RE = re.compile(r"^[A-Z]{2}[0-9a-fA-F]{32}$")


class TwilioSendError(Exception):
    """Error sending a message via Twilio.

    Wraps the HTTP status and error body to help diagnose failures.
    """

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Twilio API error {status_code}: {detail}")


class TwilioClient:
    """Async client for sending WhatsApp messages via Twilio.

    Wraps authentication and HTTP calls to the Twilio Messages API.
    Uses an API Key (api_key_sid + api_key_secret) for outbound
    authentication, kept separate from auth_token, which is only used to
    validate the inbound webhook signature.

    Args:
        account_sid: Twilio Account SID (identifies the account).
        api_key_sid: Twilio API Key SID (e.g. SKxxxxxxxx).
        api_key_secret: Twilio API Key Secret.
        from_number: Sender number in whatsapp:+XXXXXXXXXXX format.

    Example:
        >>> client = TwilioClient("AC...", "SK...", "secret", "whatsapp:+14155238886")
        >>> sid = await client.send_message("+5511999999999", "Hi!")
    """

    def __init__(
        self,
        account_sid: str,
        api_key_sid: str,
        api_key_secret: str,
        from_number: str,
        *,
        delivery_mode: str = "real",
    ):
        if delivery_mode not in {"real", "mock"}:
            raise ValueError(
                f"delivery_mode must be 'real' or 'mock', got: {delivery_mode}"
            )

        if delivery_mode == "real":
            if not account_sid:
                raise ValueError("account_sid must not be empty")
            if not api_key_sid:
                raise ValueError("api_key_sid must not be empty")
            if not api_key_secret:
                raise ValueError("api_key_secret must not be empty")
            if not from_number:
                raise ValueError("from_number must not be empty")
            if not from_number.startswith("whatsapp:+"):
                raise ValueError(
                    f"from_number must start with 'whatsapp:+', got: {from_number}"
                )

        self.account_sid = account_sid
        self.api_key_sid = api_key_sid
        self.api_key_secret = api_key_secret
        self.from_number = from_number
        self.delivery_mode = delivery_mode
        self.messages_url = TWILIO_MESSAGES_URL.format(account_sid=account_sid)

    async def send_message(self, to: str, body: str) -> str:
        """Sends a WhatsApp message via the Twilio Messages API.

        POSTs to /Messages.json with Basic Auth using the API Key
        (api_key_sid:api_key_secret).

        Args:
            to: Destination number in E.164 (e.g. +5511999999999).
            body: Message text to send.

        Returns:
            SID of the message created on Twilio (e.g. SMxxxxxxxx).

        Raises:
            TwilioSendError: If the API returns an error (4xx/5xx).
        """
        if self.delivery_mode == "mock":
            message_sid = f"SM{uuid.uuid4().hex}"
            logger.info(
                "twilio_message_mocked",
                to=to,
                sid=message_sid,
                body_length=len(body),
            )
            return message_sid

        async with httpx.AsyncClient() as http:
            response = await http.post(
                self.messages_url,
                auth=(self.api_key_sid, self.api_key_secret),
                data={
                    "From": self.from_number,
                    "To": f"whatsapp:{to}",
                    "Body": body,
                },
                timeout=15.0,
            )

        if not response.is_success:
            detail = response.text[:500]
            logger.error(
                "twilio_send_failed",
                to=to,
                status_code=response.status_code,
                detail=detail,
            )
            raise TwilioSendError(response.status_code, detail)

        data = response.json()
        message_sid = data["sid"]

        logger.info(
            "twilio_message_sent",
            to=to,
            sid=message_sid,
            status=data.get("status"),
        )
        return message_sid

    async def send_typing(self, to: str, message_sid: str | None = None) -> bool:
        """Sends a typing indicator via Twilio (Public Beta, Oct/2025).

        Uses the /v2/Indicators/Typing.json endpoint with two parameters:
        - messageId: SID of the inbound message (SM... or MM...)
        - channel: "whatsapp"

        Effects: marks the message as read (blue checkmarks) and shows
        "typing..." for up to 25 seconds on the user's WhatsApp.

        Args:
            to: Destination number in E.164 (used only for logging).
            message_sid: SID of the inbound message being responded to.

        Returns:
            True if the indicator was sent, False otherwise.
        """
        if self.delivery_mode == "mock":
            logger.debug("twilio_typing_skipped", to=to, reason="mock_mode")
            return False

        if not message_sid:
            logger.debug("twilio_typing_skipped", to=to, reason="no message_sid")
            return False
        if not TWILIO_MESSAGE_SID_RE.match(message_sid):
            logger.debug(
                "twilio_typing_skipped",
                to=to,
                message_sid=message_sid,
                reason="invalid_message_sid_format",
            )
            return False

        try:
            async with httpx.AsyncClient() as http:
                response = await http.post(
                    TWILIO_TYPING_URL,
                    auth=(self.api_key_sid, self.api_key_secret),
                    data={
                        "messageId": message_sid,
                        "channel": "whatsapp",
                    },
                    timeout=5.0,
                )

            if response.is_success:
                logger.info("twilio_typing_sent", to=to, message_sid=message_sid)
                return True

            logger.warning(
                "twilio_typing_failed",
                to=to,
                message_sid=message_sid,
                status_code=response.status_code,
                detail=response.text[:200],
            )
            return False
        except Exception as exc:
            logger.warning("twilio_typing_error", to=to, error=str(exc))
            return False
