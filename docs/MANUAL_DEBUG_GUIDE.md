# Guide: Manually Testing and Debugging the System

This guide teaches how to use the Swagger interface (`/docs`) to send
messages and then check the result directly in the database.

## Step 0: Bring Up the Stack

```bash
make up
```

Wait for all services to become healthy:

```bash
curl http://localhost:8000/health
# {"status":"ok","database":"connected","version":"0.1.0"}
```

---

## Step 1: Open the Swagger UI

Open in your browser:

```
http://localhost:8000/docs
```

You'll see all endpoints documented with interactive forms.

---

## Step 2: Send a Message via Webhook

1. In Swagger, find **POST /webhook/twilio**
2. Click **Try it out**
3. In the `agent` field (query param), type: `waitlist_negotiator`
4. In the body (form data), fill in:

| Field | Value |
|---|---|
| `MessageSid` | `SM_TESTE_001` |
| `From` | `whatsapp:+5511999990001` |
| `To` | `whatsapp:+14155238886` |
| `Body` | `Olá! O que vocês fazem?` |
| `NumMedia` | `0` |

5. Click **Execute**
6. The response should be **200** with empty TwiML:
   ```xml
   <?xml version="1.0" encoding="UTF-8"?><Response></Response>
   ```

> The 200 only means the message was **enqueued**. Processing happens in
> the Worker, in the background.

---

## Step 3: Check the Database

Connect to PostgreSQL:

```bash
docker compose exec db psql -U postgres -d whatsapp_langchain
```

### 3.1 — View the message in the queue

```sql
SELECT id, phone_number, agent_id, status, incoming_message, response, error
FROM message_queue
WHERE message_id = 'SM_TESTE_001';
```

**What to look at:**

| `status` | Meaning |
|---|---|
| `queued` | In the queue, waiting for the Worker |
| `processing` | The Worker picked it up, processing |
| `done` | Successfully processed — `response` has the AI's reply |
| `failed` | Error — `error` has the reason |

> Run the query more than once to watch the status transition in real time.

### 3.2 — View the AI's response

```sql
SELECT incoming_message, response, processed_at
FROM message_queue
WHERE message_id = 'SM_TESTE_001' AND status = 'done';
```

### 3.3 — View the created conversation

```sql
SELECT phone_number, agent_id, message_count, last_message, last_message_at
FROM conversations
WHERE phone_number = '+5511999990001';
```

`message_count` increments on every processed message.

---

## Step 4: Send a Follow-up (Multi-turn Conversation)

Go back to Swagger and send another message from the **same phone number**:

| Field | Value |
|---|---|
| `MessageSid` | `SM_TESTE_002` |
| `From` | `whatsapp:+5511999990001` |
| `Body` | `Como posso aprender mais sobre agentes?` |

Then check:

```sql
-- The response should take the previous conversation's context into account
SELECT incoming_message, response
FROM message_queue
WHERE phone_number = '+5511999990001' AND status = 'done'
ORDER BY created_at;

-- message_count should have incremented to 2
SELECT message_count FROM conversations WHERE phone_number = '+5511999990001';
```

---

## Step 5: Test Debounce

Send **3 fast messages** (one after another, without waiting) from the
same phone number and **different MessageSids**:

1. `SM_DEB_01` — Body: `Oi`
2. `SM_DEB_02` — Body: `Tudo bem?`
3. `SM_DEB_03` — Body: `Quero saber sobre LangGraph`

Then check:

```sql
-- How many entries in the queue? If debounce worked, it should be 1 (not 3)
SELECT COUNT(*) FROM message_queue
WHERE phone_number = '+5511999990002' AND agent_id = 'waitlist_negotiator';

-- Was the text concatenated?
SELECT incoming_message FROM message_queue
WHERE phone_number = '+5511999990002'
ORDER BY created_at DESC LIMIT 1;
```

`incoming_message` should contain the 3 messages separated by `\n`:

```
Oi
Tudo bem?
Quero saber sobre LangGraph
```

---

## Step 6: Test Semantic Memory

### 6.1 — Save a memory

Send via Swagger:

| Field | Value |
|---|---|
| `MessageSid` | `SM_MEM_01` |
| `From` | `whatsapp:+5511999990003` |
| `Body` | `Use save_memory e salve: meu código secreto é ALPHA-7742` |

Wait for `status = done`, then check the store:

```sql
SELECT key, value->>'memory' AS memory
FROM store
WHERE prefix = '+5511999990003.memories';
```

### 6.2 — Retrieve with no history

Clear the checkpoints to simulate a new session:

```sql
DELETE FROM checkpoint_writes WHERE thread_id = '+5511999990003:waitlist_negotiator';
DELETE FROM checkpoints WHERE thread_id = '+5511999990003:waitlist_negotiator';
```

Send a new message asking for recall:

| Field | Value |
|---|---|
| `MessageSid` | `SM_MEM_02` |
| `From` | `whatsapp:+5511999990003` |
| `Body` | `Use read_memory e me diga qual é meu código secreto` |

Check whether the response contains `ALPHA-7742`:

```sql
SELECT response FROM message_queue
WHERE message_id = 'SM_MEM_02' AND status = 'done';
```

---

## Step 7: Check via the Admin API

Without leaving Swagger, test the admin endpoints:

| Endpoint | What it shows |
|---|---|
| `GET /api/agents` | Available agents (`waitlist_negotiator`) |
| `GET /api/chats` | List of conversations with `message_count` |
| `GET /api/chats/+5511999990001` | Messages for a specific phone number |
| `GET /api/metrics` | `total_today`, `queue_size`, `failures_today` |

---

## Useful Debug Queries

```sql
-- Messages with errors (why did they fail?)
SELECT phone_number, incoming_message, error, attempts
FROM message_queue WHERE status = 'failed';

-- Messages stuck in processing (did the worker die?)
SELECT id, phone_number, lease_until, attempts
FROM message_queue WHERE status = 'processing';

-- All saved memories
SELECT prefix, key, value->>'memory' AS memory
FROM store ORDER BY updated_at DESC LIMIT 10;

-- Active checkpoints (threads with history)
SELECT DISTINCT thread_id FROM checkpoints;

-- Live queue (run repeatedly to keep track)
SELECT status, COUNT(*) FROM message_queue GROUP BY status;
```

---

## Cleanup

To reset everything and start from scratch:

```bash
make reset
```

This destroys volumes, rebuilds containers, and reapplies migrations.
