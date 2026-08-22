"""Realistic-flow E2E tests — full user journeys.

Each scenario simulates a real usage journey of the WhatsApp + LangGraph
system, exercising the integration between webhook, queue, worker, agent,
and admin API.

These tests are ideal for demonstrating in class how to debug the system:
- Each step prints to the terminal what it's doing (via capsys/print)
- Assertions have descriptive messages explaining what failed
- Checks cross the database (direct queries) with the API (admin endpoints)

Prerequisite:
    docker compose up -d --build

Usage:
    # Run all scenarios
    uv run pytest tests/integration/test_realistic_flows.py -v -s

    # Run a specific scenario
    uv run pytest tests/integration/test_realistic_flows.py -v -s -k "new_user"

    # With detailed output for debugging in class
    uv run pytest tests/integration/test_realistic_flows.py -v -s --tb=long

Note: the webhook message bodies below (simulated WhatsApp user messages)
are intentionally left in Portuguese — they go through the real
end-to-end pipeline and talk to the real waitlist_negotiator agent, which
only speaks Portuguese to end users (see its SYSTEM_PROMPT).
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx
import psycopg
import pytest

from .helpers import (
    API_BASE_URL,
    clear_thread_checkpoints,
    count_queue_entries,
    get_admin_api_headers,
    get_db_url,
    query_conversation,
    query_queue_entry,
    send_webhook,
    send_webhook_and_wait,
    unique_phone,
    unique_sid,
    wait_conversation_count,
    wait_memory_saved,
    wait_queue_done,
    wait_terminal_status,
)

pytestmark = pytest.mark.docker_demo
ADMIN_API_HEADERS = get_admin_api_headers()


# ---------------------------------------------------------------------------
# Fixture: validates that the Docker stack is running
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def db_url() -> str:
    """Validates prerequisites and returns the database URL."""
    try:
        response = httpx.get(f"{API_BASE_URL}/health", timeout=3)
        if response.status_code != 200:
            pytest.skip("API not healthy. Run: make up")
    except Exception:
        pytest.skip("API not reachable. Run: make up")

    url = get_db_url()
    try:
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
    except Exception:
        pytest.skip("DB not reachable. Check docker compose and DATABASE_URL")

    return url


# ============================================================================
# Scenario 1: New User Journey
# ============================================================================


class TestNewUserJourney:
    """Simulates Maria sending her first message and then a follow-up.

    Verifies the full pipeline: webhook → queue → worker → conversations → admin API.
    Each step is printed to the terminal to make debugging in class easier.
    """

    def test_new_user_multi_turn_conversation(self, db_url: str) -> None:
        """Maria sends 2 messages and we verify the whole pipeline."""
        phone = unique_phone("11")
        agent = "waitlist_negotiator"

        # --- Step 1: First message ---
        print(f"\n{'=' * 60}")
        print("SCENARIO: New User Journey")
        print(f"Phone: {phone}")
        print(f"{'=' * 60}")

        print("\n[1/8] Sending first message...")
        sid1 = unique_sid("SMNEW")
        resp1 = send_webhook(phone, "Olá! O que vocês fazem?", message_sid=sid1)
        assert resp1.status_code == 200, f"Webhook returned {resp1.status_code}"
        print(f"  ✓ Webhook accepted (SID: {sid1})")

        print("[2/8] Waiting for processing...")
        status1, output1, error1, _ = wait_terminal_status(db_url, sid1)
        assert status1 == "done", f"Message 1 failed: {error1}"
        assert output1 and output1.strip(), "Empty response for message 1"
        print(f"  ✓ Response: {output1[:80]}...")

        print("[3/8] Checking conversations in the database...")
        conv = query_conversation(db_url, phone, agent)
        assert conv is not None, "Conversation was not created in conversations"
        assert conv[0] == 1, f"Expected message_count 1, got {conv[0]}"
        print(f"  ✓ conversations.message_count = {conv[0]}")

        # --- Step 2: Follow-up ---
        print("\n[4/8] Sending second message (follow-up)...")
        sid2 = unique_sid("SMNEW")
        resp2 = send_webhook(phone, "Como posso aprender mais?", message_sid=sid2)
        assert resp2.status_code == 200
        print(f"  ✓ Webhook accepted (SID: {sid2})")

        print("[5/8] Waiting for processing...")
        status2, output2, error2, _ = wait_terminal_status(db_url, sid2)
        assert status2 == "done", f"Message 2 failed: {error2}"
        assert output2 and output2.strip(), "Empty response for message 2"
        print(f"  ✓ Response: {output2[:80]}...")

        print("[6/8] Checking updated conversations...")
        conv2 = wait_conversation_count(db_url, phone, agent, expected_count=2)
        assert conv2[0] == 2, f"Expected message_count 2, got {conv2[0]}"
        print(f"  ✓ conversations.message_count = {conv2[0]}")

        # --- Step 3: Verification via Admin API ---
        print("[7/8] Checking via GET /api/chats/{phone}...")
        chat_resp = httpx.get(
            f"{API_BASE_URL}/api/chats/{phone}",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert chat_resp.status_code == 200
        chat_data = chat_resp.json()
        messages = chat_data["messages"]
        # Should have at least 2 messages with status done
        done_msgs = [m for m in messages if m["status"] == "done"]
        assert len(done_msgs) >= 2, f"Expected >= 2 done messages, got {len(done_msgs)}"
        print(f"  ✓ API returned {len(done_msgs)} processed messages")

        print("[8/8] Checking via GET /api/chats (listing)...")
        list_resp = httpx.get(
            f"{API_BASE_URL}/api/chats",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert list_resp.status_code == 200
        chats = list_resp.json()["chats"]
        our_chat = [c for c in chats if c["phone_number"] == phone]
        assert len(our_chat) == 1, f"Conversation for {phone} not in the listing"
        count = our_chat[0]["message_count"]
        print(f"  ✓ Conversation in the listing, message_count={count}")

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")


# ============================================================================
# Scenario 2: Persistent Semantic Memory
# ============================================================================


class TestSemanticMemory:
    """Simulates João saving a fact and retrieving it in a new session.

    Verifies that semantic memory (Postgres Store) persists even after
    clearing the thread's checkpoints.
    """

    def test_memory_persists_across_sessions(self, db_url: str) -> None:
        """João saves a secret code and retrieves it with no conversation history."""
        phone = unique_phone("21")
        thread_id = f"{phone}:waitlist_negotiator"
        token = f"rhawk-{uuid.uuid4().hex[:8]}"

        print(f"\n{'=' * 60}")
        print("SCENARIO: Persistent Semantic Memory")
        print(f"Phone: {phone} | Token: {token}")
        print(f"{'=' * 60}")

        # --- Step 1: Save memory ---
        print("\n[1/6] Sending message to save memory...")
        sid_save = unique_sid("SMMEM")
        resp = send_webhook(
            phone,
            (
                "Use a ferramenta save_memory e salve este fato sobre mim: "
                f"meu código de acesso é {token}. "
                "Depois confirme em uma frase curta."
            ),
            message_sid=sid_save,
        )
        assert resp.status_code == 200
        print(f"  ✓ Webhook accepted (SID: {sid_save})")

        print("[2/6] Waiting for processing + saving...")
        status, output, error, _ = wait_terminal_status(db_url, sid_save)
        assert status == "done", f"Failed to save: {error}"
        print(f"  ✓ Agent replied: {output[:80]}...")

        print("[3/6] Waiting for memory in the store...")
        wait_memory_saved(db_url, phone, contains=token)
        print(f"  ✓ Memory with '{token}' found in the store")

        # --- Step 2: Clear checkpoints (simulates a new session) ---
        print("[4/6] Clearing the thread's checkpoints (simulates a new session)...")
        clear_thread_checkpoints(db_url, thread_id)
        print("  ✓ Checkpoints removed")

        # --- Step 3: Retrieve memory ---
        print("[5/6] Sending message to retrieve memory...")
        sid_recall = unique_sid("SMMEM")
        resp2 = send_webhook(
            phone,
            (
                "Sem usar save_memory agora, use read_memory para recuperar "
                "meu código de acesso e responda apenas com o valor."
            ),
            message_sid=sid_recall,
        )
        assert resp2.status_code == 200

        print("[6/6] Checking whether the agent retrieved the token...")
        status2, output2, error2, _ = wait_terminal_status(db_url, sid_recall)
        assert status2 == "done", f"Recall failed: {error2}"
        assert token.lower() in output2.lower(), (
            f"Token '{token}' not found in the response: {output2}"
        )
        print(f"  ✓ Agent returned the token: {output2[:80]}...")

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")


# ============================================================================
# Scenario 3: Fast Message Debounce
# ============================================================================


class TestDebounce:
    """Simulates Pedro sending 3 messages in rapid succession.

    The system's debounce (buffer_seconds=2.0) should group the messages
    into a single queue entry, concatenating the texts.
    """

    def test_debounce_groups_fast_messages(self, db_url: str) -> None:
        """3 fast messages become 1 queue entry."""
        phone = unique_phone("31")
        agent = "waitlist_negotiator"
        messages = ["Oi", "Tudo bem?", "Quero saber sobre LangGraph"]

        print(f"\n{'=' * 60}")
        print("SCENARIO: Fast Message Debounce")
        print(f"Phone: {phone}")
        print(f"{'=' * 60}")

        # --- Step 1: Send 3 messages WITHOUT waiting between them ---
        print(f"\n[1/4] Sending {len(messages)} messages in rapid succession...")
        sids = []
        for i, msg in enumerate(messages):
            sid = unique_sid("SMDEB")
            resp = send_webhook(phone, msg, message_sid=sid)
            assert resp.status_code == 200, (
                f"Message {i + 1} failed: {resp.status_code}"
            )
            sids.append(sid)
            print(f"  ✓ Message {i + 1}: '{msg}' (SID: {sid})")

        # --- Step 2: Wait for processing ---
        print("[2/4] Waiting for the queue to process (debounce + worker)...")
        wait_queue_done(db_url, phone, agent, timeout_seconds=120)
        print("  ✓ Queue empty (everything processed)")

        # --- Step 3: Verify debounce ---
        print("[3/4] Checking queue entries...")
        total = count_queue_entries(db_url, phone, agent)
        # Debounce concatenates fast messages: we expect 1 entry (or at most 2
        # if timing varied). What matters is NOT having 3 separate entries.
        print(f"  Queue entries: {total} (expected: 1, acceptable max: 2)")
        assert total <= 2, (
            f"Debounce failed: expected <= 2 entries, got {total}. "
            f"The {len(messages)} messages should have been grouped."
        )

        # --- Step 4: Verify concatenated content ---
        print("[4/4] Checking concatenated content...")
        entry = query_queue_entry(db_url, phone, agent)
        assert entry is not None, "No entry found in the queue"
        incoming = entry[1]  # incoming_message
        # At least the last messages should be concatenated
        has_concat = "\n" in incoming or all(m in incoming for m in messages)
        if has_concat:
            print("  ✓ incoming_message contains grouped messages:")
            for line in incoming.split("\n"):
                print(f"    | {line}")
        else:
            print(f"  ⚠ incoming_message: {incoming}")
            print("  (timing may have separated them — acceptable behavior)")

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")


# ============================================================================
# Scenario 4: Multiple Concurrent Users
# ============================================================================


class TestConcurrentUsers:
    """Simulates 3 different users sending messages at the same time.

    Verifies that the system keeps threads isolated and processes all of
    them correctly in parallel.
    """

    def test_three_users_in_parallel(self, db_url: str) -> None:
        """3 users send messages and each one gets their own response."""
        users = [
            {"phone": unique_phone("41"), "msg": "Olá, me chamo Alice."},
            {"phone": unique_phone("42"), "msg": "Oi, sou o Bruno."},
            {"phone": unique_phone("43"), "msg": "Hey, aqui é a Carol."},
        ]

        print(f"\n{'=' * 60}")
        print("SCENARIO: Multiple Concurrent Users")
        for u in users:
            print(f"  {u['phone']}: {u['msg']}")
        print(f"{'=' * 60}")

        # --- Step 1: Send webhooks in parallel ---
        print("\n[1/4] Sending 3 webhooks in parallel (threads)...")
        results: dict[str, dict] = {}

        def send_and_track(user: dict) -> dict:
            sid = unique_sid("SMPAR")
            resp = send_webhook(user["phone"], user["msg"], message_sid=sid)
            return {"phone": user["phone"], "sid": sid, "status_code": resp.status_code}

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = {executor.submit(send_and_track, u): u for u in users}
            for future in as_completed(futures):
                result = future.result()
                results[result["phone"]] = result
                assert result["status_code"] == 200
                print(f"  ✓ {result['phone']} → SID: {result['sid']}")

        # --- Step 2: Wait for all of them to process ---
        print("[2/4] Waiting for all of them to process...")
        for phone, info in results.items():
            status, output, error, _ = wait_terminal_status(db_url, info["sid"])
            assert status == "done", f"{phone} failed: {error}"
            info["output"] = output
            print(f"  ✓ {phone}: {output[:60]}...")

        # --- Step 3: Verify isolated conversations ---
        print("[3/4] Checking conversation isolation...")
        for phone in results:
            conv = query_conversation(db_url, phone, "waitlist_negotiator")
            assert conv is not None, f"Conversation for {phone} not found"
            assert conv[0] >= 1, f"message_count for {phone} = {conv[0]}"
            print(f"  ✓ {phone}: message_count = {conv[0]}")

        # --- Step 4: Verify metrics ---
        print("[4/4] Checking GET /api/metrics...")
        metrics_resp = httpx.get(
            f"{API_BASE_URL}/api/metrics",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert metrics_resp.status_code == 200
        metrics = metrics_resp.json()
        print(f"  total_today: {metrics['total_today']}")
        print(f"  queue_size: {metrics['queue_size']}")
        print(f"  failures_today: {metrics['failures_today']}")
        # The queue should be empty after processing
        assert metrics["queue_size"] == 0, (
            f"Queue should be empty, has {metrics['queue_size']}"
        )

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")


# ============================================================================
# Scenario 5: Rate Limiting
# ============================================================================


class TestRateLimiting:
    """Simulates Diego sending too many messages and getting blocked.

    The default rate limit is 30 req/hour per phone number.
    Note: the rate limiter uses in-process memory, so it only works
    against the same API instance.
    """

    def test_rate_limit_blocks_after_limit(self, db_url: str) -> None:
        """Sends messages until receiving an HTTP 429."""
        phone = unique_phone("51")
        limit = 30  # settings.rate_limit_per_hour default

        print(f"\n{'=' * 60}")
        print("SCENARIO: Rate Limiting")
        print(f"Phone: {phone} | Limit: {limit}/hour")
        print(f"{'=' * 60}")

        print(f"\n[1/3] Sending {limit} messages to reach the limit...")
        accepted = 0
        blocked_at = None
        for i in range(limit + 5):  # Sends a bit past the limit
            resp = send_webhook(
                phone,
                f"Mensagem {i + 1}",
                message_sid=unique_sid("SMRL"),
            )
            if resp.status_code == 429:
                blocked_at = i + 1
                print(f"  ✓ Blocked at message {blocked_at} (HTTP 429)")
                break
            elif resp.status_code == 200:
                accepted += 1
            else:
                pytest.fail(f"Unexpected status {resp.status_code} at message {i + 1}")

        assert blocked_at is not None, (
            f"Rate limit did not trigger after {limit + 5} messages"
        )
        print(f"  Accepted before block: {accepted}")

        # --- Step 2: Verify the 429 response has a descriptive body ---
        print("[2/3] Checking the rate limit response...")
        resp_429 = send_webhook(phone, "Mais uma", message_sid=unique_sid("SMRL"))
        assert resp_429.status_code == 429
        body = resp_429.json()
        assert "detail" in body, "429 response missing 'detail' field"
        print(f"  ✓ detail: {body['detail']}")

        # --- Step 3: Verify accepted messages were enqueued ---
        print(f"[3/3] Checking that {accepted} messages were enqueued...")
        total = count_queue_entries(db_url, phone, "waitlist_negotiator")
        # Debounce may have grouped several, but there should be at least 1
        assert total >= 1, "No message enqueued before the rate limit"
        print(f"  ✓ {total} entry(ies) in the queue (debounce may have grouped them)")

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")


# ============================================================================
# Scenario 6: Invalid Agent
# ============================================================================


class TestInvalidAgent:
    """Simulates trying to use an agent that doesn't exist.

    The system should reject the request with a clear error.
    """

    def test_nonexistent_agent_returns_error(self, db_url: str) -> None:
        """Webhook with agent=ghost returns an HTTP error."""
        phone = unique_phone("61")

        print(f"\n{'=' * 60}")
        print("SCENARIO: Invalid Agent")
        print(f"Phone: {phone}")
        print(f"{'=' * 60}")

        print("\n[1/2] Sending webhook with a nonexistent agent...")
        resp = send_webhook(
            phone,
            "Olá!",
            agent="agente_fantasma",
            message_sid=unique_sid("SMERR"),
        )
        assert resp.status_code == 400, f"Expected HTTP 400, got {resp.status_code}"
        body = resp.json()
        assert "detail" in body, "400 response missing 'detail' field"
        print(f"  ✓ HTTP 400: {body['detail']}")

        print("[2/2] Checking that no message was enqueued...")
        total = count_queue_entries(db_url, phone, "agente_fantasma")
        assert total == 0, f"Message was enqueued for an invalid agent ({total})"
        print("  ✓ Queue empty for the nonexistent agent")

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")


# ============================================================================
# Scenario 7: Admin API Consistency
# ============================================================================


class TestAdminAPIConsistency:
    """Verifies that the admin API reflects the system's correct state.

    Sends a real message and then checks all the admin endpoints.
    """

    def test_admin_api_reflects_state(self, db_url: str) -> None:
        """Admin endpoints return consistent data after an interaction."""
        phone = unique_phone("71")

        print(f"\n{'=' * 60}")
        print("SCENARIO: Admin API Consistency")
        print(f"Phone: {phone}")
        print(f"{'=' * 60}")

        # Creates an interaction to have fresh data
        print("\n[1/5] Creating a reference interaction...")
        sid, row = send_webhook_and_wait(db_url, phone, "Teste de consistência da API.")
        status, output, error, _ = row
        assert status == "done", f"Message failed: {error}"
        print(f"  ✓ Message processed (SID: {sid})")

        # --- GET /api/agents ---
        print("[2/5] Checking GET /api/agents...")
        agents_resp = httpx.get(
            f"{API_BASE_URL}/api/agents",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert agents_resp.status_code == 200
        agents = agents_resp.json()["agents"]
        assert "waitlist_negotiator" in agents, (
            f"waitlist_negotiator not in the list: {agents}"
        )
        print(f"  ✓ Available agents: {agents}")

        # --- GET /api/chats ---
        print("[3/5] Checking GET /api/chats...")
        chats_resp = httpx.get(
            f"{API_BASE_URL}/api/chats?limit=100",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert chats_resp.status_code == 200
        chats_data = chats_resp.json()
        chats = chats_data["chats"]
        our = [c for c in chats if c["phone_number"] == phone]
        assert len(our) == 1, (
            f"Conversation for {phone} appears {len(our)}x (expected 1)"
        )
        print(f"  ✓ {chats_data['total']} conversations total, ours included")
        print(f"    phone={our[0]['phone_number']}, count={our[0]['message_count']}")

        # --- GET /api/chats/{phone} ---
        print(f"[4/5] Checking GET /api/chats/{phone}...")
        msgs_resp = httpx.get(
            f"{API_BASE_URL}/api/chats/{phone}",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert msgs_resp.status_code == 200
        msgs = msgs_resp.json()["messages"]
        assert len(msgs) >= 1, "No message returned"
        latest = msgs[0]  # ORDER BY created_at DESC
        assert latest["status"] == "done", f"Message status: {latest['status']}"
        assert latest["response"], "Empty response"
        print(f"  ✓ {len(msgs)} message(s), latest with status={latest['status']}")
        print(f"    incoming: {latest['incoming_message'][:50]}...")
        print(f"    response: {latest['response'][:50]}...")

        # --- GET /api/metrics ---
        print("[5/5] Checking GET /api/metrics...")
        metrics_resp = httpx.get(
            f"{API_BASE_URL}/api/metrics",
            headers=ADMIN_API_HEADERS,
            timeout=10,
        )
        assert metrics_resp.status_code == 200
        metrics = metrics_resp.json()
        assert metrics["total_today"] >= 1, "total_today should be >= 1"
        print("  ✓ Metrics:")
        print(f"    total_today: {metrics['total_today']}")
        print(f"    failures_today: {metrics['failures_today']}")
        print(f"    avg_processing_time: {metrics['avg_processing_time_seconds']}s")
        print(f"    queue_size: {metrics['queue_size']}")

        print(f"\n{'=' * 60}")
        print("SCENARIO COMPLETED SUCCESSFULLY")
        print(f"{'=' * 60}\n")
