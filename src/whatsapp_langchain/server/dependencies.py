"""FastAPI dependencies for validation and rate limiting.

Dependencies are injected automatically into routes via Depends().
Centralizing them here keeps routes clean and focused on business logic.

Usage:
    from whatsapp_langchain.server.dependencies import check_rate_limit

    @router.post("/webhook/twilio")
    async def webhook(rate_limit: None = Depends(check_rate_limit)):
        ...
"""

import hmac
import time
from collections import defaultdict

import structlog
from fastapi import HTTPException, Request
from twilio.request_validator import RequestValidator  # type: ignore[import-untyped]

from whatsapp_langchain.shared.config import settings

logger = structlog.get_logger()

# Sliding window of requests per phone number: {phone: [timestamps]}
request_history: dict[str, list[float]] = defaultdict(list)


def build_validation_url(request: Request) -> str:
    """Reconstructs the public URL Twilio used to call the webhook.

    Behind a proxy/tunnel (cloudflared), request.url shows localhost.
    TWILIO_WEBHOOK_URL fixes this by supplying the public base URL.
    Falls back to the request's own URL when unset.

    Args:
        request: FastAPI HTTP request.

    Returns:
        Full URL used for signature validation.
    """
    if settings.twilio_webhook_url:
        base = settings.twilio_webhook_url.rstrip("/")
        url = f"{base}{request.url.path}"
        if request.url.query:
            url = f"{url}?{request.url.query}"
        return url
    return str(request.url)


async def validate_twilio_signature(request: Request) -> None:
    """Validates the X-Twilio-Signature header via HMAC-SHA1 (official SDK).

    Uses Twilio's RequestValidator for cryptographic validation. When
    enabled (VALIDATE_TWILIO_SIGNATURE=true), any request without a valid
    signature is rejected with 403.

    The URL used for validation is reconstructed via TWILIO_WEBHOOK_URL
    (needed behind a proxy/tunnel like cloudflared) or taken from the
    request directly.

    Raises:
        HTTPException 403: If the signature is invalid or missing.
        HTTPException 500: If TWILIO_AUTH_TOKEN is not configured.
    """
    if not settings.validate_twilio_signature:
        return

    signature = request.headers.get("X-Twilio-Signature")
    if not signature:
        logger.warning("twilio_signature_missing")
        raise HTTPException(status_code=403, detail="Missing Twilio signature")

    if not settings.twilio_auth_token:
        logger.error("twilio_auth_token_not_configured")
        raise HTTPException(
            status_code=500,
            detail="Twilio auth token not configured",
        )

    url = build_validation_url(request)

    # POST params for validation (Twilio signs the URL + sorted params)
    form_data = await request.form()
    params = {key: str(value) for key, value in form_data.items()}

    validator = RequestValidator(settings.twilio_auth_token)
    if not validator.validate(url, params, signature):
        logger.warning(
            "twilio_signature_invalid",
            url=url,
            params_keys=sorted(params.keys()),
        )
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    logger.debug("twilio_signature_valid")


async def verify_service_token(request: Request) -> None:
    """Verifies the internal service token in the Authorization header.

    Admin routes (/api/*) are protected by a token shared between the
    frontend (Next.js) and the API. This is not user authentication —
    it only ensures that authorized services can reach admin endpoints.

    Expected header: Authorization: Bearer <token>

    Raises:
        HTTPException 401: If the token is missing or invalid.
    """
    auth_header = request.headers.get("Authorization")

    if not auth_header or not auth_header.startswith("Bearer "):
        logger.warning("service_token_missing", path=str(request.url.path))
        raise HTTPException(
            status_code=401,
            detail="Missing or malformed Authorization header",
        )

    token = auth_header.removeprefix("Bearer ").strip()

    # Timing-safe comparison to avoid timing attacks on token verification.
    if not hmac.compare_digest(token, settings.internal_service_token):
        logger.warning("service_token_invalid", path=str(request.url.path))
        raise HTTPException(
            status_code=401,
            detail="Invalid service token",
        )

    logger.debug("service_token_valid", path=str(request.url.path))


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
