"""Testes de integração para o agente waitlist_negotiator.

Três camadas, todas contra serviços reais (sem mocks):

- TestCalcomClient: chamadas HTTP reais ao Cal.com (calcom_client.py).
- TestWaitlistNegotiatorTools: as tools do agente (agent.py), chamadas
  diretamente — sem passar pelo LLM.
- TestWaitlistNegotiatorAgent: o agente completo, LLM real (OpenRouter)
  negociando de ponta a ponta contra o Cal.com real.

Requer CALCOM_API_KEY e CALCOM_EVENT_TYPE_ID configuradas (evento com
disponibilidade real nos próximos dias) — testes são pulados sem elas
(fixture `check_calcom_credentials`, em conftest.py). Os testes de agente
também exigem OPENROUTER_API_KEY.

O cliente é identificado por e-mail, não telefone — o formulário de
agendamento do Cal.com só coleta nome, e-mail e notas. Cada teste cria seu
próprio cliente de teste (e-mail único) e cancela o que sobrar no fim —
nunca toca em marcações reais de clientes.

Executar com: pytest tests/integration/test_waitlist_negotiator.py -v
"""

import os
import uuid
from datetime import datetime

import httpx
import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from whatsapp_langchain.agents.catalog.waitlist_negotiator import calcom_client
from whatsapp_langchain.agents.catalog.waitlist_negotiator.agent import (
    book,
    build_graph,
    check_availability,
    get_current_booking,
)

# --- Fixtures ---


def _fake_email() -> str:
    """E-mail único por teste — não colide com clientes reais."""
    return f"teste-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
def seeded_booking(check_calcom_credentials):
    """Cria uma marcação real de teste e garante que fica cancelada no fim.

    A limpeza busca a marcação atual pelo e-mail (não pelo uid original),
    porque testes de reagendamento trocam de uid no meio do caminho.
    """
    slots = calcom_client.get_available_slots()
    if not slots:
        pytest.skip("Nenhum horário livre no Cal.com para seedar o teste.")
    first_day = next(iter(slots))
    start_iso = slots[first_day][0]

    email = _fake_email()
    booking = calcom_client.create_booking(
        start_iso=start_iso,
        attendee_name="Teste Automatizado",
        attendee_email=email,
    )

    yield booking, email

    current = calcom_client.find_current_booking(email)
    if current is not None:
        try:
            calcom_client.cancel_booking(current["uid"])
        except httpx.HTTPStatusError:
            pass


# --- calcom_client.py ---


class TestCalcomClient:
    def test_auth_header_raises_without_api_key(self, monkeypatch):
        """Sem API key configurada, falha cedo em vez de mandar request sem auth."""
        monkeypatch.setattr(calcom_client, "CALCOM_API_KEY", None)
        with pytest.raises(RuntimeError):
            calcom_client._auth_header()

    def test_find_current_booking_returns_none_for_unknown_email(
        self, check_calcom_credentials
    ):
        assert calcom_client.find_current_booking("desconhecido@example.com") is None

    def test_find_current_booking_finds_seeded_booking(self, seeded_booking):
        booking, email = seeded_booking
        found = calcom_client.find_current_booking(email)
        assert found is not None
        assert found["uid"] == booking["uid"]

    def test_get_available_slots_returns_well_formed_structure(
        self, check_calcom_credentials
    ):
        slots = calcom_client.get_available_slots()
        assert isinstance(slots, dict)
        for day, times in slots.items():
            assert isinstance(day, str)
            assert isinstance(times, list)

    def test_cancel_and_create_booking_round_trip(self, check_calcom_credentials):
        slots = calcom_client.get_available_slots()
        if not slots:
            pytest.skip("Nenhum horário livre no Cal.com para o teste.")
        start_iso = next(iter(slots.values()))[0]

        booking = calcom_client.create_booking(
            start_iso=start_iso,
            attendee_name="Teste Round Trip",
            attendee_email=_fake_email(),
        )
        assert booking["status"] == "accepted"

        cancelled = calcom_client.cancel_booking(booking["uid"])
        assert cancelled["status"] == "cancelled"


