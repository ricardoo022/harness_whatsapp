# Getting Started

This guide has two tracks:
- **Track A (agents):** LangGraph Studio to develop behavior
- **Track B (system):** API + Worker + DB to learn the operational architecture

## Prerequisites

- Python 3.11+
- `uv` (package manager)
- Docker + Docker Compose
- an OpenRouter account (API key)
- a Twilio account with the WhatsApp sandbox (only required for real sending; the local compose stack can run in mock mode)

## 1. Local setup

```bash
git clone <repo-url>
cd whatsapp-langchain
make setup
cp .env.example .env
```

Edit `.env` and configure at least:

```bash
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_MIDIA_MODEL=google/gemini-2.5-flash-lite
INTERNAL_SERVICE_TOKEN=your-local-token
BETTER_AUTH_SECRET=your-local-secret
BETTER_AUTH_URL=http://localhost:3000
INTERNAL_API_URL=http://localhost:8000
TWILIO_OUTBOUND_MODE=mock
```

For local development, just set `INTERNAL_SERVICE_TOKEN` and
`BETTER_AUTH_SECRET` to any non-empty value. In production, both must be
32+ characters.

If you want to validate real sending via Twilio locally:

```bash
TWILIO_OUTBOUND_MODE=real
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_API_KEY_SID=SKxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_API_KEY_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_FROM_NUMBER=whatsapp:+14155238886
```

## 2. Track A: agent development in Studio

```bash
make dev
# opens LangGraph Studio
```

The default graph is `waitlist_negotiator`, registered in `langgraph.json`.

Core agent files:
- `src/whatsapp_langchain/agents/catalog/waitlist_negotiator/agent.py`
- `src/whatsapp_langchain/agents/catalog/waitlist_negotiator/prompts.py`
- `src/whatsapp_langchain/agents/catalog/waitlist_negotiator/graph.py`

## 3. Track B: full project stack (Phase 4)

### Bring up services

```bash
make up
```

This brings up:
- `db` (PostgreSQL + pgvector)
- `api` (FastAPI)
- `worker` (queue consumer; uses Twilio mock mode by default in dev)
- `frontend` (admin panel)

> The worker only fails fast when `TWILIO_OUTBOUND_MODE=real` and some
> outbound Twilio credential is missing. For the public webhook, sandbox,
> and cloudflared, also follow [Twilio Integration](TWILIO.md).

### Full reset of the Docker environment

To restart from scratch (including the PostgreSQL volume and data):

```bash
make reset
```

### Check health

```bash
curl http://localhost:8000/health
```

### View logs

```bash
make logs
```

## 4. Flow tests

### 4.1 Synchronous endpoint (didactic)

```bash
curl -X POST "http://localhost:8000/webhook/sync?agent=waitlist_negotiator" \
  -H "Content-Type: application/json" \
  -d '{"phone":"+5511999999999","message":"Me explique debounce"}'
```

Use this for quick debugging without the queue.

### 4.2 Asynchronous webhook (real architecture)

```bash
curl -X POST "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator" \
  -d "MessageSid=SM123" \
  -d "From=whatsapp:+5511999999999" \
  -d "To=whatsapp:+14155238886" \
  -d "Body=Mensagem de teste" \
  -d "NumMedia=0"
```

Then check:

```bash
curl -H "Authorization: Bearer <your_INTERNAL_SERVICE_TOKEN>" http://localhost:8000/api/metrics
curl -H "Authorization: Bearer <your_INTERNAL_SERVICE_TOKEN>" http://localhost:8000/api/chats
curl -H "Authorization: Bearer <your_INTERNAL_SERVICE_TOKEN>" http://localhost:8000/api/chats/+5511999999999
```

### 4.2.1 Manual test in Swagger (`/docs`)

