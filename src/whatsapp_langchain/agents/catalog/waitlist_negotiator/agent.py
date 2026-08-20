"""waitlist_negotiator agent - negotiates a new time after a cancellation.

Agent using LangChain 1.0's create_agent, with three tools that talk to
the professional's real Cal.com calendar (calcom_client.py). Uses the same
configurable context middleware (trim or summarize) and the same
cross-thread semantic memory via LangGraph Store as the other agents in
the catalog.

This file contains the `build_graph()` factory. For langgraph dev,
see graph.py, which exports the `graph` variable.

Configuration via .env:
    OPENROUTER_API_KEY=sk-or-...       # OpenRouter API key
    OPENROUTER_MODEL=anthropic/...     # Main model
    CONTEXT_STRATEGY=trim              # trim | summarize | none
    CALCOM_API_KEY=cal_live_...        # Cal.com API key
    CALCOM_EVENT_TYPE_ID=123           # Event type of the negotiated service
    CALCOM_TIMEZONE=Europe/Lisbon      # Professional's timezone
    MEMORY_ENABLED=true                # Enables semantic memory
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
    """Looks up the client's current booking by email.

    Use this tool as soon as you know the client's email, to confirm
    which service and time they have booked before negotiating a new one.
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
    """Checks free slots on the professional's real calendar.

    Args:
        date: Date in YYYY-MM-DD format to check a specific day.
            If omitted, checks the next 7 days.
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
    """Cancels the client's current booking and reserves the new time.

    Only call this tool after the client has explicitly confirmed a
    specific date and time for the new appointment.

    Args:
        date: Date in YYYY-MM-DD format for the new time.
        time: Time in HH:MM format for the new time.
        email: Client's email, used to locate the current booking
            (which will be cancelled) and reuse the client's name.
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
    """Builds the waitlist_negotiator agent.

    If store is provided, enables semantic memory (e.g. remembering the
    client's email across conversations) in addition to the three Cal.com
    tools.

    Args:
        checkpointer: Checkpointer for state persistence.
                      None in dev (in-memory), PostgresSaver in prod.
        store: Store for cross-thread semantic memory.
               None disables memory, InMemoryStore in dev,
               AsyncPostgresStore in prod.

    Returns:
        CompiledStateGraph: Compiled agent, ready to use.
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
