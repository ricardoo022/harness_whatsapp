"""HTTP client for the Cal.com v2 API.

The only module that knows the shape of Cal.com's HTTP calls. The agent's
tools (`agent.py`) call the functions here — this isolates the integration
so that swapping calendar backends in the future doesn't require touching
the tools.

Configuration via .env:
    CALCOM_API_KEY=cal_live_...     # Cal.com API key
    CALCOM_BASE_URL=https://api.cal.com/v2
    CALCOM_EVENT_TYPE_ID=123        # Event Type of the negotiated service
    CALCOM_TIMEZONE=Europe/Lisbon
"""

from datetime import UTC, datetime, timedelta

import httpx

from whatsapp_langchain.shared.config import settings

CALCOM_BASE_URL = settings.calcom_base_url
CALCOM_EVENT_TYPE_ID = settings.calcom_event_type_id
CALCOM_TIMEZONE = settings.calcom_timezone
CALCOM_API_KEY = settings.calcom_api_key

# cal-api-version varies per endpoint — each one pins the contract version
# we implement, avoiding a silent drift to an older version.
_SLOTS_API_VERSION = "2024-09-04"
_BOOKINGS_LIST_API_VERSION = "2026-05-01"
_BOOKINGS_CREATE_API_VERSION = "2026-02-25"
_BOOKINGS_CANCEL_API_VERSION = "2026-02-25"

# The default httpx timeout (5s) is too short for Cal.com's booking
# endpoints, which can take longer (calendar sync, webhooks, etc).
_TIMEOUT = 30.0


def _auth_header() -> str:
    if CALCOM_API_KEY is None:
        raise RuntimeError("CALCOM_API_KEY não configurada no .env")
    return f"Bearer {CALCOM_API_KEY.get_secret_value()}"


def find_current_booking(email: str) -> dict | None:
    """Looks up the client's active future booking by email.

    Cal.com's booking form only collects name, email and notes (no
    phone number), so email is the client identifier. The API filters
    directly on attendeeEmail.
    """
    response = httpx.get(
        f"{CALCOM_BASE_URL}/bookings",
        headers={
            "Authorization": _auth_header(),
            "cal-api-version": _BOOKINGS_LIST_API_VERSION,
        },
        params={
            "status": "upcoming",
            "eventTypeId": CALCOM_EVENT_TYPE_ID,
            "attendeeEmail": email,
            "sortStart": "asc",
            "limit": 1,
        },
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    bookings = response.json()["data"]
    return bookings[0] if bookings else None


def list_upcoming_bookings(limit: int = 20) -> list[dict]:
    """Lists upcoming bookings for the configured event type (no client filter)."""
    response = httpx.get(
        f"{CALCOM_BASE_URL}/bookings",
        headers={
            "Authorization": _auth_header(),
            "cal-api-version": _BOOKINGS_LIST_API_VERSION,
        },
        params={
            "status": "upcoming",
            "eventTypeId": CALCOM_EVENT_TYPE_ID,
            "sortStart": "asc",
            "limit": limit,
        },
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["data"]


def cancel_booking(booking_uid: str, reason: str = "Reagendado via WhatsApp") -> dict:
    """Cancels an existing booking in Cal.com."""
    response = httpx.post(
        f"{CALCOM_BASE_URL}/bookings/{booking_uid}/cancel",
        headers={
            "Authorization": _auth_header(),
            "cal-api-version": _BOOKINGS_CANCEL_API_VERSION,
        },
        json={"cancellationReason": reason},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["data"]


def get_available_slots(date: str | None = None) -> dict[str, list[str]]:
    """Queries free slots on Cal.com.

    If `date` (YYYY-MM-DD) is given, limits the window to that day.
    Otherwise, checks the next 7 days.
    """
    if date:
        start = datetime.fromisoformat(date).replace(tzinfo=UTC)
        end = start + timedelta(days=1)
    else:
        start = datetime.now(UTC)
        end = start + timedelta(days=7)

    response = httpx.get(
        f"{CALCOM_BASE_URL}/slots",
        headers={
            "Authorization": _auth_header(),
            "cal-api-version": _SLOTS_API_VERSION,
        },
        params={
            "eventTypeId": CALCOM_EVENT_TYPE_ID,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "timeZone": CALCOM_TIMEZONE,
        },
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()["data"]
    return {day: [slot["start"] for slot in slots] for day, slots in data.items()}


def create_booking(start_iso: str, attendee_name: str, attendee_email: str) -> dict:
    """Creates a real booking in Cal.com for the negotiated time."""
    response = httpx.post(
        f"{CALCOM_BASE_URL}/bookings",
        headers={
            "Authorization": _auth_header(),
            "cal-api-version": _BOOKINGS_CREATE_API_VERSION,
        },
        json={
            "eventTypeId": int(CALCOM_EVENT_TYPE_ID),
            "start": start_iso,
            "attendee": {
                "name": attendee_name,
                "email": attendee_email,
                "timeZone": CALCOM_TIMEZONE,
            },
        },
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["data"]
