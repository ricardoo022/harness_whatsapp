"""Tests for per-environment configuration validation."""

import pytest

from whatsapp_langchain.shared.config import (
    MIN_PRODUCTION_SECRET_LENGTH,
    Settings,
)


class TestRuntimeSettingsValidation:
    """Guarantees for minimum configuration and per-environment hardening."""

    def test_rejects_missing_internal_service_token(self):
        """The API must fail early when the internal token isn't set."""
        settings = Settings(environment="development", internal_service_token="")

        with pytest.raises(ValueError, match="INTERNAL_SERVICE_TOKEN"):
            settings.validate_runtime_settings()

    def test_rejects_short_internal_service_token_in_production(self):
        """Production requires a strong token with a minimum length."""
        settings = Settings(
            environment="production",
            internal_service_token="too-short",
        )

        with pytest.raises(ValueError, match="INTERNAL_SERVICE_TOKEN"):
            settings.validate_runtime_settings()

    def test_accepts_non_empty_token_in_development(self):
        """Local development accepts any non-empty token."""
        settings = Settings(
            environment="development",
            internal_service_token="local-token",
        )

        settings.validate_runtime_settings()

    def test_accepts_strong_internal_service_token_in_production(self):
        """Production accepts a non-default token with sufficient length."""
        settings = Settings(
            environment="production",
            internal_service_token="x" * MIN_PRODUCTION_SECRET_LENGTH,
        )

        settings.validate_runtime_settings()
