"""Webhook integration tests — FastAPI TestClient.

Tests the webhook flow without a real database.
Uses mocking to simulate the pool and queue operations.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from whatsapp_langchain import __version__
from whatsapp_langchain.server.main import app

client = TestClient(app, raise_server_exceptions=False)
TEST_INTERNAL_SERVICE_TOKEN = "test-internal-token"


@pytest.fixture(autouse=True)
def mock_db(monkeypatch):
    """Mocks the database for tests without PostgreSQL."""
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


class TestHealthCheck:
    """Tests for the /health endpoint."""

    def test_health_ok(self):
        """Returns 200 when the database is reachable."""
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "database": "connected",
            "version": __version__,
        }


class TestWebhookSync:
    """Tests for the synchronous webhook."""

    def test_sync_requires_agent(self):
        """Should require the 'agent' query param."""
        response = client.post(
            "/webhook/sync",
            json={"phone": "+5511999999999", "message": "Olá"},
        )
        # No agent= -> 422 (required query param)
        assert response.status_code == 422

    def test_sync_nonexistent_agent(self):
        """Should return an error for a nonexistent agent."""
        response = client.post(
            "/webhook/sync?agent=nao_existe",
            json={"phone": "+5511999999999", "message": "Olá"},
        )
        assert response.status_code == 400


class TestWebhookTwilio:
    """Tests for the Twilio webhook."""

    def test_twilio_requires_agent(self):
        """Should require the 'agent' query param."""
        response = client.post(
            "/webhook/twilio",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Olá",
                "NumMedia": "0",
            },
        )
        # No agent= -> 422
        assert response.status_code == 422

    def test_twilio_nonexistent_agent(self):
        """Should return an error for a nonexistent agent."""
        response = client.post(
            "/webhook/twilio?agent=nao_existe",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Olá",
                "NumMedia": "0",
            },
        )
        assert response.status_code == 400

    @patch("whatsapp_langchain.server.routes.webhook.enqueue_or_buffer")
    def test_twilio_enqueues_message(self, mock_enqueue):
        """Should enqueue the message and return empty TwiML."""
        from whatsapp_langchain.shared.models import EnqueueResult

        mock_enqueue.return_value = EnqueueResult(message_id=1, is_buffered=False)

        response = client.post(
            "/webhook/twilio?agent=waitlist_negotiator",
            data={
                "MessageSid": "SM123",
                "From": "whatsapp:+5511999999999",
                "To": "whatsapp:+14155238886",
                "Body": "Olá",
                "NumMedia": "0",
            },
        )
        assert response.status_code == 200
        assert "Response" in response.text

    def test_twilio_openapi_exposes_form_fields(self):
        """Swagger should show the form-encoded body for manual testing."""
        openapi = client.get("/openapi.json").json()
        post = openapi["paths"]["/webhook/twilio"]["post"]
        assert "requestBody" in post

        form_content = post["requestBody"]["content"][
            "application/x-www-form-urlencoded"
        ]
        schema = form_content["schema"]
        if "$ref" in schema:
            ref_name = schema["$ref"].split("/")[-1]
            schema = openapi["components"]["schemas"][ref_name]

        properties = schema["properties"]
        assert "MessageSid" in properties
        assert "From" in properties
        assert "To" in properties
        assert "Body" in properties
        assert "NumMedia" in properties


class TestAdminRoutes:
    """Tests for the administrative routes."""

    auth_headers = {"Authorization": f"Bearer {TEST_INTERNAL_SERVICE_TOKEN}"}

    def test_list_agents(self):
        """Should list available agents."""
        response = client.get("/api/agents", headers=self.auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert "agents" in data
        assert "waitlist_negotiator" in data["agents"]

    def test_list_agents_requires_token(self):
        """Should reject a request without a service token."""
        response = client.get("/api/agents")
        assert response.status_code == 401
