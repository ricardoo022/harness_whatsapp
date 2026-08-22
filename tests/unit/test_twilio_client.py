"""Tests for the async TwilioClient.

Uses an httpx mock transport to simulate Twilio API responses without
making real HTTP calls.
"""

import httpx
import pytest

from whatsapp_langchain.worker.twilio_client import (
    TwilioClient,
    TwilioSendError,
)

TEST_SID = "ACtest123"
TEST_API_KEY_SID = "SKtest456"
TEST_API_KEY_SECRET = "test_api_key_secret"
TEST_FROM = "whatsapp:+14155238886"
VALID_MESSAGE_SID = "SM1234567890abcdef1234567890abcdef"


@pytest.fixture
def client():
    """TwilioClient with test credentials."""
    return TwilioClient(
        account_sid=TEST_SID,
        api_key_sid=TEST_API_KEY_SID,
        api_key_secret=TEST_API_KEY_SECRET,
        from_number=TEST_FROM,
    )


def mock_transport(status_code: int, body: dict) -> httpx.MockTransport:
    """Creates a mock transport that returns the configured response.

    Args:
        status_code: Response HTTP status code.
        body: Response JSON body.

    Returns:
        Configured MockTransport.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=status_code,
            json=body,
        )

    return httpx.MockTransport(handler)


class TestTwilioClientInit:
    """Client initialization tests."""

    def test_constructs_messages_url(self, client):
        """Messages API URL includes the account_sid."""
        assert TEST_SID in client.messages_url
        assert client.messages_url.endswith("/Messages.json")

    def test_stores_credentials(self, client):
        """Stores credentials for use in calls."""
        assert client.account_sid == TEST_SID
        assert client.api_key_sid == TEST_API_KEY_SID
        assert client.api_key_secret == TEST_API_KEY_SECRET
        assert client.from_number == TEST_FROM

    def test_rejects_empty_account_sid(self):
        """Fail-fast if account_sid is empty."""
        with pytest.raises(ValueError, match="account_sid"):
            TwilioClient("", TEST_API_KEY_SID, TEST_API_KEY_SECRET, TEST_FROM)

    def test_rejects_empty_api_key_sid(self):
        """Fail-fast if api_key_sid is empty."""
        with pytest.raises(ValueError, match="api_key_sid"):
            TwilioClient(TEST_SID, "", TEST_API_KEY_SECRET, TEST_FROM)

    def test_rejects_empty_api_key_secret(self):
        """Fail-fast if api_key_secret is empty."""
        with pytest.raises(ValueError, match="api_key_secret"):
            TwilioClient(TEST_SID, TEST_API_KEY_SID, "", TEST_FROM)

    def test_rejects_empty_from_number(self):
        """Fail-fast if from_number is empty."""
        with pytest.raises(ValueError, match="from_number"):
            TwilioClient(TEST_SID, TEST_API_KEY_SID, TEST_API_KEY_SECRET, "")

    def test_rejects_invalid_from_number_format(self):
        """Fail-fast if from_number doesn't start with whatsapp:+."""
        with pytest.raises(ValueError, match="whatsapp:\\+"):
            TwilioClient(
                TEST_SID, TEST_API_KEY_SID, TEST_API_KEY_SECRET, "+14155238886"
            )

    def test_rejects_from_number_without_plus(self):
        """Fail-fast if from_number has whatsapp: but no +."""
        with pytest.raises(ValueError, match="whatsapp:\\+"):
            TwilioClient(
                TEST_SID, TEST_API_KEY_SID, TEST_API_KEY_SECRET, "whatsapp:14155238886"
            )

    def test_allows_mock_mode_without_real_credentials(self):
        """Mock mode doesn't require valid Twilio credentials."""
        client = TwilioClient("", "", "", "", delivery_mode="mock")
        assert client.delivery_mode == "mock"


