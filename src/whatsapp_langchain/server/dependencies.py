"""FastAPI dependencies for validation and rate limiting.

Dependencies are injected automatically into routes via Depends().
Centralizing them here keeps routes clean and focused on business logic.

Usage:
    from whatsapp_langchain.server.dependencies import check_rate_limit

    @router.post("/webhook/twilio")
    async def webhook(rate_limit: None = Depends(check_rate_limit)):
        ...
"""

import time
from collections import defaultdict

import structlog
from fastapi import HTTPException, Request

from whatsapp_langchain.shared.config import settings

logger = structlog.get_logger()

# Sliding window of requests per phone number: {phone: [timestamps]}
request_history: dict[str, list[float]] = defaultdict(list)


async def validate_twilio_signature(request: Request) -> None:
    """Validates the webhook's X-Twilio-Signature header.

    Only validates when VALIDATE_TWILIO_SIGNATURE=true. In development,
    this validation is disabled by default.

    Note: full validation requires the Twilio SDK (Phase 4).
    For now, it only checks whether the header exists when enabled.

    Raises:
        HTTPException 403: If the signature is invalid.
    """
    if not settings.validate_twilio_signature:
        return

    signature = request.headers.get("X-Twilio-Signature")
    if not signature:
        logger.warning("twilio_signature_missing")
        raise HTTPException(status_code=403, detail="Missing Twilio signature")

    # Full validation will be implemented in Phase 4 with the twilio SDK
    # For now, only checks whether the header is present
    logger.debug("twilio_signature_present")


async def check_rate_limit(phone_number: str) -> None:
    """Checks the rate limit for a phone number.

    Uses a 1-hour sliding window. Removes old timestamps and compares
    the request count against the configured limit.

    Args:
        phone_number: Sender's phone number.

    Raises:
        HTTPException 429: If the limit has been reached.
    """
    now = time.time()
    one_hour_ago = now - 3600

    # Remove old timestamps
    timestamps = request_history[phone_number]
    request_history[phone_number] = [t for t in timestamps if t > one_hour_ago]

    if len(request_history[phone_number]) >= settings.rate_limit_per_hour:
        logger.warning(
            "rate_limit_exceeded",
            phone=phone_number,
            count=len(request_history[phone_number]),
            limit=settings.rate_limit_per_hour,
        )
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Try again later.",
        )

    # Record new request
    request_history[phone_number].append(now)
