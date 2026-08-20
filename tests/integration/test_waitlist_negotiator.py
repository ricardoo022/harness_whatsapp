"""Integration tests for the waitlist_negotiator agent.

Three layers, all against real services (no mocks):

- TestCalcomClient: real HTTP calls to Cal.com (calcom_client.py).
- TestWaitlistNegotiatorTools: the agent's tools (agent.py), called
  directly — without going through the LLM.
- TestWaitlistNegotiatorAgent: the full agent, real LLM (OpenRouter)
  negotiating end-to-end against the real Cal.com.

Requires CALCOM_API_KEY and CALCOM_EVENT_TYPE_ID configured (an event with
real availability in the next few days) — tests are skipped without them
(the `check_calcom_credentials` fixture, in conftest.py). Agent tests also
require OPENROUTER_API_KEY.

The client is identified by email, not phone — Cal.com's booking form only
collects name, email, and notes. Each test creates its own test client
(unique email) and cancels any leftovers at the end — it never touches
real client bookings.

Run with: pytest tests/integration/test_waitlist_negotiator.py -v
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
    """Unique email per test — doesn't collide with real clients."""
    return f"teste-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
def seeded_booking(check_calcom_credentials):
    """Creates a real test booking and guarantees it's cancelled at the end.

    Cleanup looks up the current booking by email (not by the original
    uid), because rescheduling tests swap the uid along the way.
    """
    slots = calcom_client.get_available_slots()
    if not slots:
        pytest.skip("No free slots on Cal.com to seed the test.")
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
        """With no API key configured, fails fast instead of an unauth. request."""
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
            pytest.skip("No free slots on Cal.com for the test.")
        start_iso = next(iter(slots.values()))[0]

        booking = calcom_client.create_booking(
            start_iso=start_iso,
            attendee_name="Teste Round Trip",
            attendee_email=_fake_email(),
        )
        assert booking["status"] == "accepted"

        cancelled = calcom_client.cancel_booking(booking["uid"])
        assert cancelled["status"] == "cancelled"


# --- agent.py tools (no LLM) ---


class TestWaitlistNegotiatorTools:
    def test_get_current_booking_tool_finds_seeded_booking(self, seeded_booking):
        _, email = seeded_booking
        result = get_current_booking.invoke({"email": email})
        # Kept in Portuguese — asserting against the tool's real (Portuguese) output.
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
            pytest.skip("No free slots on Cal.com to reschedule to.")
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


# --- Full agent (real LLM + real Cal.com) ---


class TestWaitlistNegotiatorAgent:
    def test_agent_compiles_with_three_tools(self):
        """Sanity check that doesn't depend on external credentials."""
        graph = build_graph()
        tool_names = {t.name for t in graph.nodes["tools"].bound.tools_by_name.values()}
        assert tool_names == {"get_current_booking", "check_availability", "book"}

    def test_agent_reschedules_to_explicit_slot(self, seeded_booking):
        """End-to-end: email + explicit time -> agent actually reschedules.

        The system prompt tells the agent to only call `book` after
        explicit client confirmation — so even giving the time already in
        the first message, the agent may (correctly) ask "confirm?"
        before booking. The test allows for that second turn instead of
        assuming everything resolves in a single message.
        """
        if not os.getenv("OPENROUTER_API_KEY"):
            pytest.skip("OPENROUTER_API_KEY not configured")

        old_booking, email = seeded_booking

        slots = calcom_client.get_available_slots()
        if not slots:
            pytest.skip("No free slots on Cal.com for the test.")
        target = datetime.fromisoformat(next(iter(slots.values()))[0])
        date_str = target.strftime("%d/%m/%Y")
        time_str = target.strftime("%H:%M")

        graph = build_graph(checkpointer=MemorySaver())
        config = {"configurable": {"thread_id": f"test-negotiator-{email}"}}

        # Simulated user message kept in Portuguese — the agent it's
        # talking to only speaks Portuguese to end users (see prompts.py).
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
            # Agent asked for confirmation instead of booking directly — confirm.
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