# --- agent.py tools (sem LLM) ---


class TestWaitlistNegotiatorTools:
    def test_get_current_booking_tool_finds_seeded_booking(self, seeded_booking):
        _, email = seeded_booking
        result = get_current_booking.invoke({"email": email})
        assert "Horário marcado" in result

    def test_get_current_booking_tool_unknown_email(self, check_calcom_credentials):
        result = get_current_booking.invoke({"email": "desconhecido@example.com"})
        assert "não encontrei" in result.lower()

    def test_check_availability_tool_returns_text(self, check_calcom_credentials):
        result = check_availability.invoke({"date": None})
        assert isinstance(result, str)
        assert result != ""

    def test_book_tool_cancels_old_and_creates_new(self, seeded_booking):
        old_booking, email = seeded_booking

        slots = calcom_client.get_available_slots()
        if not slots:
            pytest.skip("Nenhum horário livre no Cal.com para reagendar.")
        target = datetime.fromisoformat(next(iter(slots.values()))[0])

        result = book.invoke(
            {
                "date": target.strftime("%Y-%m-%d"),
                "time": target.strftime("%H:%M"),
                "email": email,
            }
        )
        assert "confirmado" in result.lower()

        current = calcom_client.find_current_booking(email)
        assert current is not None
        assert current["uid"] != old_booking["uid"]

    def test_book_tool_unknown_email_does_not_book(self, check_calcom_credentials):
        result = book.invoke(
            {"date": "2030-01-01", "time": "10:00", "email": "desconhecido@example.com"}
        )
        assert "não" in result.lower()


# --- Agente completo (LLM real + Cal.com real) ---


class TestWaitlistNegotiatorAgent:
    def test_agent_compiles_with_three_tools(self):
        """Sanity check que não depende de credenciais externas."""
        graph = build_graph()
        tool_names = {t.name for t in graph.nodes["tools"].bound.tools_by_name.values()}
        assert tool_names == {"get_current_booking", "check_availability", "book"}

    def test_agent_reschedules_to_explicit_slot(self, seeded_booking):
        """Ponta a ponta: e-mail + horário explícito -> agente reagenda de fato.

        O system prompt manda o agente só chamar `book` depois de confirmação
        explícita do cliente — então mesmo dando o horário já na primeira
        mensagem, o agente pode (corretamente) perguntar "confirma?" antes de
        reservar. O teste permite esse segundo turno em vez de assumir que
        tudo se resolve numa mensagem só.
        """
        if not os.getenv("OPENROUTER_API_KEY"):
            pytest.skip("OPENROUTER_API_KEY não configurada")

        old_booking, email = seeded_booking

        slots = calcom_client.get_available_slots()
        if not slots:
            pytest.skip("Nenhum horário livre no Cal.com para o teste.")
        target = datetime.fromisoformat(next(iter(slots.values()))[0])
        date_str = target.strftime("%d/%m/%Y")
        time_str = target.strftime("%H:%M")

        graph = build_graph(checkpointer=MemorySaver())
        config = {"configurable": {"thread_id": f"test-negotiator-{email}"}}

        graph.invoke(
            {
                "messages": [
                    HumanMessage(
                        content=(
                            f"Meu e-mail é {email}. Não vou conseguir ir no meu "
                            f"horário marcado, quero remarcar para o dia {date_str} "
                            f"às {time_str}."
                        )
                    )
                ]
            },
            config=config,
        )

        current = calcom_client.find_current_booking(email)
        assert current is not None
        if current["uid"] == old_booking["uid"]:
            # Agente pediu confirmação em vez de reservar direto — confirma.
            graph.invoke(
                {
                    "messages": [
                        HumanMessage(content="Sim, pode confirmar esse horário.")
                    ]
                },
                config=config,
            )
            current = calcom_client.find_current_booking(email)

        assert current is not None
        assert current["uid"] != old_booking["uid"]
