"""Shared fixtures for tests.

This file is loaded automatically by pytest.
Contains fixtures reused across all tests.
"""

import os

import pytest
from dotenv import load_dotenv

# Loads .env before any test runs
load_dotenv()

_PLACEHOLDER_OPENROUTER_KEYS = {
    "",
    "xxx",
    "sk-or-v1-xxx",
}


def _has_valid_live_openrouter_key() -> bool:
    """Returns True only when live tests are explicitly opted in."""
    enabled = os.getenv("OPENROUTER_LIVE_TESTS", "").strip().lower()
    if enabled not in {"1", "true", "yes", "on"}:
        return False

    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    return api_key not in _PLACEHOLDER_OPENROUTER_KEYS


@pytest.fixture
def live_openrouter_api_key():
    """Requires a real API key and explicit opt-in for live tests."""
    if not _has_valid_live_openrouter_key():
        pytest.skip(
            "Live test requires a valid OPENROUTER_API_KEY and OPENROUTER_LIVE_TESTS=1"
        )

    return os.environ["OPENROUTER_API_KEY"]


@pytest.fixture
def check_calcom_credentials():
    """Checks whether Cal.com credentials are configured.

    Not autouse — only the waitlist_negotiator tests that actually call
    the Cal.com API need to request this fixture.
    """
    if not os.getenv("CALCOM_API_KEY") or not os.getenv("CALCOM_EVENT_TYPE_ID"):
        pytest.skip(
            "CALCOM_API_KEY/CALCOM_EVENT_TYPE_ID não configuradas. "
            "Pulando testes de integração com Cal.com."
        )


@pytest.fixture
def sample_messages():
    """Sample messages for context tests."""
    return [
        {"role": "user", "content": "Olá, meu nome é João."},
        {"role": "assistant", "content": "Olá João! Como posso ajudar?"},
        {"role": "user", "content": "Gosto de programação Python."},
        {"role": "assistant", "content": "Python é ótimo! O que desenvolve?"},
        {"role": "user", "content": "Estou aprendendo sobre LangChain."},
        {"role": "assistant", "content": "LangChain é excelente para agentes."},
        {"role": "user", "content": "Qual a diferença entre trim e summarize?"},
    ]
