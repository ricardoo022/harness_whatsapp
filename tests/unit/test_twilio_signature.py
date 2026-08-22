"""Tests for cryptographic Twilio signature validation.

Uses the official SDK's RequestValidator to generate valid signatures
and verifies that the middleware rejects invalid signatures with 403.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from whatsapp_langchain.server.main import app

client = TestClient(app, raise_server_exceptions=False)

# Test token (any string works to generate/validate HMAC)
TEST_AUTH_TOKEN = "test_auth_token_for_signature_validation"
TEST_INTERNAL_SERVICE_TOKEN = "test-internal-token"
TEST_WEBHOOK_URL = "https://example.com"


@pytest.fixture(autouse=True)
def mock_db(monkeypatch):
    """Mocks the database so tests run without PostgreSQL."""
    from whatsapp_langchain.shared.config import settings

    mock_pool = AsyncMock()
    monkeypatch.setattr(settings, "internal_service_token", TEST_INTERNAL_SERVICE_TOKEN)
    with (
        patch(
            "whatsapp_langchain.server.routes.health.check_db_health",
            return_value=True,
        ),
        patch(
            "whatsapp_langchain.server.routes.webhook.get_pool",
            return_value=mock_pool,
        ),
        patch(
            "whatsapp_langchain.server.routes.admin.get_pool",
            return_value=mock_pool,
        ),
        patch("whatsapp_langchain.shared.db.get_pool", return_value=mock_pool),
        patch("whatsapp_langchain.shared.db.run_migrations"),
        patch("whatsapp_langchain.shared.db.close_pool"),
    ):
        yield mock_pool


def sign_request(
    url: str,
    params: dict[str, str],
    auth_token: str = TEST_AUTH_TOKEN,
) -> str:
    """Generates a valid Twilio signature for the given parameters.

    Uses the same RequestValidator as the production code.

    Args:
        url: Full webhook URL.
        params: Form-encoded POST parameters.
        auth_token: Twilio auth token.

    Returns:
        Base64-encoded HMAC-SHA1 signature.
    """
    validator = RequestValidator(auth_token)
    return validator.compute_signature(url, params)


class TestSignatureValidationDisabled:
    """When VALIDATE_TWILIO_SIGNATURE=false (default), full bypass."""

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_accepts_without_signature(self, mock_enqueue, monkeypatch):
        """Accepts requests without an X-Twilio-Signature header."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", False)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
            },
        )
        assert response.status_code == 200

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_accepts_with_invalid_signature(self, mock_enqueue, monkeypatch):
        """Accepts requests with an invalid signature when validation is disabled."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", False)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
            },
            headers={"X-Twilio-Signature": "invalid_signature"},
        )
        assert response.status_code == 200


class TestSignatureValidationEnabled:
    """When VALIDATE_TWILIO_SIGNATURE=true, real cryptographic validation."""

    def test_rejects_missing_signature(self, monkeypatch):
        """Rejects with 403 when the X-Twilio-Signature header is missing."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", TEST_AUTH_TOKEN)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
            },
        )
        assert response.status_code == 403
        assert "Missing" in response.json()["detail"]

    def test_rejects_invalid_signature(self, monkeypatch):
        """Rejects with 403 when the HMAC-SHA1 signature doesn't match."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", TEST_AUTH_TOKEN)
        monkeypatch.setattr(settings, "twilio_webhook_url", TEST_WEBHOOK_URL)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
            },
            headers={"X-Twilio-Signature": "invalid_signature"},
        )
        assert response.status_code == 403
        assert "Invalid" in response.json()["detail"]

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_accepts_valid_signature(self, mock_enqueue, monkeypatch):
        """Accepts a request with a valid HMAC-SHA1 signature."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", TEST_AUTH_TOKEN)
        monkeypatch.setattr(settings, "twilio_webhook_url", TEST_WEBHOOK_URL)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        params = {
            "MessageSid": "SM123",
            "From": "whatsapp:+5511999999999",
            "To": "whatsapp:+14155238886",
            "Body": "Hi",
            "NumMedia": "0",
        }
        url = f"{TEST_WEBHOOK_URL}/webhook/twilio?agent=waitlist_negotiator"
        signature = sign_request(url, params)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data=params,
            headers={"X-Twilio-Signature": signature},
        )
        assert response.status_code == 200

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_valid_signature_with_media(self, mock_enqueue, monkeypatch):
        """Accepts a valid signature on a message with media."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", TEST_AUTH_TOKEN)
        monkeypatch.setattr(settings, "twilio_webhook_url", TEST_WEBHOOK_URL)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        params = {
            "MessageSid": "SM456",
            "From": "whatsapp:+5511999999999",
            "To": "whatsapp:+14155238886",
            "Body": "",
            "NumMedia": "1",
            "MediaUrl0": "https://api.twilio.com/media/img.jpg",
            "MediaContentType0": "image/jpeg",
        }
        url = f"{TEST_WEBHOOK_URL}/webhook/twilio?agent=waitlist_negotiator"
        signature = sign_request(url, params)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data=params,
            headers={"X-Twilio-Signature": signature},
        )
        assert response.status_code == 200

    def test_wrong_token_rejects(self, monkeypatch):
        """A signature generated with a different token is rejected."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", "servers_correct_token")
        monkeypatch.setattr(settings, "twilio_webhook_url", TEST_WEBHOOK_URL)

        params = {
            "MessageSid": "SM123",
            "From": "whatsapp:+5511999999999",
            "To": "whatsapp:+14155238886",
            "Body": "Hi",
            "NumMedia": "0",
        }
        url = f"{TEST_WEBHOOK_URL}/webhook/twilio?agent=waitlist_negotiator"
        # Signs with a token different from the one configured on the server
        signature = sign_request(url, params, auth_token="attackers_wrong_token")

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data=params,
            headers={"X-Twilio-Signature": signature},
        )
        assert response.status_code == 403

    def test_tampered_body_rejects(self, monkeypatch):
        """Rejects when the body was altered after signing."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", TEST_AUTH_TOKEN)
        monkeypatch.setattr(settings, "twilio_webhook_url", TEST_WEBHOOK_URL)

        params = {
            "MessageSid": "SM123",
            "From": "whatsapp:+5511999999999",
            "To": "whatsapp:+14155238886",
            "Body": "Original message",
            "NumMedia": "0",
        }
        url = f"{TEST_WEBHOOK_URL}/webhook/twilio?agent=waitlist_negotiator"
        signature = sign_request(url, params)

        # Sends with a tampered body
        tampered_params = {**params, "Body": "Tampered message"}
        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data=tampered_params,
            headers={"X-Twilio-Signature": signature},
        )
        assert response.status_code == 403

    def test_missing_auth_token_returns_500(self, monkeypatch):
        """Returns 500 if validation is enabled but the token isn't configured."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "validate_twilio_signature", True)
        monkeypatch.setattr(settings, "twilio_auth_token", "")

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
            },
            headers={"X-Twilio-Signature": "anything"},
        )
        assert response.status_code == 500
        assert "auth token" in response.json()["detail"].lower()


