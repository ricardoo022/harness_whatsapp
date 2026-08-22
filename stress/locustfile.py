"""Stress test scenarios for the WhatsApp LangChain API.

Uses Locust to simulate multiple users sending messages via the Twilio
webhook. Each request is signed with HMAC-SHA1 to pass the API's security
validation (the same logic Twilio uses in production).

Required environment variables:
    TWILIO_AUTH_TOKEN: Twilio auth token (same one configured on the API).
    TWILIO_WEBHOOK_URL: Base URL used to compute the signature.
                        E.g. http://localhost:8000 or a Railway URL.

Usage:
    cd stress
    uv venv && source .venv/bin/activate
    uv pip install -r requirements.txt
    locust
"""

import base64
import hashlib
import hmac
import os
import random
import time
import uuid

from dotenv import load_dotenv
from faker import Faker
from locust import HttpUser, between, task

# Loads .env from the stress/ directory (if present)
load_dotenv()

# Faker with the pt_BR locale to generate realistic Portuguese text,
# since these simulate real WhatsApp end users of the product.
fake = Faker("pt_BR")

# --- Configuration via environment variables ---

# Twilio auth token — needed to generate valid signatures.
# Must be the SAME token configured on the API (TWILIO_AUTH_TOKEN).
AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")

# Base webhook URL — used to build the full URL for the signature.
# Behind a proxy/tunnel, the public URL differs from Locust's internal host.
WEBHOOK_URL = os.environ.get("TWILIO_WEBHOOK_URL", "http://localhost:8000")

# Webhook endpoint with the default agent
WEBHOOK_PATH = "/webhook/twilio?agent=waitlist_negotiator"


def generate_twilio_signature(url: str, params: dict[str, str], auth_token: str) -> str:
    """Generates a valid X-Twilio-Signature for stress testing.

    The algorithm follows exactly what Twilio does in production:
    1. Starts with the full webhook URL (including query params)
    2. Sorts the POST parameters alphabetically by key
    3. Appends each key+value pair to the URL (no separators)
    4. Signs the resulting string with HMAC-SHA1 using the auth token
    5. Base64-encodes the result

    This lets our tests pass signature validation without disabling it,
    simulating realistic traffic.

    Args:
        url: Full webhook URL (e.g. http://localhost:8000/webhook/twilio?agent=waitlist_negotiator).
        params: Form POST parameters (Body, From, To, etc.).
        auth_token: Twilio auth token.

    Returns:
        Base64 signature compatible with X-Twilio-Signature.
    """
    # Builds the data string: URL + sorted params concatenated
    data = url
    for key in sorted(params.keys()):
        data += key + params[key]

    # HMAC-SHA1 with the auth token as the key
    # Twilio uses SHA1 for historical reasons — sufficient for webhook validation
    signature = hmac.new(
        auth_token.encode("utf-8"),
        data.encode("utf-8"),
        hashlib.sha1,
    ).digest()

    return base64.b64encode(signature).decode("utf-8")


def build_webhook_url() -> str:
    """Builds the full webhook URL used to compute the signature.

    The URL must include both the path AND the query params, since
    Twilio includes all of that in the signature calculation.

    Returns:
        Full URL (e.g. http://localhost:8000/webhook/twilio?agent=waitlist_negotiator).
    """
    base = WEBHOOK_URL.rstrip("/")
    return f"{base}{WEBHOOK_PATH}"


def make_twilio_payload(body: str, phone: str) -> dict[str, str]:
    """Builds a payload in the format Twilio sends to webhooks.

    Simulates the fields Twilio includes in each webhook POST:
    - MessageSid: unique message id (we generate a UUID)
    - From: sender number in whatsapp:+XXXXXXXXXXX format
    - To: the bot's number (fixed for tests)
    - Body: message text
    - NumMedia: number of attached media items (always 0 for text tests)

    Args:
        body: Message text.
        phone: Phone number in E.164 format (e.g. +5511999999999).

    Returns:
        Dict with the Twilio form fields.
    """
    return {
        "MessageSid": f"SM{uuid.uuid4().hex[:32]}",
        "From": f"whatsapp:{phone}",
        "To": "whatsapp:+14155238886",
        "Body": body,
        "NumMedia": "0",
    }


