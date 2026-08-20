"""Cliente HTTP para a API v2 do Cal.com.

Único módulo que conhece o formato das chamadas HTTP do Cal.com. As tools do
agente (`agent.py`) chamam as funções daqui — isso isola a integração para
que trocar de backend de calendário no futuro não precise tocar nas tools.

Configuração via .env:
    CALCOM_API_KEY=cal_live_...     # Chave de API do Cal.com
    CALCOM_BASE_URL=https://api.cal.com/v2
    CALCOM_EVENT_TYPE_ID=123        # Event Type do serviço negociado
    CALCOM_TIMEZONE=Europe/Lisbon
"""

from datetime import UTC, datetime, timedelta

import httpx

from whatsapp_langchain.shared.config import settings

CALCOM_BASE_URL = settings.calcom_base_url
CALCOM_EVENT_TYPE_ID = settings.calcom_event_type_id
CALCOM_TIMEZONE = settings.calcom_timezone
CALCOM_API_KEY = settings.calcom_api_key

# cal-api-version varia por endpoint — cada um fixa a versão do contrato que
# implementamos, evitando cair silenciosamente numa versão mais antiga.
_SLOTS_API_VERSION = "2024-09-04"
_BOOKINGS_LIST_API_VERSION = "2026-05-01"
_BOOKINGS_CREATE_API_VERSION = "2026-02-25"
_BOOKINGS_CANCEL_API_VERSION = "2026-02-25"

# Default httpx timeout (5s) é curto demais para os endpoints de booking do
# Cal.com, que podem demorar mais (sync de calendário, webhooks, etc).
_TIMEOUT = 30.0


def _auth_header() -> str:
    if CALCOM_API_KEY is None:
        raise RuntimeError("CALCOM_API_KEY não configurada no .env")
    return f"Bearer {CALCOM_API_KEY.get_secret_value()}"


def find_current_booking(email: str) -> dict | None:
    """Busca a marcação futura ativa do cliente pelo e-mail.

    O formulário de agendamento do Cal.com só coleta nome, e-mail e notas
    (sem telefone), então o e-mail é o identificador do cliente. A API
    filtra por attendeeEmail diretamente.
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
    """Lista as próximas marcações do event type configurado (sem filtro de cliente)."""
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
    """Cancela uma marcação existente no Cal.com."""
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
    """Consulta horários livres no Cal.com.

    Se `date` (YYYY-MM-DD) for informado, limita a janela a esse dia.
    Caso contrário, consulta os próximos 7 dias.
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
    """Cria uma marcação real no Cal.com para o horário negociado."""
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