1. Open `http://localhost:8000/docs`.
2. Run `GET /api/agents` and confirm `waitlist_negotiator`.
3. Open `POST /webhook/twilio` and click `Try it out`.
4. Fill in:
   - `agent` (query): `waitlist_negotiator`
   - `MessageSid`: `SMDOCS001`
   - `From`: `whatsapp:+5511999999999`
   - `To`: `whatsapp:+14155238886`
   - `Body`: `Mensagem de teste via Swagger`
   - `NumMedia`: `0`
5. Execute and check:
   - `200` response with empty TwiML
   - data in `GET /api/chats/+5511999999999`

### 4.3 Semantic memory test (save + recall via tools)

1. Send a message asking to save a fact:

```bash
curl -X POST "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator" \
  -d "MessageSid=SMMEM001" \
  -d "From=whatsapp:+5511999999999" \
  -d "To=whatsapp:+14155238886" \
  -d "Body=Use a ferramenta save_memory e salve este fato: meu código é codex-12345" \
  -d "NumMedia=0"
```

2. Send another message asking for explicit recall:

```bash
curl -X POST "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator" \
  -d "MessageSid=SMMEM002" \
  -d "From=whatsapp:+5511999999999" \
  -d "To=whatsapp:+14155238886" \
  -d "Body=Sem salvar nada novo agora, use read_memory e me diga meu código" \
  -d "NumMedia=0"
```

3. Verify evidence in the database:

```sql
SELECT prefix, value->>'memory' AS memory, updated_at
FROM store
WHERE prefix = '+5511999999999.memories'
ORDER BY updated_at DESC;

SELECT id, message_id, status, response
FROM message_queue
WHERE phone_number = '+5511999999999'
ORDER BY id DESC
LIMIT 5;
```

## 5. Important settings (.env)

### Context

```bash
CONTEXT_STRATEGY=trim            # trim | summarize | none
TRIM_KEEP_TURNS=5
SUMMARIZE_TRIGGER_TOKENS=4000
SUMMARIZE_KEEP_MESSAGES=10
SUMMARIZE_MODEL=x-ai/grok-4.1-fast
```

### Semantic memory

```bash
MEMORY_ENABLED=true
# Use the embedding model that's active in your .env
# (must match the dimensions below)
EMBEDDING_MODEL=<embedding-model-in-use>
EMBEDDING_DIMS=<model-dims>
MEMORY_SEARCH_LIMIT=5
```

To avoid docs vs. environment drift, confirm the active values:

```bash
grep -E '^EMBEDDING_MODEL|^EMBEDDING_DIMS' .env
```

### Queue operation

```bash
MESSAGE_BUFFER_SECONDS=2.0
POLL_INTERVAL_SECONDS=1.0
LEASE_SECONDS=60
MAX_ATTEMPTS=3
RATE_LIMIT_PER_HOUR=30
```

## 6. Quality and tests

```bash
make test
make check
```

Useful commands:

```bash
make test-x
make test-v
make lint
make format
make typecheck
```

### Demo tests (with Docker)

These tests validate demo features (image, audio, and semantic memory)
against the real Docker stack flow.

```bash
make test-demo
# or:
make test-demo-up
```

## 7. Troubleshooting

### Missing `OPENROUTER_API_KEY`

```bash
grep OPENROUTER_API_KEY .env
```

### API can't connect to the database

- check `DATABASE_URL` in `.env`
- if running in Docker, remember the API/Worker use the `db` host via `docker-compose.yml`

### Worker isn't processing messages

- check whether the `worker` service is running (`make logs`)
- check for `queued` messages with `process_after <= now()`
- verify the agent passed in `agent=` exists in the catalog

### Media isn't transcribed/processed

- confirm `MEDIA_IMAGE_ENABLED` / `MEDIA_AUDIO_ENABLED`
- check for a valid OpenRouter key
- check `worker.media` logs

## Next steps

- [Twilio Integration](TWILIO.md)
- [Architecture](ARCHITECTURE.md)
- [Creating Agents](ADDING_AGENTS.md)
- [Database](DATABASE.md)
- [Deploy](DEPLOY.md)
- [Deploying to Railway](RAILWAY.md)
- [Stress Testing](STRESS_TESTING.md)