class TwilioWebhookUser(HttpUser):
    """Simulates a WhatsApp user sending messages via the Twilio webhook.

    Each instance represents a unique phone number (generated via Faker)
    that sends messages 1 to 3 seconds apart.

    Two scenarios with different weights:
    - Normal message (weight 10): short sentences, simulates casual conversation
    - Long message (weight 1): long paragraphs, tests text-size limits

    The base is set up to be extended with additional scenarios:
    - async webhook scenario
    - sync webhook scenario
    - burst scenario (rapid-fire messages)
    """

    # Interval between requests: 1 to 3 seconds (simulates human typing)
    wait_time = between(1, 3)

    def on_start(self) -> None:
        """Initial setup for each virtual user.

        Generates a unique Brazilian phone number for this user, ensuring
        each Locust instance simulates a different sender.
        """
        # Generates a unique Brazilian number in E.164 format
        self.phone = f"+55{fake.msisdn()[4:]}"

        if not AUTH_TOKEN:
            # Visible warning in the log — without a token, the API will reject with 403
            print(
                "[WARNING] TWILIO_AUTH_TOKEN not set. "
                "Requests will be rejected if signature validation is enabled."
            )

    def send_message(self, body: str) -> None:
        """Sends a message to the webhook with a valid Twilio signature.

        Builds the payload, generates the HMAC-SHA1 signature, and POSTs it.
        This method centralizes the sending logic for every scenario.

        Args:
            body: Message text to send.
        """
        url = build_webhook_url()
        params = make_twilio_payload(body, self.phone)
        signature = generate_twilio_signature(url, params, AUTH_TOKEN)

        self.client.post(
            WEBHOOK_PATH,
            data=params,
            headers={"X-Twilio-Signature": signature},
        )

    @task(10)
    def send_normal_message(self) -> None:
        """Sends a short message — simulates everyday casual conversation.

        Weight 10: this is the most common scenario. Generates 3-15 word
        sentences, representing quick questions or short replies typical
        of WhatsApp.
        """
        word_count = fake.random_int(min=3, max=15)
        body = fake.sentence(nb_words=word_count)
        self.send_message(body)

    @task(1)
    def send_long_message(self) -> None:
        """Sends a long message — tests processing of long text.

        Weight 1: less frequent scenario. Generates a ~10-sentence
        paragraph, simulating users who send long text in one go.
        Useful for testing size limits and processing time.
        """
        body = fake.paragraph(nb_sentences=10)
        self.send_message(body)


# --- Burst scenario ---


class BurstUser(HttpUser):
    """Simulates rapid-fire message bursts on the async webhook.

    Tests system behavior when a user sends many messages in quick
    succession (e.g. pasting multiple lines, or frantic messaging).
    This pattern is common on WhatsApp and specifically stresses:

    - Rate limiting: the system must reject or queue without losing messages
    - Queue growth: many messages arrive at once, the worker must drain
      the queue without an ever-growing backlog
    - Debounce: if grouping logic exists, it must hold up under pressure
    - Database stability: many concurrent writes to PostgreSQL

    The pattern: a burst of 5-20 rapid messages (0.1-0.5s apart), then
    a 5-15 second pause before the next burst.
    """

    # Pause BETWEEN bursts: 5 to 15 seconds so the system can breathe
    wait_time = between(5, 15)

    # Default weight — generates traffic comparable to TwilioWebhookUser
    weight = 1

    def on_start(self) -> None:
        """Generates a unique phone number for this virtual user."""
        self.phone = f"+55{fake.msisdn()[4:]}"

        if not AUTH_TOKEN:
            print(
                "[WARNING] TWILIO_AUTH_TOKEN not set. "
                "BurstUser requests will be rejected if validation is enabled."
            )

    @task
    def send_burst(self) -> None:
        """Sends a burst of 5-20 messages with a minimal interval between them.

        Each message is signed individually (just like Twilio would). The
        interval between messages within the burst is 0.1 to 0.5 seconds,
        simulating a user typing/pasting quickly.

        After the burst, Locust applies wait_time (5-15s) automatically
        before calling send_burst again.
        """
        burst_size = random.randint(5, 20)

        for i in range(burst_size):
            word_count = fake.random_int(min=2, max=10)
            body = fake.sentence(nb_words=word_count)

            url = build_webhook_url()
            params = make_twilio_payload(body, self.phone)
            signature = generate_twilio_signature(url, params, AUTH_TOKEN)

            self.client.post(
                WEBHOOK_PATH,
                data=params,
                headers={"X-Twilio-Signature": signature},
            )

            # Small pause between messages in the burst (0.1 to 0.5s)
            # Simulates fast typing/pasting speed
            if i < burst_size - 1:
                time.sleep(random.uniform(0.1, 0.5))
