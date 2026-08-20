"""Agente waitlist_negotiator - negocia um novo horário após um cancelamento.

Agente usando create_agent do LangChain 1.0, com três tools que conversam
com a agenda real do profissional via Cal.com (calcom_client.py). Usa o
mesmo middleware de contexto configurável (trim ou summarize) e a mesma
memória semântica cross-thread via LangGraph Store dos demais agentes do
catálogo.

Este arquivo contém a factory `build_graph()`. Para langgraph dev,
veja graph.py que exporta a variável `graph`.

Configuração via .env:
    OPENROUTER_API_KEY=sk-or-...       # API key do OpenRouter
    OPENROUTER_MODEL=anthropic/...     # Modelo principal
    CONTEXT_STRATEGY=trim              # trim | summarize | none
    CALCOM_API_KEY=cal_live_...        # API key do Cal.com
    CALCOM_EVENT_TYPE_ID=123           # Event type do serviço negociado
    CALCOM_TIMEZONE=Europe/Lisbon      # Timezone do profissional
    MEMORY_ENABLED=true                # Habilita memória semântica
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from whatsapp_langchain.agents.middleware import get_context_middleware
from whatsapp_langchain.agents.tools import read_memory, save_memory
from whatsapp_langchain.shared.llm import create_chat_model

from . import calcom_client
from .prompts import SYSTEM_PROMPT


@tool
def get_current_booking(email: str) -> str:
    """Busca a marcação atual do cliente pelo e-mail.

    Use esta tool assim que souber o e-mail do cliente, para confirmar
    qual serviço e horário ele tem marcado antes de negociar um novo.
    """
    booking = calcom_client.find_current_booking(email)
    if booking is None:
        return "Não encontrei nenhuma marcação futura para esse telefone."

    start = datetime.fromisoformat(booking["start"])
    return (
        f"Serviço: {booking['title']}. "
        f"Horário marcado: {start.strftime('%d/%m/%Y às %H:%M')}."
    )


@tool
def check_availability(date: str | None = None) -> str:
    """Consulta horários livres na agenda real do profissional.

    Args:
        date: Data no formato YYYY-MM-DD para checar um dia específico.
            Se omitido, consulta os próximos 7 dias.
    """
    slots_by_day = calcom_client.get_available_slots(date)
    if not slots_by_day:
        return "Não há horários livres nesse período."

    lines = []
    for day, slots in slots_by_day.items():
        times = ", ".join(
            datetime.fromisoformat(slot).strftime("%H:%M") for slot in slots
        )
        lines.append(f"{day}: {times}")
    return "\n".join(lines)


@tool
def book(date: str, time: str, email: str) -> str:
    """Cancela a marcação atual do cliente e reserva o novo horário.

    Só chame esta tool depois que o cliente confirmar explicitamente uma
    data e horário específicos para o novo agendamento.

    Args:
        date: Data no formato YYYY-MM-DD para o novo horário.
        time: Horário no formato HH:MM para o novo horário.
        email: E-mail do cliente, usado para localizar a marcação atual
            (que será cancelada) e reaproveitar o nome do cliente.
    """
    booking = calcom_client.find_current_booking(email)
    if booking is None:
        return "Não consigo reagendar: não encontrei uma marcação atual desse cliente."

    attendee = booking["attendees"][0]
    calcom_client.cancel_booking(booking["uid"])

    tz = ZoneInfo(calcom_client.CALCOM_TIMEZONE)
    start = datetime.fromisoformat(f"{date}T{time}").replace(tzinfo=tz)

    new_booking = calcom_client.create_booking(
        start_iso=start.isoformat(),
        attendee_name=attendee["name"],
        attendee_email=email,
    )
    confirmed_start = datetime.fromisoformat(new_booking["start"])
    return (
        "Marcação anterior cancelada. "
        f"Novo horário confirmado para {confirmed_start.strftime('%d/%m/%Y às %H:%M')}."
    )


def build_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    store: BaseStore | None = None,
):
    """Constrói o agente waitlist_negotiator.

    Se store for fornecido, habilita memória semântica (ex: lembrar o
    e-mail do cliente entre conversas) além das três tools de Cal.com.

    Args:
        checkpointer: Checkpointer para persistência de estado.
                      None em dev (in-memory), PostgresSaver em prod.
        store: Store para memória semântica cross-thread.
               None desabilita memória, InMemoryStore em dev,
               AsyncPostgresStore em prod.

    Returns:
        CompiledStateGraph: Agente compilado pronto para uso.
    """
    model = create_chat_model()
    middleware = get_context_middleware()

    tools = [get_current_booking, check_availability, book]
    if store:
        tools += [save_memory, read_memory]

    return create_agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        middleware=middleware,
        checkpointer=checkpointer,
        store=store,
    )
