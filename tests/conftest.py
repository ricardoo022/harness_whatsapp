"""Shared fixtures for tests.

This file is loaded automatically by pytest.
Contains fixtures reused across all tests.
"""

import os

import pytest
from dotenv import load_dotenv

# Loads .env before any test runs
load_dotenv()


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