class TestSendMessage:
    """Tests for sending a message via the Twilio Messages API."""

    async def test_sends_message_successfully(self, client, monkeypatch):
        """Sends a message and returns the SID."""
        expected_sid = "SM1234567890abcdef"

        transport = mock_transport(
            201,
            {"sid": expected_sid, "status": "queued"},
        )

        # Replaces httpx.AsyncClient to use the mock transport
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        sid = await client.send_message("+5511999999999", "Hi!")
        assert sid == expected_sid

    async def test_sends_correct_payload(self, client, monkeypatch):
        """Verifies that the sent payload is correct."""
        captured_request = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured_request["url"] = str(request.url)
            captured_request["content"] = request.content.decode()
            captured_request["auth"] = request.headers.get("authorization")
            return httpx.Response(
                201,
                json={"sid": "SM123", "status": "queued"},
            )

        transport = httpx.MockTransport(handler)
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        await client.send_message("+5511999999999", "Hi!")

        # Checks the URL
        assert client.messages_url in captured_request["url"]

        # Checks the form-encoded payload
        content = captured_request["content"]
        assert "From=whatsapp" in content
        assert "To=whatsapp" in content
        assert "Body=" in content

        # Checks Basic auth with the API Key (not auth_token)
        assert captured_request["auth"] is not None
        assert "Basic" in captured_request["auth"]

    async def test_raises_on_4xx_error(self, client, monkeypatch):
        """Raises TwilioSendError on a 4xx error."""
        transport = mock_transport(
            400,
            {"code": 21211, "message": "Invalid 'To' Phone Number"},
        )
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        with pytest.raises(TwilioSendError) as exc_info:
            await client.send_message("+invalid", "Hi!")

        assert exc_info.value.status_code == 400
        assert "21211" in exc_info.value.detail

    async def test_raises_on_5xx_error(self, client, monkeypatch):
        """Raises TwilioSendError on a 5xx error."""
        transport = mock_transport(
            500,
            {"message": "Internal Server Error"},
        )
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        with pytest.raises(TwilioSendError) as exc_info:
            await client.send_message("+5511999999999", "Hi!")

        assert exc_info.value.status_code == 500

    async def test_raises_on_401_auth_error(self, client, monkeypatch):
        """Raises TwilioSendError with invalid credentials."""
        transport = mock_transport(
            401,
            {"code": 20003, "message": "Authenticate"},
        )
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        with pytest.raises(TwilioSendError) as exc_info:
            await client.send_message("+5511999999999", "Hi!")

        assert exc_info.value.status_code == 401


class TestSendTyping:
    """Tests for the typing indicator (Public Beta, best-effort)."""

    async def test_skips_without_message_sid(self, client):
        """Typing without message_sid returns False (nothing to send)."""
        result = await client.send_typing("+5511999999999")
        assert result is False

    async def test_skips_with_none_message_sid(self, client):
        """Typing with message_sid=None returns False."""
        result = await client.send_typing("+5511999999999", None)
        assert result is False

    async def test_sends_typing_successfully(self, client, monkeypatch):
        """Typing with a message_sid POSTs and returns True."""
        transport = mock_transport(200, {"success": True})
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        result = await client.send_typing("+5511999999999", VALID_MESSAGE_SID)
        assert result is True

    async def test_returns_false_on_error(self, client, monkeypatch):
        """Typing returns False on an HTTP error (best-effort, no exception)."""
        transport = mock_transport(400, {"error": "bad request"})
        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        result = await client.send_typing("+5511999999999", VALID_MESSAGE_SID)
        assert result is False

    async def test_does_not_raise_on_exception(self, client, monkeypatch):
        """Typing never raises an exception (best-effort)."""

        def raise_init(self_client, **kwargs):
            raise Exception("network error")

        monkeypatch.setattr(httpx.AsyncClient, "__init__", raise_init)

        result = await client.send_typing("+5511999999999", VALID_MESSAGE_SID)
        assert result is False

    async def test_skips_typing_with_invalid_message_sid_format(self, client):
        """Typing with a fake/local SID doesn't call Twilio."""
        result = await client.send_typing("+5511999999999", "SM123abc")
        assert result is False


class TestMockMode:
    """Tests for the client's local mock mode."""

    async def test_mock_send_message_returns_fake_sid(self):
        """Mock mode simulates sending without external quota."""
        client = TwilioClient("", "", "", "", delivery_mode="mock")
        sid = await client.send_message("+5511999999999", "Hi!")
        assert sid.startswith("SM")
        assert len(sid) == 34
