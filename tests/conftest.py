"""Fixtures compartilhadas para testes.

Este arquivo é carregado automaticamente pelo pytest.
Contém fixtures reutilizáveis em todos os testes.
"""

import os

import pytest
from dotenv import load_dotenv

# Carrega .env antes de qualquer teste
load_dotenv()


@pytest.fixture
def check_calcom_credentials():
    """Verifica se as credenciais do Cal.com estão configuradas.

    Não é autouse — só os testes do waitlist_negotiator que realmente
    chamam a API do Cal.com precisam pedir esta fixture.
    """
    if not os.getenv("CALCOM_API_KEY") or not os.getenv("CALCOM_EVENT_TYPE_ID"):
        pytest.skip(
            "CALCOM_API_KEY/CALCOM_EVENT_TYPE_ID não configuradas. "
            "Pulando testes de integração com Cal.com."
        )


@pytest.fixture
def sample_messages():
    """Mensagens de exemplo para testes de contexto."""
    return [
        {"role": "user", "content": "Olá, meu nome é João."},
        {"role": "assistant", "content": "Olá João! Como posso ajudar?"},
        {"role": "user", "content": "Gosto de programação Python."},
        {"role": "assistant", "content": "Python é ótimo! O que desenvolve?"},
        {"role": "user", "content": "Estou aprendendo sobre LangChain."},
        {"role": "assistant", "content": "LangChain é excelente para agentes."},
        {"role": "user", "content": "Qual a diferença entre trim e summarize?"},
    ]
