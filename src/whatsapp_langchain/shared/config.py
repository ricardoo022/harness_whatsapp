"""Centralized configuration via environment variables.

Uses pydantic-settings to load, validate, and type all of the project's
configuration from environment variables or a .env file.

Usage:
    from whatsapp_langchain.shared.config import settings

    print(settings.database_url)
    print(settings.rate_limit_per_hour)

Most settings have sensible defaults for local development.
Shared admin/panel secrets must be filled in explicitly.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_PRODUCTION_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Project settings loaded from environment variables.

    Each field corresponds to an env var (case-insensitive).
    E.g.: database_url → DATABASE_URL
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database ---
    database_url: str = (
        "postgresql://postgres:postgres@localhost:5432/whatsapp_langchain"
    )

    # --- Environment ---
    # "development" (default) or "production" — controls behaviors like
    # exposing the synchronous webhook (disabled in production).
    environment: str = "development"

    # --- Server ---
    port: int = 8000
    log_level: str = "info"
    log_json: bool = False  # True in prod for structured logs

    # --- Twilio ---
    # Inbound (webhook signature validation)
    validate_twilio_signature: bool = False
    twilio_auth_token: str = ""
    twilio_webhook_url: str = ""

    # Outbound (worker sends messages via API Key)
    # Effective fallback is "mock" in local dev, "real" in production.
    twilio_outbound_mode: str = ""
    twilio_account_sid: str = ""
    twilio_api_key_sid: str = ""
    twilio_api_key_secret: str = ""
    twilio_from_number: str = ""

    # --- Rate Limit ---
    rate_limit_per_hour: int = 30

    # --- Debounce ---
    message_buffer_seconds: float = 2.0

    # --- LLM (OpenRouter) ---
    # All LLM, embeddings, and transcription calls use OpenRouter
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "x-ai/grok-4.1-fast"
    # Model dedicated to media preprocessing (image/audio)
    openrouter_midia_model: str = "google/gemini-2.5-flash-lite"

    # --- LLM Rate Limit ---
    llm_rate_limit_requests_per_second: float = 0.5
    llm_rate_limit_max_burst: int = 10

    # --- Worker ---
    poll_interval_seconds: float = 1.0
    lease_seconds: int = 60
    max_attempts: int = 3

    # --- Media ---
    media_image_enabled: bool = True
    media_audio_enabled: bool = True

    # --- Context Management (migrated from manual .env) ---
    context_strategy: str = "trim"
    trim_keep_turns: int = 5
    summarize_trigger_tokens: int = 4000
    summarize_keep_messages: int = 10
    summarize_model: str = "x-ai/grok-4.1-fast"

    # --- Internal Service Token ---
    # Token shared between the frontend and API to protect admin routes.
    # Fill this in for development too; use a strong token in production.
    internal_service_token: str = ""

    # --- Semantic Memory (LangGraph Store) ---
    memory_enabled: bool = True
    # Model name on OpenRouter (without the "openai:" prefix)
    embedding_model: str = "openai/text-embedding-3-small"
    embedding_dims: int = 1536
    memory_search_limit: int = 5

    # --- Cal.com (waitlist_negotiator) ---
    # Phase 1 = one provider, one event type, hardcoded.
    calcom_api_key: SecretStr | None = None
    calcom_base_url: str = "https://api.cal.com/v2"
    calcom_event_type_id: str = ""
    calcom_timezone: str = "Europe/Lisbon"

    @property
    def resolved_twilio_outbound_mode(self) -> str:
        """Resolves the Twilio outbound mode with a safe per-environment fallback."""
        mode = self.twilio_outbound_mode.strip().lower()
        if mode:
            return mode

        return "real" if self.environment == "production" else "mock"

    @property
    def is_production(self) -> bool:
        """Whether the application is running in production mode."""
        return self.environment.strip().lower() == "production"

    def validate_runtime_settings(self) -> None:
        """Validates minimum configuration and per-environment hardening."""
        token = self.internal_service_token.strip()
        if not token:
            raise ValueError(
                "INTERNAL_SERVICE_TOKEN must be set before starting the API."
            )

        if self.is_production and len(token) < MIN_PRODUCTION_SECRET_LENGTH:
            raise ValueError(
                "Production requires a strong INTERNAL_SERVICE_TOKEN value. "
                "Update the env vars before deploying."
            )


# Singleton — import from anywhere in the project
settings = Settings()