class TestBuildValidationUrl:
    """Tests for the URL reconstruction used during validation."""

    def test_uses_webhook_url_when_configured(self, monkeypatch):
        """Uses TWILIO_WEBHOOK_URL as the base when configured."""
        from whatsapp_langchain.server.dependencies import build_validation_url

        monkeypatch.setattr(
            "whatsapp_langchain.server.dependencies.settings",
            type(
                "MockSettings",
                (),
                {"twilio_webhook_url": "https://tunnel.example.com"},
            )(),
        )

        # Simulates a Request with a path and query
        mock_request = type(
            "MockRequest",
            (),
            {
                "url": type(
                    "MockURL",
                    (),
                    {
                        "path": "/webhook/twilio",
                        "query": "agent=waitlist_negotiator",
                        "__str__": lambda self: "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator",
                    },
                )()
            },
        )()

        result = build_validation_url(mock_request)
        assert (
            result
            == "https://tunnel.example.com/webhook/twilio?agent=waitlist_negotiator"
        )

    def test_falls_back_to_request_url(self, monkeypatch):
        """Uses request.url when TWILIO_WEBHOOK_URL isn't configured."""
        from whatsapp_langchain.server.dependencies import build_validation_url

        monkeypatch.setattr(
            "whatsapp_langchain.server.dependencies.settings",
            type("MockSettings", (), {"twilio_webhook_url": ""})(),
        )

        mock_request = type(
            "MockRequest",
            (),
            {
                "url": type(
                    "MockURL",
                    (),
                    {
                        "path": "/webhook/twilio",
                        "query": "agent=waitlist_negotiator",
                        "__str__": lambda self: "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator",
                    },
                )()
            },
        )()

        result = build_validation_url(mock_request)
        assert (
            result == "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator"
        )

    def test_strips_trailing_slash_from_base(self, monkeypatch):
        """Removes a trailing slash from the base URL to avoid duplication."""
        from whatsapp_langchain.server.dependencies import build_validation_url

        monkeypatch.setattr(
            "whatsapp_langchain.server.dependencies.settings",
            type(
                "MockSettings",
                (),
                {"twilio_webhook_url": "https://tunnel.example.com/"},
            )(),
        )

        mock_request = type(
            "MockRequest",
            (),
            {
                "url": type(
                    "MockURL",
                    (),
                    {
                        "path": "/webhook/twilio",
                        "query": "",
                        "__str__": lambda self: "http://localhost:8000/webhook/twilio",
                    },
                )()
            },
        )()

        result = build_validation_url(mock_request)
        assert result == "https://tunnel.example.com/webhook/twilio"


class TestWaIdNormalization:
    """Inbound identity normalization with the WaId fallback."""

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_uses_from_when_present(self, mock_enqueue, monkeypatch):
        """Uses From (without the whatsapp: prefix) when present."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", False)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
                "WaId": "5511888888888",
            },
        )

        # From takes priority over WaId
        call_kwargs = mock_enqueue.call_args
        assert call_kwargs.kwargs["phone_number"] == "+5511999999999"

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_falls_back_to_waid_without_plus(self, mock_enqueue, monkeypatch):
        """Falls back to WaId when From is empty, normalizing with a +."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", False)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
                "WaId": "5511999999999",
            },
        )

        # WaId without a + must be normalized to +E.164
        call_kwargs = mock_enqueue.call_args
        assert call_kwargs.kwargs["phone_number"] == "+5511999999999"

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_falls_back_to_waid_with_plus(self, mock_enqueue, monkeypatch):
        """Falls back to WaId when it already has a +."""
        from whatsapp_langchain.shared.config import settings
        from whatsapp_langchain.shared.models import EnqueueResult

        monkeypatch.setattr(settings, "validate_twilio_signature", False)
        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
                "WaId": "+5511999999999",
            },
        )

        call_kwargs = mock_enqueue.call_args
        assert call_kwargs.kwargs["phone_number"] == "+5511999999999"

    def test_rejects_missing_sender_identity(self, monkeypatch):
        """Returns 400 when both From and WaId are empty."""
        from whatsapp_langchain.shared.config import settings

        monkeypatch.setattr(settings, "validate_twilio_signature", False)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "",
                "To": "whatsapp:+14155238886",
                "Body": "Hi",
                "NumMedia": "0",
                "WaId": "",
            },
        )

        assert response.status_code == 400
        assert "Missing sender identity" in response.json()["detail"]
